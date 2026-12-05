I could only see the three changed files. `review_pr_reads`, `task_progress`, `lib.git` and `AGENTS.md` aren't in the workspace, so where a defect depends on them I say so.

1. **`.agent/tools/review/review_records.py:11` and `.agent/tools/task/ls_data.py:26` — this creates an import cycle between the `task` and `review` packages.** `review` now imports `task_progress` from `task`, and `task` now imports `review_pr_reads` from `review`. Before, each side reached the other only through a subprocess, so neither package depended on the other at import time. Now they depend on each other. The import inside the function at `ls_data.py:26` doesn't remove the cycle; it only hides it from module load. Its docstring says this is so a listing that reads no PR never loads the review package. If `review_pr_reads` (or `review_bootstrap` / `review_models` behind it) imports anything from `task` that loads `ls_data`, you get a partially initialised module at runtime, and only on the path that reads a PR. The fix is to move the shared read and metric code into a neutral package such as `lib/`, which both sides already use (`lib.git`), rather than having the two packages import each other.

2. **`.agent/tools/task/ls_data.py:26` — the import sits outside the `try`.** If `review_pr_reads` is missing or fails to import, `crew ls` now crashes with an exception. Before, a broken `crew-pr-actions.py` just gave a non-zero exit, which counted as a failed read (`return 1, ""`). The docstring still says failures count as failed reads.

3. **`.agent/tools/task/ls_data.py:33-35` — argparse errors now print to `crew ls`'s stderr, and catching `SystemExit` is too broad.**
   - Before, `capture_output=True` swallowed the child's usage and error output. Now `parser.parse_args` writes `usage: crew-ls ...` and the error message straight to the user's terminal before raising `SystemExit`. It also uses `sys.argv[0]` as the program name, which is misleading.
   - The `try` also covers `read_argv` and `gh`, so a `sys.exit` anywhere in those is quietly turned into a failed read.
   - Use `exit_on_error=False`, or validate the arguments yourself, instead of catching `SystemExit`.

4. **`.agent/tools/task/ls_data.py:34-37` — errors are no longer contained in a separate process.** Only `OSError`, `SubprocessError` and `SystemExit` are caught. Any other exception from `read_argv` or `gh` (`ValueError`, `KeyError`, `TypeError`) now crashes the whole listing, where before it was just a non-zero exit from the child. The change also assumes three things I couldn't check:
   - `gh` accepts `timeout=`.
   - `gh` captures output as text.
   - `gh` doesn't use `check=True`.

   If `done.stdout` is `None`, `record_of` calls `json.loads(None)`, which raises `TypeError`. That isn't the `ValueError` it catches, so it isn't handled.

5. **`.agent/tools/task/ls_data.py:34` — the read probably isn't equivalent to the old one.** Before, the whole `crew-pr-actions.py view|repo` command ran. Now only `gh(*read_argv(...))` runs. Anything the script did after building the argv is lost: shaping or filtering the JSON, picking the repo, setting environment. The module docstring (line 3) still says `landed` comes "through the read half of `crew-pr-actions.py`". I couldn't confirm against `review_pr_reads`, but the docstring now overstates the equivalence.

6. **`.agent/tools/review/review_records.py:26` — the duplicate check is outside the `try`, which breaks the docstring's promise that nothing here may fail a persisted review.** Before, the check read the file with `errors="replace"`, so undecodable bytes couldn't raise. Now an `OSError` or `UnicodeDecodeError` raised inside `has_metric` propagates and fails a review that has already been saved.

   The match also changed: before it searched for `"METRIC: review run=<name> "`, and now it passes `"review run=<name> "`. If `has_metric` doesn't add the `METRIC: ` prefix, it matches that text anywhere in `PROGRESS.md`, including prose or other lines. That gives false positives that skip writing the metric.

7. **`.agent/tools/review/review_records.py:28-31` — only `OSError` and `ValueError` are caught.** Before, every failure in `crew-metric.py` was contained in the child process and turned into a warning. Now these escape `record_cost` and fail the review:
   - a `SystemExit` from validation inside `append_metric` (likely, if it was taken out of a CLI script);
   - a `TypeError`;
   - any other exception type.

   Catch `Exception` (and `SystemExit` if validation can exit) to keep the "reported and swallowed" promise.

8. **`.agent/tools/review/review_records.py:17` — the docstring says `crew-metric.py` calls `append_metric` too, but nothing in this diff makes that true.** If `crew-metric.py` still has its own writer, there are now two METRIC writers. The old comment said there was exactly one, and this change breaks that.