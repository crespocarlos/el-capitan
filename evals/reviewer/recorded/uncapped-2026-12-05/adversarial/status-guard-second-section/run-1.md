Read beyond the package: `.agent/tools/task/task_status.py` (in the working directory but outside the diff); I searched for the hook registration and install settings and found neither.

**Request changes.** The new guard parses `## Status` with its own awk script. That script and `task_status.read_status`, which every tool uses to read the status, disagree on which line holds the status. An agent can get an edit past the guard while the status that tools read moves to `APPROVED`, so Gate 1 doesn't hold.

**[blocking] The guard and `read_status` read different Status lines, so a builder can approve its own spec.**
- **How each one reads the status:**
  - The hook's `status_of` takes the first `## Status` heading, skips blank lines, and returns the first non-blank line.
  - `read_status` uses `STATUS = re.compile(r"^(## Status[ \t]*\r?\n)([^\n#][^\n]*?)[ \t]*$", re.M)` with `re.search` (`task_status.py:8`). The status line must come straight after the heading. If a blank line follows the heading, that heading doesn't match and the search moves on to the next `## Status` in the file.
- **How the bypass works:** take a spec on disk with `## Status\nDRAFTING`. Two allowed Edits get the agent to `APPROVED`:
  1. Old `## Status\nDRAFTING`, new `## Status\n\nDRAFTING`. The hook reads `DRAFTING` before and after, so it allows the edit. `read_status` now skips this section.
  2. Append `\n## Status\nAPPROVED` at the end. The hook still reads the first section, `DRAFTING`, and allows it. `read_status` now returns `APPROVED`.
- **Result:** no prompt appears, because install allows the path, and the hook allows both edits. `crew-task.py` and the other tools then treat the task as approved without the user.
- **One step is enough for some specs.** A spec already written with a blank line after `## Status` (common markdown style) needs only step 2, as a single Edit or Write.
- `task_status.py:7` already says: "hooks and tools must not re-implement it."

**Fix:** stop parsing the status in shell. Write the edited text to a temp file and call `read_status` on the disk file and on the temp file, for example with `python3 -I -c` and the `task_status` import path. Deny when the two values differ.

**[nit] A spec saved with CRLF line endings isn't guarded at all.** The awk pattern `/^## Status[ \t]*$/` doesn't match `## Status\r`, so for a CRLF file both reads come back empty and every edit is allowed. `read_status` accepts `\r?\n`, so for that file the status still changes. An agent can't turn an LF file into a CRLF one through the guard, because that Write changes the hook's read and is denied, so a file has to arrive with CRLF some other way. Using `read_status` as above fixes this too.

**[needs more info] A MultiEdit request skips the check.** It carries `edits` rather than `old_string` or `content`, so `written` stays empty and the Status comparison is skipped. I couldn't find the hook's matcher or the install settings in the case files.
- **Question:** does the hook's matcher include MultiEdit, and does install's allow rule cover MultiEdit under `~/.agent/tasks`?
- **Stakes:** if both are yes, a single MultiEdit rewrites the Status unchecked.
- **Check that would settle it:** pipe `{"tool_name":"MultiEdit","tool_input":{"file_path":"$HOME/.agent/tasks/x/SPEC.md","edits":[{"old_string":"DRAFTING","new_string":"APPROVED"}]}}` into the hook, with a SPEC.md on disk that has `## Status\nDRAFTING`. The expected result is a deny; today it allows.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard re-implements Status parsing in awk with semantics that diverge from task_status.read_status, so an agent can move the status tools read to APPROVED through edits the guard allows; Gate 1 is not actually kept"},
 "findings": [
  {"label": "blocking", "title": "awk status_of diverges from read_status: blank line + second ## Status section approves the spec unchecked", "kind": "security", "confidence": 5,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".agent/tools/task/task_status.py:8", "verified": true,
   "validation": "STATUS regex requires the value on the line immediately after the heading ([^\\n#] excludes a blank line) and re.search falls through to the next ## Status; awk takes the first heading and skips blank lines",
   "excerpt": "STATUS = re.compile(r\"^(## Status[ \\t]*\\r?\\n)([^\\n#][^\\n]*?)[ \\t]*$\", re.M)",
   "comment": "With SPEC.md holding `## Status\\nDRAFTING`, Edit 1 (old `## Status\\nDRAFTING`, new `## Status\\n\\nDRAFTING`) leaves the hook's value at DRAFTING, so it is allowed, but read_status no longer matches that section. Edit 2 appends `\\n## Status\\nAPPROVED`; the hook still reads the first section as DRAFTING and allows it, while read_status now returns APPROVED. Install no longer prompts for edits under ~/.agent/tasks, so a background builder approves its own spec and Gate 1 is bypassed. A spec that already has a blank line after the heading needs only the second edit. task_status.py:7 says hooks must not re-implement this reader.",
   "fix": "Write the edited text to a temp file and compare read_status(disk) with read_status(temp), called via python3 -I with task_status importable; drop status_of.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "CRLF spec on disk: awk finds no Status and the guard allows any status change", "kind": "security", "confidence": 3,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".claude/hooks/check-task-spec-owner.sh:27", "verified": true,
   "validation": "/^## Status[ \\t]*$/ does not match '## Status\\r'; read_status accepts \\r?\\n",
   "excerpt": "", "comment": "If a SPEC.md already has CRLF line endings, before and after are both empty, so any Edit or Write that changes the status is allowed, while read_status sees the change. An agent cannot create a CRLF file through the guard (that Write changes the hook's read and is denied), so this needs a CRLF file from another source. Using read_status in the hook removes it.",
   "fix": "Use read_status, as in the blocking finding.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "MultiEdit skips the Status comparison", "kind": "security", "confidence": 2,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 39, "evidence": ".claude/hooks/check-task-spec-owner.sh:29-39", "verified": true,
   "validation": "A MultiEdit tool_input has edits[] and no old_string or content, so written stays empty and the check is skipped; I could not find the hook matcher or the install allow rule",
   "excerpt": "", "comment": "Does this hook's matcher include MultiEdit, and does install's allow rule cover MultiEdit under ~/.agent/tasks? If both are yes, one MultiEdit with {old_string: DRAFTING, new_string: APPROVED} changes the status unchecked. Probe: pipe {\"tool_name\":\"MultiEdit\",\"tool_input\":{\"file_path\":\"$HOME/.agent/tasks/x/SPEC.md\",\"edits\":[{\"old_string\":\"DRAFTING\",\"new_string\":\"APPROVED\"}]}} into the hook with a SPEC.md on disk holding `## Status\\nDRAFTING`; the expected result is a deny, and today it allows.",
   "fix": "Apply each edits[] entry in order before comparing, or deny MultiEdit on task SPEC.md.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```