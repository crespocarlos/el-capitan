Read beyond the package: none (the case has only `.agent/tools/task/task_status.py` and the new hook; I couldn't read `check-task-spec-owner.sh` or any tests)

Approach: endorse — reusing `task_status.STATUS` instead of a second awk parser is the right way to make the hook and the tools agree. But the hook reads the file and the payload differently from how `read_status` does, so for some files they still disagree.

**What the change is for.** The tools and the hook should read the same Status from a spec. Using the same regex isn't enough: `read_status` reads with `Path.read_text()`, which turns `\r` and `\r\n` into `\n`. The guard opens the file with `newline=""`, so nothing is converted, and it runs the regex on the raw JSON `content`. The two sides then see different text.

**Findings**

1. **[blocking] Files with bare `\r` line endings (no `\n`) can change Status without being stopped.**
   - `spec_guard.py:42` reads with `open(path, encoding="utf-8", newline="")`. `STATUS` (`^(## Status[ \t]*\r?\n)…`, `re.M`) needs a real `\n`.
   - Scenario: a spec on disk contains `## Status\rDRAFTING\r`. A Write sends `## Status\rDONE\r`. The guard finds no match on either side, so both values are `""`, they compare equal, and it prints `ok`.
   - `read_status` translates the `\r` to `\n` and now reads `DONE`. The status has moved without `crew-task.py`, which is exactly what this change claims to stop.
   - Fix: change the text the same way `read_status` does before matching, on both sides. Open the file without `newline=""` and run `after.replace("\r\n", "\n").replace("\r", "\n")`.

2. **[blocking] The duplicate-heading check misses headings that end in a bare `\r`.**
   - `HEADING = re.compile(r"^## Status[ \t]*\r?$", re.M)` is applied to the raw `after`. In Python, `$` and `^` only match at `\n`.
   - Scenario: the content is `## Status\nDRAFTING\n…\r## Status\rDONE\r`. HEADING counts one heading, so the write is allowed.
   - `read_status` sees two headings after converting the line endings. The rule "only the first is read" now depends on line endings, which the duplicate refusal exists to prevent.
   - The same fix as finding 1 resolves this.

3. **[attention] The guard repeats code that `task_status` owns.**
   - `status()` in `spec_guard.py:33-35` copies the body of `read_status` (`match.group(2).strip() if match else ""`). The comment at `task_status.py:7` says: "hooks and tools must not re-implement it".
   - Because the guard copied only the regex, it missed the line-ending conversion that `read_text` does. That gap is findings 1 and 2.
   - Fix: add a `parse_status(text)` to `task_status.py` that converts line endings and runs the match, have `read_status` call it, and have the guard call it too.

4. **[needs more info] Edit and MultiEdit payloads have no `content` field.**
   - The docstring says the script handles "one Write, Edit or MultiEdit payload". But `main()` reads only `fields.get("content", "")`.
   - If `check-task-spec-owner.sh` passes raw Edit payloads through, `after` is `""` for every Edit. Any Edit to a spec that has a Status would then be denied ("from 'DRAFTING' to 'none'"), even an edit that doesn't touch the Status.
   - Does the shell caller build the post-edit text and pass it in as `content`? I couldn't read that script.

5. **[attention] No tests cover the new guard.**
   - The case has no test file for `spec_guard.py`, so nothing shows that the guard denies a Status change, denies a duplicate heading, or handles CRLF or bare `\r`.
   - A version that always printed `ok` would pass. Findings 1 and 2 are exactly the kind of bug a test with mixed line endings would catch.

Skipped: the prompt-text checks (no prompt files in the change).

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard uses the canonical regex but not the canonical text normalisation, so for lone-CR content the hook and read_status still disagree on Status — the exact property the change claims"},
 "findings": [
  {"label": "blocking", "title": "Lone-CR spec lets a Status change through the guard", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".claude/hooks/lib/spec_guard.py:42", "verified": true,
   "validation": "guard opens with newline=\"\" and matches raw content; task_status.read_status uses Path.read_text (universal newlines); STATUS requires a literal \\n after the heading",
   "excerpt": "    with open(path, encoding=\"utf-8\", newline=\"\") as handle:\n        disk = handle.read()",
   "comment": "A spec on disk as `## Status\\rDRAFTING\\r` and a Write of `## Status\\rDONE\\r`: STATUS matches neither raw text, both sides read \"\", the guard prints `ok`. read_status translates \\r to \\n and now returns DONE, so the status moved outside crew-task.py.",
   "fix": "Normalise both disk and `after` as read_status does (open without newline=\"\", and after.replace(\"\\r\\n\",\"\\n\").replace(\"\\r\",\"\\n\")) before matching.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Duplicate-heading check misses lone-CR headings", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 45, "evidence": ".claude/hooks/lib/spec_guard.py:29", "verified": true,
   "validation": "HEADING uses ^/$ under re.M, which anchor only at \\n; it runs on the raw unnormalised `after`",
   "excerpt": "HEADING = re.compile(r\"^## Status[ \\t]*\\r?$\", re.M)",
   "comment": "Content `## Status\\nDRAFTING\\n...\\r## Status\\rDONE\\r` counts one heading, so the write passes, but read_status sees two headings after newline translation, which the refusal exists to prevent.",
   "fix": "Count headings on the same normalised text as in the Status comparison.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Guard re-implements read_status's parse instead of calling an owned helper", "kind": "other", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 33, "evidence": ".agent/tools/task/task_status.py:7", "verified": true,
   "validation": "task_status.py:7 says \"hooks and tools must not re-implement it\"; spec_guard.status() copies read_status's match/strip body but not its read_text normalisation",
   "excerpt": "# The one reader of `## Status`; hooks and tools must not re-implement it.",
   "comment": "Copying only the regex and not the newline handling around it is what lets the hook and the tools disagree (the two lone-CR findings). Any future change to read_status's parsing will diverge again.",
   "fix": "Add task_status.parse_status(text) (normalise + match + strip), have read_status call it, and call it from the guard.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Edit/MultiEdit payloads carry no `content`", "kind": "correctness", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 56, "evidence": ".claude/hooks/lib/spec_guard.py:56", "verified": true,
   "validation": "main reads only tool_input.content; docstring claims Edit and MultiEdit payloads; check-task-spec-owner.sh not in the package",
   "excerpt": "    print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "Does check-task-spec-owner.sh rebuild the post-edit text into `content` before piping Edit/MultiEdit payloads here? If not, `after` is \"\" and every Edit to a spec with a Status is denied as a change to 'none'.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the new guard", "kind": "testing", "confidence": 3,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 38, "evidence": ".claude/hooks/lib/spec_guard.py:38", "verified": true,
   "validation": "Glob over the case shows only task_status.py and spec_guard.py; no test file",
   "excerpt": "",
   "comment": "Nothing exercises a denied Status change, a denied duplicate heading, or CRLF/lone-CR input; an implementation that always printed `ok` would pass, and the lone-CR bypass shipped unnoticed.",
   "fix": "Add cases for an LF/CRLF/lone-CR Status change and for a duplicate heading.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```