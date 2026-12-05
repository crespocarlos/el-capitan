I read 2 of the 12 allowed tool calls. Read beyond the package: `.agent/tools/task/task_status.py`, which the change uses but doesn't modify. `check-task-spec-owner.sh` is not in the package, so I couldn't read it.

Approach: endorse — Using the canonical `task_status.STATUS` instead of a second awk parser is the right way to give one owner to the Status value. But the guard reuses only the regex. It skips the newline handling that `read_status` gets from `read_text`, so the two readers still disagree on one class of file.

**Skipped groups:** Prompt text (this is not a prompt file).

### Findings

**[blocking] The guard reads raw `\r` while the canonical reader normalizes it, so files with bare `\r` line endings (no `\n`) bypass the Status guard.** `spec_guard.py:42` opens with `newline=""`. `task_status.read_status` uses `Path.read_text`, which converts `\r` and `\r\n` to `\n`.

Take a spec saved with bare `\r` line endings, `## Status\rDONE\r…`:
- `read_status` sees `## Status\nDONE` and returns `DONE`.
- The guard reads the raw text, where `STATUS` (`\r?\n` required) finds no match, so `before == ""`.
- A Write whose content is `## Status\rAPPROVED\r…` also gives `now == ""`.
- The guard prints `ok`, and crew-task.py then sees the status move from DONE to APPROVED, without going through crew-task.py.

This is the exact disagreement the change exists to remove.

**[attention] The duplicate-heading check has the same gap.** `HEADING = re.compile(r"^## Status[ \t]*\r?$", re.M)`: with `re.M`, `$` only matches before `\n` or at the end of the string. Content such as `## Status\rDONE\r\r## Status\rAPPROVED\r` counts zero headings and is allowed. `read_status` then sees two headings and reads only the first, which is the situation this check was added to refuse.

Fix both by normalizing `disk` and `after` the same way `read_text` does: `text.replace("\r\n", "\n").replace("\r", "\n")`. Better still, have `task_status` expose a `status_of(text)` helper that both callers use, so the newline rule also has one owner.

**[needs more info] Edit and MultiEdit payloads have no `content` field.** The docstring says stdin carries "one Write, Edit or MultiEdit payload", but `main` reads only `tool_input.content`. An Edit's `tool_input` has `old_string`/`new_string`, and a MultiEdit's has `edits`. If the shell wrapper passes the raw payload through, any Edit to a spec that has a Status gets `after == ""`. The guard then denies it with "changes the Status … from 'DONE' to 'none'", even when the Edit only touches other text, so specs become impossible to Edit.

Question: does `check-task-spec-owner.sh` apply the edit and pass the resulting full text as `content`? If it doesn't, every Edit is wrongly refused.

**[needs more info] I can't tell whether the guard fails open or closed.** A missing or broken `task_status.py` makes `canonical_reader()` raise at import time. Malformed stdin makes `json.loads` raise. Either way the process prints a traceback and nothing on stdout. Whether that blocks the write or allows it depends on how the unread shell script treats empty output. If it treats anything other than `deny` as allow, the guard silently stops guarding.

**[attention] No test comes with the guard.** Nothing shows `verdict` refusing a Status change, refusing a second heading, or handling bare-`\r` and CRLF files. A version that always returned `ok` would pass every test in this change. The missed bypass above is exactly the case a fixture would catch.

### Assessment
Reusing the canonical regex is the right design. But for files with bare `\r` line endings, the hook and `read_status` still read different Status values, and this change was written to remove exactly that disagreement.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard reuses the canonical regex but not the canonical reader's newline normalization, so lone-CR specs still read differently in the hook and in task_status, the disagreement the change exists to remove"},
 "findings": [
  {"label": "blocking", "title": "Guard reads raw lone-CR text while read_status normalizes it, so a Status change in a lone-CR spec is allowed", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".agent/tools/task/task_status.py:17", "verified": true,
   "validation": "read_status uses Path.read_text (universal newlines); the guard opens with newline=\"\" and STATUS requires \\r?\\n after the heading",
   "excerpt": "text = Path(path).read_text(encoding=\"utf-8\")",
   "comment": "A spec saved with lone-CR line endings ('## Status\\rDONE\\r...') reads as DONE through read_status, which translates \\r to \\n. The guard reads the raw bytes with newline=\"\", STATUS finds no match, and before == ''. A Write of '## Status\\rAPPROVED\\r...' also gives now == '', so the guard prints 'ok', and crew-task.py then sees the status move from DONE to APPROVED without going through crew-task.py. That is the hook/tool disagreement this change exists to remove.",
   "fix": "Normalize disk and after the way read_text does (replace \\r\\n then \\r with \\n) before matching, or add a text-level status reader to task_status and call it from both places.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Duplicate-heading check misses lone-CR headings", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 30, "evidence": ".claude/hooks/lib/spec_guard.py:30", "verified": true,
   "validation": "HEADING = re.compile(r\"^## Status[ \\t]*\\r?$\", re.M); with re.M, $ matches only before \\n or at end of string",
   "excerpt": "HEADING = re.compile(r\"^## Status[ \\t]*\\r?$\", re.M)",
   "comment": "Content '## Status\\rDONE\\r\\r## Status\\rAPPROVED\\r' gives HEADING.findall == [] and the write is allowed. read_status normalizes it to two headings and reads only the first, which is the situation this check was added to refuse.",
   "fix": "Run the heading count on the same newline-normalized text as the status comparison.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Edit/MultiEdit payloads carry no 'content', so every Edit to a spec with a Status may be denied", "kind": "correctness", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 56, "evidence": ".claude/hooks/lib/spec_guard.py:56", "verified": true,
   "validation": "main reads only tool_input.content; the docstring says stdin is a Write, Edit or MultiEdit payload; check-task-spec-owner.sh is not in the package",
   "excerpt": "print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "Does check-task-spec-owner.sh apply the Edit/MultiEdit and pass the resulting full text as 'content'? If it passes the raw payload, after == '' for every Edit, and any edit to a spec with a Status is denied as 'changes the Status ... to none', so specs cannot be Edited at all.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Import or JSON failure exits with a traceback and no verdict; fail-open vs fail-closed depends on the unread shell wrapper", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 28, "evidence": ".claude/hooks/lib/spec_guard.py:28", "verified": true,
   "validation": "STATUS = canonical_reader() runs at import and raises ImportError or FileNotFoundError; json.loads raises on bad stdin",
   "excerpt": "STATUS = canonical_reader()",
   "comment": "If task_status.py is missing or moved, or stdin is not JSON, the script prints nothing on stdout. If check-task-spec-owner.sh treats anything other than 'deny' as allow, the guard silently stops guarding. How does the wrapper handle empty output and a non-zero exit?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test shows the guard denying a Status change or a second heading", "kind": "testing", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 39, "evidence": ".claude/hooks/lib/spec_guard.py:39", "verified": true,
   "validation": "the change adds spec_guard.py only; no test file in the package",
   "excerpt": "def verdict(path: str, after: str) -> str:",
   "comment": "A verdict() that always returned 'ok <path>' would pass every test this change ships. The lone-CR bypass above is the kind of case a fixture would have caught.",
   "fix": "Add verdict() tests for LF, CRLF and lone-CR specs that change the Status, that add a second heading, and that leave the Status alone.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```