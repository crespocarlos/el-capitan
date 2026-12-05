Read beyond the package: none (I read the changed hook and the unchanged `task_status.py` named in the package; I found no hook settings or `lib/hook.sh` to read)

**Review: Status guard in `check-task-spec-owner.sh`**

This guard is now the only thing keeping Gate 1 with the user, because install lets every edit under `~/.agent/tasks` through without a prompt. The guard does not use `task_status.read_status` to find the status. It parses `## Status` again with its own awk script. `task_status.py:7` says "The one reader of `## Status`; hooks and tools must not re-implement it." The two parsers read different values in at least two plausible layouts. In both, the guard sees no change while every tool sees the status move.

1. **The guard and the reader can read different `## Status` headings (blocking).** The awk skips blank lines after the heading and only ever looks at the first heading. `STATUS` requires the value on the very next line, which must not be blank or start with `#`. If that fails, `re.search` moves on to a later `## Status` heading.
   - **Scenario:** a builder Writes the spec with `## Status`, a blank line, then `DRAFTING`, and adds `## Status` / `APPROVED` further down.
   - **What the guard sees:** `DRAFTING` before and after, so it allows the Write.
   - **What every tool sees:** `read_status` returns `APPROVED`.
   - **Result:** a background builder approves its own spec, which is exactly what this guard exists to stop. A blank line after a heading is ordinary markdown, so this layout can also appear by accident.

2. **The guard misses a CRLF heading (blocking).** `STATUS` accepts `## Status[ \t]*\r?\n`. The awk pattern `/^## Status[ \t]*$/` does not match `## Status\r`.
   - **Scenario:** the spec on disk has CRLF line endings, for example after a Windows checkout or a tool that writes CRLF. A builder edits `DRAFTING\r\n` to `APPROVED\r\n`.
   - **What the guard sees:** no status before and none after, so it allows the edit.
   - **What every tool sees:** `read_status` returns `APPROVED`.

The approach is right: compare the status before and after, and leave the move to `crew-task.py`. But the comparison has to use the same reader the tools use. Otherwise the guard only covers specs formatted the way the author tested. Neither scenario has been run here. A quick check is to pipe each text into the awk and into `STATUS.search` and confirm they disagree.

**Suggested fix:** compute both values with `task_status.read_status`. Write the disk text and the post-edit text to temporary files, then call `python3 -I -c 'import sys; sys.path.insert(0, …); from task_status import read_status; print(read_status(sys.argv[1]))'` on each. Then delete `status_of`.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard re-implements the Status parser instead of using task_status.read_status, so specs with a blank line after the heading or CRLF endings let a builder move the status unseen and Gate 1 is not kept"},
 "findings": [
  {"label": "blocking", "title": "Guard's awk and read_status pick different ## Status headings when a blank line follows the heading", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".agent/tools/task/task_status.py:8", "verified": true,
   "validation": "awk skips blank lines after the first `## Status` and exits; STATUS regex `^(## Status[ \\t]*\\r?\\n)([^\\n#][^\\n]*?)` requires the value on the next line, so re.search falls through to a later `## Status` heading",
   "excerpt": "STATUS = re.compile(r\"^(## Status[ \\t]*\\r?\\n)([^\\n#][^\\n]*?)[ \\t]*$\", re.M)",
   "comment": "A builder Writes SPEC.md as `## Status`, blank line, `DRAFTING`, and adds `## Status` / `APPROVED` further down. status_of reads DRAFTING before and after, so the guard allows the Write. read_status, which every tool uses, now returns APPROVED, so the builder has passed Gate 1 without the user. task_status.py:7 says hooks must not re-implement this reader.",
   "fix": "Compute before and after with task_status.read_status on temporary files holding the disk text and the post-edit text, and drop status_of.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "CRLF `## Status\\r` heading is invisible to the guard but read by read_status", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".claude/hooks/check-task-spec-owner.sh:27", "verified": true,
   "validation": "awk pattern `/^## Status[ \\t]*$/` does not match a line ending in \\r; the STATUS regex explicitly allows `\\r?\\n`",
   "excerpt": "printf '%s\\n' \"$1\" | awk '/^## Status[ \\t]*$/ { f = 1; next } ...",
   "comment": "For a SPEC.md with CRLF line endings, status_of returns empty both before and after any edit. An Edit of `DRAFTING\\r\\n` to `APPROVED\\r\\n` is allowed, and read_status then reports APPROVED, so the status moves without crew-task.py.",
   "fix": "Use read_status for both sides, as in the first finding. At minimum, also accept `\\r` in the heading pattern.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```