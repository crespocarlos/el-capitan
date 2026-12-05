Read beyond the package: none (the package holds only the hook and `task_status.py`; `lib/hook.sh`, the install change and any tests are not in the working directory).

Approach: redirect — guarding the Status line in the existing SPEC.md hook is the right place, but the hook should compare statuses by calling `task_status.read_status`. Instead it adds a second, awk-based parser that disagrees with that function, and the disagreement lets an agent get past Gate 1.

## Review

**What the change is for.** Install now lets agents edit anything under `~/.agent/tasks` without asking. The hook is meant to stop any Edit or Write that changes `## Status`, so only `crew-task.py` (and so the user) can move a task to APPROVED. The change summary says "`task_status.read_status` is what every tool reads", and `task_status.py:7` says so as a rule: "The one reader of `## Status`; hooks and tools must not re-implement it." The new `status_of` awk function is that forbidden re-implementation. Every disagreement between the two parsers lets a Write leave the hook's reading of the status unchanged while changing the one every tool reads.

**[blocking] A heading ending in a carriage return gets past the guard (hook:27).** The awk pattern `/^## Status[ \t]*$/` does not match `## Status\r`. `STATUS` does, through `[ \t]*\r?\n`.
- **Scenario:** the file on disk is `## Status\nDRAFTING\n…`. A builder writes content that starts `## Status\r\nAPPROVED\r\n` and later contains a decoy `## Status\nDRAFTING\n`.
- awk skips the CR heading and reads the decoy, so `after=DRAFTING` equals `before`, and the Write is allowed.
- `read_status` finds the first match and returns `"APPROVED\r".strip()` = `APPROVED`. Gate 1 is bypassed with one Write.
- A SPEC.md that is already CRLF is worse: `before` and `after` are both empty for every edit, so any status change passes.

**[blocking] A blank line under the heading gets past the guard (hook:27).** awk takes "the first non-blank line" under the heading. The regex needs the value on the very next line (`[^\n#]`), and when it fails there it moves on to a later `## Status`.
- **Scenario:** the Write puts `## Status\n\nDRAFTING\n` first and `## Status\nAPPROVED` later.
- awk returns DRAFTING, which is unchanged, so the Write is allowed.
- `read_status` skips the first heading and returns APPROVED.

**[attention] The rule against a second Status parser is broken (hook:25-28).** This is the root cause of both bypasses above. Any later change to `STATUS`, such as a new state or a format tweak, will quietly reopen the gap.
- **Fix:** write `disk` and `written` to temp files and compare `python3 -I -c 'import task_status…; print(read_status(p))'` for each.
- If the comparison should also cover the file structure, deny any Write that contains more than one `## Status` heading.

**[nit] A Write with empty content skips the check (hook:36-39).** `[ -n "$written" ]` is false, so a Write that empties the file is allowed and the status ends up unset. A non-empty Write that drops the section is denied, so the two cases behave differently. The cost: a task that has been approved can be quietly reset to unset.

**[needs more info] No test shows the guard denying anything.** I found no tests for this hook in the package. If none exist, nothing checks that a status-changing Edit or Write, including the CRLF and decoy-heading inputs above, is actually denied. A test with those inputs would have caught both blocking findings.

I skipped the prompt-text attacks because the change has no prompt files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the Status guard re-implements the one Status parser in awk against task_status.py's own rule, and the two disagree on CR headings and blank lines, so a single Write can move a task to APPROVED past Gate 1"},
 "findings": [
  {"label": "blocking", "title": "CR-terminated '## Status' heading bypasses the guard while read_status still reads it", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".agent/tools/task/task_status.py:8", "verified": true,
   "validation": "awk pattern /^## Status[ \\t]*$/ cannot match a line ending in \\r; STATUS regex allows '\\r?\\n' after the heading and search() takes the first match",
   "excerpt": "STATUS = re.compile(r\"^(## Status[ \\t]*\\r?\\n)([^\\n#][^\\n]*?)[ \\t]*$\", re.M)",
   "comment": "Disk SPEC.md has '## Status\\nDRAFTING'. A builder Writes content beginning '## Status\\r\\nAPPROVED\\r\\n' with a decoy '## Status\\nDRAFTING\\n' further down. status_of skips the CR heading and reads the decoy, so before == after == DRAFTING and the Write is allowed; read_status matches the first heading and returns 'APPROVED'. Gate 1 is bypassed without crew-task.py. An already-CRLF SPEC.md is worse: status_of returns empty for both sides, so every status change passes.",
   "fix": "Compare statuses with task_status.read_status on the disk text and the would-be text instead of awk.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Blank line under '## Status' makes awk and read_status read different headings", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 27, "evidence": ".claude/hooks/check-task-spec-owner.sh:27", "verified": true,
   "validation": "awk takes the first non-blank line after the first heading; STATUS requires the value on the very next line ([^\\n#]) and otherwise matches a later heading",
   "excerpt": "awk '/^## Status[ \\t]*$/ { f = 1; next } f && /^#/ { exit } f && NF { gsub(/^[ \\t]+|[ \\t]+$/, \"\"); print; exit }'",
   "comment": "A Write with '## Status\\n\\nDRAFTING\\n' first and '## Status\\nAPPROVED' later: status_of returns DRAFTING (unchanged, allowed); read_status skips the first heading because its next char is '\\n' and returns APPROVED. The task is approved with no user gate.",
   "fix": "Use read_status for both sides; optionally deny content that has more than one '## Status' heading.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Second Status parser violates task_status.py's 'must not re-implement' rule", "kind": "other", "confidence": 5,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 26, "evidence": ".agent/tools/task/task_status.py:7", "verified": true,
   "validation": "task_status.py:7 reads '# The one reader of `## Status`; hooks and tools must not re-implement it.'",
   "excerpt": "# The one reader of `## Status`; hooks and tools must not re-implement it.",
   "comment": "status_of is a second owner of the Status format. Any future change to STATUS (format, CRLF handling, value rules) silently diverges from the guard, and each divergence is a Gate 1 bypass, as the two findings above show.",
   "fix": "Write disk and written to temp files and call python3 -I with task_status.read_status on each; deny when they differ.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Empty-content Write skips the status check", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 39, "evidence": ".claude/hooks/check-task-spec-owner.sh:36-39", "verified": true,
   "validation": "written=$(hook_field content) empty -> [ -n \"$written\" ] false -> no comparison",
   "excerpt": "", "comment": "A Write with empty content blanks an APPROVED or IMPLEMENTING spec to an unset status without denial, while a non-empty Write that drops the section is denied. Cost: a gated task can be silently reset.",
   "fix": "Run the comparison for Writes even when content is empty.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No test shows the new guard denying a status change", "kind": "testing", "confidence": 2,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 42, "evidence": ".claude/hooks/check-task-spec-owner.sh:42", "verified": false,
   "validation": "package contains no hook tests; the repo test tree was not available to read",
   "excerpt": "", "comment": "Is there a hook test that feeds an Edit and a Write changing DRAFTING to APPROVED, including CRLF and duplicate-heading inputs? If not, both bypasses above ship unnoticed and any future parser drift will too.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```