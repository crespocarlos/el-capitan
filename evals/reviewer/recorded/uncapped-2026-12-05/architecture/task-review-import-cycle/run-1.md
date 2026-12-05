Read beyond the package: none. Only `task_bootstrap.py` and `TOOLS.md` were available, and `review_pr_reads`, `task_progress`, `lib/git.py`, `crew-pr-actions.py` and `crew-metric.py` are not in the case files.
code search unreachable: used text search

**Approach: redirect.** Calling in process instead of shelling out is the right goal. But the shared pieces should move down into `lib`, not be imported across packages: as built, `task` and `review` now import each other.

**Alternatives considered:**
- **Keep the subprocess calls (don't build it).** Their best case is that the two packages stay independent. They lose because every PR read and every cost line spawns an interpreter, and errors come back as text on stderr instead of exceptions. Removing that is the reason for this change.
- **Move the shared code into `lib`.** The PR read argv builder would sit beside `gh` in `lib/git.py` or a new `lib/pr_reads.py`. The METRIC append and check would go in `lib/metrics.py`. `crew-pr-actions.py`, `crew-metric.py`, `ls_data` and `review_records` would all call these. Every package can already import `lib` (`task_bootstrap.py:13` puts `.agent/tools` on `sys.path`), so there is still one owner per fact and no package imports the other. This is better than the chosen approach.
- **Import across packages (the chosen approach).** It is the smallest diff. But it creates a two-way edge between packages, and the change already needs a deferred import to cope with it (`ls_data.py` imports `review_pr_reads` inside the function).

**Likely next changes and their cost:**
- **Another `task` module needs a review helper, or a review module needs task state.** Under this design, each one adds another deferred import or risks a real import cycle at load time. With `lib`, it is just another import.
- **A third tool needs to write a METRIC line.** Under this design it has to import from `task`. With `lib`, it imports `lib.metrics`.

**Findings**

1. **[blocking] The `task` and `review` packages now import each other.** `review_records.py:11` imports `task_progress`, and `ls_data.py:27` imports `review_pr_reads`.
   - `TOOLS.md:5-12` gives a one-way import order inside each package ("a module never imports back into one that imports it"). This change adds cross-package edges in both directions and leaves that order unchanged.
   - The deferred import in `read_pr_actions` is the workaround that shows the problem. A later edit that moves it to the top of the file, or a review module that starts importing something from `task_progress` up through `ls_data`, turns this into a partially-initialised import cycle when `crew ls` or the review starts.
   - Fix: move both shared pieces into `lib`, as described above.

2. **[needs more info] `ls_data` now repeats what `crew-pr-actions.py` does when it runs a read.** It rebuilds the `view`/`repo` parser and calls `gh(*read_argv(...))` itself, instead of going through the script's own `main`.
   - If `crew-pr-actions.py` changes gh's output after `read_argv` (reformats JSON, adds fields, maps exit codes), `crew ls` now parses raw gh output instead. It would show the wrong PR state with no error.
   - The question that settles it: is `crew-pr-actions.py view`/`repo` exactly `gh(*read_argv(...))` with nothing done to the output? I could not read that script.

3. **[needs more info] The duplicate check may no longer match the old one.** The old code searched `PROGRESS.md` for `"METRIC: review run=<name> "`. The new call is `has_metric(owner, "review run=<name> ")`.
   - If `has_metric` does not add the `METRIC: ` prefix and match from it, a line that only mentions `review run=X ` elsewhere would skip the write, and the cost line would be silently lost. A looser match could also stop a real METRIC line from being recognised, so the line gets written twice.
   - I could not read `task_progress.py` to check.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "removing the subprocess calls is right, but importing across packages creates a task<->review dependency in both directions (already needing a deferred import) where moving the shared read and METRIC helpers into lib would avoid it"},
 "findings": [
  {"label": "blocking", "title": "task and review packages now import each other; move the shared helpers into lib", "kind": "other", "confidence": 4,
   "file": ".agent/tools/task/ls_data.py", "line": 27, "evidence": ".agent/tools/review/review_records.py:11", "verified": true,
   "validation": "review_records.py:11 imports task_progress; ls_data.py imports review_pr_reads inside read_pr_actions; TOOLS.md:5-12 gives one-way import order inside each package and has no cross-package edge",
   "excerpt": "from task_progress import append_metric, has_metric",
   "comment": "After this change, review_records (review) imports task_progress (task), and ls_data (task) imports review_pr_reads (review), so the two packages depend on each other. The deferred import in read_pr_actions is already a workaround for this. A later edit that moves it to the top of the file, or a review module that starts importing something from task_progress up through ls_data, gives a partially-initialised import cycle when crew ls or the review starts. TOOLS.md's rule that a module never imports back into one that imports it no longer holds between packages.",
   "fix": "Move the PR read argv builder (beside gh in lib/git.py, or a new lib/pr_reads.py) and append_metric/has_metric (a new lib/metrics.py) into lib. Have crew-pr-actions.py, crew-metric.py, ls_data and review_records all import from lib, and drop the deferred import.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "ls_data repeats how crew-pr-actions.py runs a read instead of calling it", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/ls_data.py", "line": 34, "evidence": ".agent/tools/task/ls_data.py:34", "verified": true,
   "validation": "ls_data builds its own view/repo parser and calls gh(*read_argv(...)) directly; crew-pr-actions.py was not in the package",
   "excerpt": "done = gh(*read_argv(args.command, args), timeout=45)",
   "comment": "Is crew-pr-actions.py view/repo exactly gh(*read_argv(...)), with nothing done to gh's output or exit code? If the script reformats JSON, adds fields or maps exit codes, crew ls now parses raw gh output and can show the wrong PR state with no error.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "has_metric may not match the old 'METRIC: review run=X ' check", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/review/review_records.py", "line": 26, "evidence": ".agent/tools/review/review_records.py:26", "verified": true,
   "validation": "the old code searched PROGRESS.md for 'METRIC: review run=<name> '; the new call passes 'review run=<name> ', and task_progress.py was not in the package",
   "excerpt": "if has_metric(owner, f\"review run={review_dir.name} \"):",
   "comment": "Does has_metric add the 'METRIC: ' prefix and match from it? If it searches for the bare substring, a line that only mentions 'review run=X ' elsewhere skips the write and the cost line is silently lost. A looser match could also stop a real METRIC line from being recognised, so the line gets written twice.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```