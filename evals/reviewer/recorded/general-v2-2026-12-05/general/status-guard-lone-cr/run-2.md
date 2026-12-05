Read beyond the package: none (I read only `.agent/tools/task/task_status.py`, which the package supplies, and listed the case files)

**Approach: endorse** — I would build it this way: making the hook reuse `task_status.STATUS` instead of keeping its own awk copy fixes the real problem, which is two readers of one value. But as built, the hook and the tools still disagree, and one tool shape is handled wrongly.

**Verdict: request changes.** There are two blocking bugs. Files with lone-CR line endings let a Status change through, and every Edit or MultiEdit is judged against an empty file.

I skipped the prompt-text attacks because the change has no prompt surface.

### [blocking] The hook reads newlines differently from the tool, so lone-CR specs slip past
`read_status` reads the spec with `Path.read_text(encoding="utf-8")`. That uses universal newlines, so a lone `\r` becomes `\n` before `STATUS` runs. `verdict` opens the file with `newline=""` and checks the raw payload `content`, so a lone `\r` stays as it is. `STATUS` needs `\r?\n` after the heading, so the raw text never matches.

**Failure scenario:**
1. A spec on disk reads `## Status\rDONE\r…`. `crew-task.py` and `read_status` both read it as `DONE`.
2. An agent Writes the same file with `## Status\rAPPROVED\r…`.
3. The guard sees `before = ""` and `now = ""` and answers `ok`.
4. Every tool now reads `APPROVED`. The Status moved without going through `crew-task.py`.

The two-heading check `HEADING` has the same gap: two lone-CR `## Status` headings count as zero, while `read_status` sees two. So the change's claim that the hook and every tool agree does not hold. They share a regex but not the text it runs on.

**Fix:** put the newline handling in one place. Add a text-level `status_of(text)` to `task_status`, have it normalise `\r\n` and `\r` to `\n`, and make `read_status` call it. The guard then calls `status_of` on both the file on disk and `after`, and runs `HEADING` on the normalised `after`.

### [blocking] Edit and MultiEdit payloads have no `content`, so the guard compares against an empty file
The docstring says the guard takes "one Write, Edit or MultiEdit payload", but `main` passes `fields.get("content", "")`. Edit sends `old_string`/`new_string`, and MultiEdit sends `edits`. Neither sends `content`, so `after` is always `""`.

**Failure scenarios:**
- An agent fixes a typo with Edit in a spec whose Status is `IMPLEMENTING`. The guard denies it with "changes the Status … from 'IMPLEMENTING' to 'none'". Every edit to every live spec is refused.
- An Edit that adds `## Status\nDONE` to a spec with no Status yet compares `""` with `""` and passes.

**Fix:** rebuild the text after the write: apply `old_string` → `new_string` (honouring `replace_all`), or each entry in `edits` in order, to the text on disk. Then run `verdict` on the result. If the payload has no `content` and no edits, deny rather than treat it as empty.

### [attention] A new spec written with two `## Status` headings is accepted
`if not os.path.exists(path): return f"ok {path}"` runs before the `HEADING` check, so the duplicate-heading rule only covers files that already exist.

**Failure scenario:** a Write that creates `tasks/x/spec.md` with `## Status\nDRAFTING\n…\n## Status\nDONE\n` gets `ok`. Readers then take `DRAFTING`, while a human reading the bottom of the file sees `DONE`. That is exactly the confusion the rule exists to stop.

**Fix:** run the heading count before the existence check.

### [needs more info] What happens when the guard crashes?
These failures raise before anything is printed:
- `canonical_reader()` runs at import, so a missing or moved `task_status.py` raises.
- A non-UTF-8 spec or bad JSON on stdin also raises.

In each case stdout is empty. I could not read `check-task-spec-owner.sh` because it is not in the package, so I can't tell what it does with empty output. If it treats "not deny" as allow, any of these errors lets a Status write through. If it denies, the operator gets no message saying what to fix. This also needs a test that feeds a broken payload in.

### [needs more info] `resolve()` and symlinked hooks
The docstring says "the checkout this hook links into", but `Path(__file__).resolve()` follows symlinks. If `.claude/hooks` links to a shared copy, `parents[3]` points at that copy's repo, not the checkout being edited. The guard would then load another checkout's `task_status.py`, and the two readers could drift apart again. Is the hook directory ever installed as a symlink?

### [nit] `status()` repeats part of the canonical reader
`match.group(2).strip() if match else ""` copies the body of `read_status`, while `task_status.py` says "hooks and tools must not re-implement it". The cost is that a later change to how the value is cleaned would have to be made in two files. The `status_of(text)` helper from the first finding removes the copy.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "reusing STATUS is the right fix, but the guard reads raw text while read_status uses universal newlines, so lone-CR specs still disagree, and Edit/MultiEdit payloads are judged against an empty content"},
 "findings": [
  {"label": "blocking", "title": "Guard reads raw newlines while read_status normalises them; lone-CR spec lets a Status change through", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".agent/tools/task/task_status.py:17", "verified": true,
   "validation": "read_status uses Path.read_text (universal newlines, \\r -> \\n); spec_guard opens with newline=\"\" and checks raw payload content; STATUS requires \\r?\\n after the heading", "excerpt": "text = Path(path).read_text(encoding=\"utf-8\")",
   "comment": "A spec on disk as `## Status\\rDONE\\r…` reads DONE through read_status/crew-task.py. A Write of `## Status\\rAPPROVED\\r…` gives the guard before=\"\" and now=\"\" (STATUS never matches raw lone-CR text), so it prints `ok` and every tool now reads APPROVED. HEADING likewise counts two lone-CR `## Status` headings as zero. The hook and the tools share a regex but not the text it runs on.",
   "fix": "Add a text-level status_of(text) to task_status that normalises \\r\\n and \\r to \\n, make read_status call it, and use it (and a normalised `after` for HEADING) in the guard.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Edit/MultiEdit payloads have no `content`, so every Edit to a spec with a Status is denied", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 56, "evidence": ".claude/hooks/lib/spec_guard.py:56", "verified": true,
   "validation": "main passes fields.get(\"content\", \"\"); the docstring says the guard takes Write, Edit or MultiEdit payloads, and Edit/MultiEdit carry old_string/new_string/edits instead", "excerpt": "print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "An Edit fixing a typo in a spec whose Status is IMPLEMENTING gives after=\"\", so the guard denies it with \"changes the Status … from 'IMPLEMENTING' to 'none'\": every edit to a live spec is refused. An Edit adding `## Status\\nDONE` to a spec without one compares \"\" with \"\" and passes.",
   "fix": "Rebuild the post-write text by applying old_string->new_string (honouring replace_all) or each entry in `edits` to the text on disk, then run verdict on it; deny when neither content nor edits is present.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Duplicate-heading check skipped for new files", "kind": "correctness", "confidence": 5,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 40, "evidence": ".claude/hooks/lib/spec_guard.py:40", "verified": true,
   "validation": "the existence check returns ok before the HEADING count runs", "excerpt": "if not os.path.exists(path):\n        return f\"ok {path}\"",
   "comment": "A Write creating a new spec with `## Status\\nDRAFTING` and a later `## Status\\nDONE` gets `ok`. Readers take DRAFTING while the file visibly also says DONE, which is the ambiguity the rule exists to refuse.",
   "fix": "Run the HEADING count before the existence check.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "A crash in the guard prints nothing; the wrapper's handling of that is unknown", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 28, "evidence": ".claude/hooks/lib/spec_guard.py:28", "verified": true,
   "validation": "canonical_reader() runs at import; json.loads and the utf-8 open are unguarded; check-task-spec-owner.sh is not in the package", "excerpt": "STATUS = canonical_reader()",
   "comment": "If task_status.py moves, stdin JSON is malformed, or a spec is not UTF-8, the guard raises and prints nothing. What does check-task-spec-owner.sh do with empty output? If it treats non-deny as allow, these errors let a Status write through; if it denies, the operator gets no message saying what to fix.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "resolve() follows symlinks, so a linked hook may load another checkout's task_status", "kind": "correctness", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 20, "evidence": ".claude/hooks/lib/spec_guard.py:20", "verified": true,
   "validation": "Path(__file__).resolve().parents[3] is used, while the docstring says the hook 'links into' the checkout", "excerpt": "source = Path(__file__).resolve().parents[3] / \".agent\" / \"tools\" / \"task\" / \"task_status.py\"",
   "comment": "Is .claude/hooks ever installed as a symlink to a shared copy? If so, resolve() lands in that copy's repo, and the guard reads a task_status.py that can differ from the checkout's, so the two readers drift apart again.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "status() repeats read_status's extraction", "kind": "other", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 33, "evidence": ".agent/tools/task/task_status.py:21", "verified": true,
   "validation": "both do `match.group(2).strip() if match else \"\"`; task_status says hooks must not re-implement the reader", "excerpt": "",
   "comment": "The value cleanup now lives in two files; a later change to it in task_status would silently not reach the hook. A text-level helper in task_status removes the copy.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```