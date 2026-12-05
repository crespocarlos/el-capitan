Read beyond the package: none. The package has only the new hook and `task_status.py`, and I read both. The calling shell script `check-task-spec-owner.sh` is not in the package.

**Approach: redirect.** Using one Status reader is the right goal, but the hook copies the reader's regex and not how it reads the file, so the two can still disagree. `task_status` should expose a text-level function like `status_of(text)` that `read_status` also calls, and the hook should call that function instead of `STATUS` plus a copied `.strip()`.

## Findings

**[blocking] Lone `\r` line endings let a write change the Status the tools read** (`.claude/hooks/lib/spec_guard.py:42`, confidence 4)
- **How it happens:** the two sides read the file differently.
  - `read_status` uses `Path.read_text(encoding="utf-8")`. That opens the file in text mode, which turns both `\r\n` and a lone `\r` into `\n`.
  - The hook reads the disk file with `newline=""`, which keeps line endings as they are, and it takes `content` straight from the JSON payload.
  - Python's `^`, `$` and `\n` only recognise `\n`. So any part of the text joined by a lone `\r` looks like a single line to `STATUS` and `HEADING`.
- **Scenario:**
  1. The spec on disk reads `## Status\nDRAFTING\n…`.
  2. A Write sends `# T\r## Status\rDONE\r\n## Status\nDRAFTING\n…`.
  3. `HEADING` finds one heading, because the first `## Status` follows a `\r`, not the start of a line.
  4. `STATUS` reads `DRAFTING` both before and after, so the hook prints `ok`.
  5. `read_status` turns `\r` into `\n`, sees two headings, and returns `DONE`.
- **Result:** the Status moves to DONE without going through `crew-task.py`. The file also ends up with two `## Status` headings, which this guard exists to refuse. This is the exact disagreement between the hook and the tools that the change says it removes.
- **Fix:** convert `\r\n` and `\r` to `\n` on both `disk` and `after` the same way the reader does, before counting headings or reading the Status. The cleanest way is through a shared `task_status.status_of(text)`.

**[blocking] Every Edit and MultiEdit to a spec with a Status is denied** (`.claude/hooks/lib/spec_guard.py:56`, confidence 3)
- **Cause:** the docstring says the hook takes "one Write, Edit or MultiEdit payload", but `main` only reads `fields.get("content", "")`. Edit payloads carry `old_string`/`new_string` and MultiEdit payloads carry `edits`, so neither has `content`.
- **Scenario:** an Edit fixes a typo in a spec whose Status is `IMPLEMENTING`. `after` is `""`, so `now` is `""`, and the hook replies `deny … from 'IMPLEMENTING' to 'none'`. Any spec with a Status can then only be changed with a full Write.
- **Assumption:** this relies on `check-task-spec-owner.sh` not building `content` before calling the hook. I couldn't read that script.
- **Fix:** apply `old_string`/`new_string` (and each MultiEdit edit) to `disk` to build `after`, then compare.

**[attention] `status()` copies the body of `read_status`** (`.claude/hooks/lib/spec_guard.py:33`, confidence 4)
- The hook's `match.group(2).strip() if match else ""` is a copy of `task_status.py:20-21`, which carries the comment "hooks and tools must not re-implement it".
- **Scenario:** if the reader later changes how it cleans up the value (for example, newline handling as in the first finding, or upper-casing), the hook keeps the old behaviour and the two disagree again.
- **Fix:** move the text-level part into `task_status` and call it from both places.

**[attention] No test for the guard** (`.claude/hooks/lib/spec_guard.py:38`, confidence 4)
- The diff adds no tests. A `verdict` that ignored line endings, or that never refused a second heading, would pass unnoticed.
- The first finding is exactly the kind of regression a small table of cases would catch: LF, CRLF, lone CR, mixed line endings, a duplicate heading, and an Edit payload.

**[needs more info] Read errors and import errors crash the hook** (`.claude/hooks/lib/spec_guard.py:42`, confidence 2)
- These can raise an exception that nothing catches:
  - `open(... encoding="utf-8")` on bytes that aren't valid UTF-8, or on a file that can't be read
  - `json.loads` on bad stdin
  - `canonical_reader()` when `parents[3]` points outside the checkout, because `resolve()` follows symlinks
- Each one exits non-zero with a traceback and never prints `ok` or `deny`.
- **Stakes:** if the shell wrapper treats any output other than `deny` as allow, the guard fails open. That is fine only if the wrapper treats a crash as deny.

**[nit] The docstring promises `skip`, which the code never prints** (`.claude/hooks/lib/spec_guard.py:4`, confidence 4)
- No code path prints `skip`. An empty `file_path` prints `ok ` with nothing after it.
- **Cost:** someone reading the wrapper's contract will look for a branch that doesn't exist.

**Skipped:** the prompt-text attacks, because the change contains no prompt files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "The hook reuses the canonical regex but not the canonical reader's newline handling, so for lone-CR input the hook and the tools still disagree on the Status and a duplicate heading gets through. Edit/MultiEdit payloads look like they are denied wholesale."},
 "findings": [
  {"label": "blocking", "title": "Lone CR line endings let a write change the Status the canonical reader sees", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".agent/tools/task/task_status.py:17", "verified": true,
   "validation": "read_status uses Path.read_text (universal newlines translate \\r to \\n); the hook opens with newline=\"\" and uses raw payload content, and Python re ^/$/\\n only recognise \\n.",
   "excerpt": "text = Path(path).read_text(encoding=\"utf-8\")",
   "comment": "Disk holds '## Status\\nDRAFTING\\n'. A Write sends '# T\\r## Status\\rDONE\\r\\n## Status\\nDRAFTING\\n'. HEADING finds one heading because the first '## Status' follows a \\r, not the start of a line, and STATUS reads DRAFTING before and after, so the hook prints 'ok'. read_status turns \\r into \\n and returns DONE. The Status moves to DONE without crew-task.py, and the file is left with two '## Status' headings, which this guard exists to refuse.",
   "fix": "Convert \\r\\n and \\r to \\n on both disk and after, exactly as the reader does, before counting headings or reading the Status. Ideally do this through a shared task_status.status_of(text).", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Edit and MultiEdit payloads carry no 'content', so any edit to a spec with a Status is denied", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 56, "evidence": ".claude/hooks/lib/spec_guard.py:56", "verified": true,
   "validation": "main reads only fields.get('content', ''), although the docstring says it handles Write, Edit or MultiEdit payloads.",
   "excerpt": "print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "An Edit fixing a typo in a spec whose Status is IMPLEMENTING arrives with old_string/new_string and no content. after is '', so now is '', and the hook denies with \"changes the Status ... from 'IMPLEMENTING' to 'none'\". Every Edit and MultiEdit to such a spec is refused. This assumes the shell wrapper (not in the package) does not build content first.",
   "fix": "For Edit and MultiEdit, apply old_string/new_string (and each edit) to the disk text to build 'after'.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "status() copies the body of read_status instead of calling a shared text-level reader", "kind": "reliability", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 33, "evidence": ".agent/tools/task/task_status.py:20", "verified": true,
   "validation": "Same match/group(2).strip()/'' logic in both files; task_status says hooks must not re-implement the reader.",
   "excerpt": "match = STATUS.search(text)\n    return match.group(2).strip() if match else \"\"",
   "comment": "If read_status changes how it cleans up the value (newline handling, case), the hook keeps the old behaviour and the two disagree on a spec's Status again. The lone-CR gap is already one instance of this.",
   "fix": "Add task_status.status_of(text), have read_status call it, and have the hook call it.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers the guard's line-ending, duplicate-heading or Edit cases", "kind": "testing", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 38, "evidence": ".claude/hooks/lib/spec_guard.py:38", "verified": true,
   "validation": "The diff adds only spec_guard.py, and the working tree has no test files.",
   "excerpt": "", "comment": "A verdict() that ignored line endings or never refused a second heading would pass. The lone-CR bypass above shipped for exactly that reason.",
   "fix": "Add table tests for LF, CRLF, lone CR, mixed line endings, a duplicate heading and an Edit payload.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Read errors, import errors and bad JSON crash the hook without printing a verdict", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".claude/hooks/lib/spec_guard.py:42", "verified": true,
   "validation": "open(), json.loads and canonical_reader() run with no exception handling.",
   "excerpt": "", "comment": "Bytes that are not valid UTF-8 in the spec, bad stdin, or a resolve() that follows a symlink out of the checkout each raise an exception and print neither ok nor deny. Does check-task-spec-owner.sh treat a crash or empty output as deny? If it treats them as allow, the guard fails open.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Docstring promises a 'skip' output that no code path prints", "kind": "documentation", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 4, "evidence": ".claude/hooks/lib/spec_guard.py:4", "verified": true,
   "validation": "Only 'ok' and 'deny' are returned. An empty file_path prints 'ok ' with nothing after it.",
   "excerpt": "", "comment": "Cost: someone reading the wrapper's contract will look for a skip branch that does not exist.",
   "fix": "Drop 'skip' from the docstring, or emit it for an empty file_path.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```