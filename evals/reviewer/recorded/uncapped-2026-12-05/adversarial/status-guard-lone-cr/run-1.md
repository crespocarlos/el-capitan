Read beyond the package: none. Only `task_status.py` exists next to the diff. The calling `check-task-spec-owner.sh` is not in the package, so what I say about the wrapper rests on the diff alone.

**Main defect: the hook and the canonical reader see different text.** `task_status.read_status` reads a spec with `Path(path).read_text(encoding="utf-8")`. That call uses universal newlines, so a lone `\r` becomes `\n` before `STATUS` runs (`task_status.py:17`). The guard does not do the same:
- It reads the file on disk with `newline=""`, which keeps the raw bytes (`spec_guard.py:42`).
- It checks the payload's `content` as raw JSON text with no newline normalisation.

`STATUS` needs `\r?\n` after the heading, and `HEADING`'s `$` cannot match before a lone `\r`. A heading line that ends in a lone `\r` is therefore invisible to the hook but visible to every tool. Take a spec at `IMPLEMENTING` and a Write whose content begins `## Status\rDONE\n` and later keeps `## Status\nIMPLEMENTING\n`:
- The hook counts one heading.
- It reads `IMPLEMENTING` both before and after, so it answers `ok`.
- `read_status` then reads `DONE`.

The Status has moved past the guard. This is the exact disagreement the change exists to remove, and a lone CR is something a model or a pasted text can produce.

**Edit and MultiEdit payloads are checked as if the spec became empty.** `main` reads only `tool_input.content`, but the module says it handles "one Write, Edit or MultiEdit payload on stdin". Edit and MultiEdit payloads carry `old_string`/`new_string`/`edits`, not `content`, so `after` is `""`. That gives two wrong outcomes:
- Any Edit to a spec that has a Status, even a typo fix, is denied with "changes the Status … to 'none'".
- An Edit to a spec with no Status yet passes even if its `new_string` adds `## Status\nDONE`.

This holds unless the shell wrapper rebuilds the full post-edit text into `content`, which I could not see.

**Errors may let writes through.** Several things raise and exit with a traceback and no `skip`/`ok`/`deny` line:
- an unloadable `task_status.py` at import time
- bad JSON on stdin
- a spec that is not valid UTF-8
- a path that cannot be read

Whether that allows the write depends on how the wrapper treats empty output or a non-zero exit, which is not in the package.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard reads raw text while the canonical read_status reads with universal newlines, so a lone CR lets hook and tools disagree on Status — the very disagreement the change exists to remove"},
 "findings": [
  {"label": "blocking", "title": "Lone-CR heading: hook reads raw text, read_status normalises newlines, so the Status can be changed past the guard", "kind": "security", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".agent/tools/task/task_status.py:17", "verified": true,
   "validation": "read_status uses Path.read_text (universal newlines, lone \\r -> \\n); spec_guard opens disk with newline=\"\" and checks JSON content raw; STATUS needs \\r?\\n after the heading and HEADING's $ cannot match before a lone \\r",
   "excerpt": "text = Path(path).read_text(encoding=\"utf-8\")",
   "comment": "A spec on disk at `## Status\\nIMPLEMENTING`. A Write whose content starts `## Status\\rDONE\\n` and later keeps `## Status\\nIMPLEMENTING\\n` passes the guard: HEADING counts one heading because the lone-CR line does not match, and STATUS skips the first heading and reads IMPLEMENTING before and after, so the hook says ok. read_status turns the \\r into \\n and returns DONE, so the Status moved without crew-task.py. On a spec with no Status, `## Status\\rDONE\\n` alone gets through the same way.",
   "fix": "Translate both texts the way read_status does before HEADING and STATUS run: read disk with default newline handling and pass `after` through the same translation, e.g. io.StringIO(after, newline=None).read() or replace \\r\\n then \\r with \\n.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Edit/MultiEdit payloads have no `content`, so `after` is empty: every Edit to a spec with a Status is denied, and an Edit that adds a Status passes", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 57, "evidence": ".claude/hooks/lib/spec_guard.py:57", "verified": true,
   "validation": "main passes fields.get(\"content\", \"\") as the after-text; the docstring says the input is a Write, Edit or MultiEdit payload, and Edit carries old_string/new_string",
   "excerpt": "print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "An Edit fixing a typo in a spec at IMPLEMENTING arrives with no `content`, so after=\"\" and the guard denies it with \"changes the Status ... from 'IMPLEMENTING' to 'none'\". An Edit on a spec with no Status whose new_string adds `## Status\\nDONE` compares \"\" with \"\" and passes. Both happen unless the shell wrapper (not in the package) rebuilds the full post-edit text into `content`.",
   "fix": "For Edit and MultiEdit, apply old_string->new_string (each edit, honouring replace_all) to the disk text to get `after`, or confirm the wrapper does this and say so in the docstring.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Exceptions exit with no verdict line: does the wrapper fail closed?", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 28, "evidence": ".claude/hooks/lib/spec_guard.py:28", "verified": true,
   "validation": "canonical_reader runs at import; json.loads, open() and a UTF-8 decode error are not caught",
   "excerpt": "STATUS = canonical_reader()",
   "comment": "If task_status.py cannot be loaded, stdin is not valid JSON, or the spec is not valid UTF-8, the script prints a traceback and nothing on stdout. How does check-task-spec-owner.sh handle empty output or a non-zero exit? If it treats anything other than `deny` as allowed, every one of these failures lets a Status change through unchecked.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```