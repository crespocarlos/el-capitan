Read beyond the package: `.agent/tools/task/task_bootstrap.py`, `.agent/tools/TOOLS.md` (the case holds only the four files; `review_pr_reads`, `task_progress` and `lib.git` are not present, so I could not read them)

Approach: redirect — dropping the subprocess calls is the right goal, but `crew ls` should call a typed read function in `review_pr_reads`, not rebuild `crew-pr-actions.py`'s argparse tree just to turn an argv back into a gh call. The change also makes `task` and `review` depend on each other, which no doc records.

## Review

**What the change is for.** Two sibling tools stop starting a new Python process to call each other. `crew ls` now reads a PR without running `crew-pr-actions.py`, and a review writes its cost line without running `crew-metric.py`. Both swaps are reasonable. The METRIC one is clean: `append_metric` is still the only writer, and the old comment explaining why a subprocess was needed is gone.

**Attacks I ran:**
- **Behaviour, Code, Design, User flow:** run.
- **Prompt text:** skipped, because the change has no prompt files.

### Findings

1. **[attention] `ls_data.read_pr_actions` rebuilds the CLI parser instead of calling a function** (`ls_data.py:28-34`)
   - The new code builds an `ArgumentParser`, registers `view` and `repo` through `add_read_parser`, and parses argv in process. That is a second copy of `crew-pr-actions.py`'s dispatch.
   - Failure scenario: someone adds a third read command, or changes how `view` builds its arguments, in `crew-pr-actions.py`. `ls_data`'s hard-coded `("view", "repo")` tuple doesn't follow. The parse then raises `SystemExit`, which is caught and returned as `1, ""`. `crew ls` silently shows no `landed` state, and nobody is told why.
   - Two smaller costs:
     - The parse error writes a usage message to `crew ls`'s stderr. The old subprocess captured that output.
     - Catching `SystemExit` hides real bugs as "PR not readable".
   - Fix: export something like `review_pr_reads.read(command, **fields) -> CompletedProcess` and call it with typed values.

2. **[attention] `task` and `review` now import each other, and `TOOLS.md` doesn't say so** (`review_records.py:11`, `ls_data.py:26`)
   - `review_records` imports `task_progress` when the module loads. `ls_data` (task package) imports `review_pr_reads` (review package).
   - `TOOLS.md` lists a dependency order only within each package. It states the rule "a module never imports back into one that imports it". Nothing documents which cross-package edges are allowed.
   - Failure scenario: someone later adds `review_pr_reads` (or a module it imports) → `review_records`, or `task_progress` → anything in `review`. That creates a real import cycle at load time, and it fails only on the path that runs `crew ls` with a DONE task.
   - The import inside the function body is the usual way such a cycle gets hidden. Its stated reason ("a listing that reads no PR never loads it") is about load speed, not dependency direction.
   - Fix: add the two cross-package edges to `TOOLS.md`'s order, or move the shared read and metric code into `lib`.

3. **[needs more info] Can `append_metric` or `has_metric` raise anything other than `OSError` or `ValueError`?** (`review_records.py:26-31`)
   - The docstring promises "Nothing here may fail a review that already persisted". Before, a separate process kept every failure away from the review. Now the guarantee depends on what `task_progress` actually raises, and `has_metric` sits outside the `try` block.
   - Stakes: if either function can raise some other error (a lock timeout, a custom error, or `UnicodeDecodeError` from a read without `errors="replace"`), a review that was already saved exits non-zero. I could not read `task_progress.py`.

4. **[needs more info] Does `has_metric` add the `METRIC: ` prefix?** (`review_records.py:26`)
   - The old check looked for `"METRIC: review run=<name> "` in `PROGRESS.md`. The new call passes only `"review run=<name> "`.
   - Stakes: if `has_metric` searches for that text anywhere in the file, any note that mentions the run is taken as already recorded, and the cost line is never written.

5. **[needs more info] Does `crew-pr-actions.py` do anything after its gh call?** (`ls_data.py:34`)
   - The new code returns gh's raw stdout from `read_argv`.
   - Stakes: if the script reshaped gh's output (for example, `repo` printing a JSON object built from several fields), `record_of` now gets different JSON. `landed` is then misread or silently returns `None`.

6. **[nit] Stale module docstring in `ls_data.py`.** Line 3 still says the read goes "through the read half of `crew-pr-actions.py`". Cost: it points readers to the script that is no longer run.

There are no tests in the package for either new in-process path. I could not check whether existing tests cover them.

```crew-reply
{"assessment": {"word": "approve", "clause": "removing the cross-tool subprocesses meets the goal and the METRIC path keeps one writer; the PR read reparses a CLI argv instead of calling a function, and the new task<->review edges are undocumented"},
 "findings": [
  {"label": "attention", "title": "ls_data rebuilds crew-pr-actions' argparse tree instead of calling a typed read", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/ls_data.py", "line": 28, "evidence": ".agent/tools/task/ls_data.py:28", "verified": true,
   "validation": "read_pr_actions builds an ArgumentParser, registers only (\"view\", \"repo\") via add_read_parser, parses argv, and catches SystemExit",
   "excerpt": "    for command in (\"view\", \"repo\"):\n        add_read_parser(commands, command)\n    try:",
   "comment": "This copies crew-pr-actions.py's dispatch. If a read command is added, or the view/repo arguments change there, the hard-coded tuple here doesn't follow. The parse raises SystemExit, which is caught and returned as (1, \"\"), so `crew ls` silently shows no landed state. A parse error also writes argparse usage to crew ls's stderr, which the old subprocess captured.",
   "fix": "Export a typed read function from review_pr_reads (e.g. read(command, **fields)) and call it directly; stop catching SystemExit.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "task and review packages now import each other with no documented edge", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/review/review_records.py", "line": 11, "evidence": ".agent/tools/TOOLS.md:5", "verified": true,
   "validation": "TOOLS.md gives a dependency order only within each package and says a module never imports back into one that imports it; review_records imports task_progress at load time, and ls_data imports review_pr_reads inside a function",
   "excerpt": "", 
   "comment": "review_records (review) imports task_progress (task) at load time, and ls_data (task) imports review_pr_reads (review) inside a function. TOOLS.md records no cross-package edges. If review_pr_reads' imports ever reach review_records, or task_progress gains a review import, there is a load-time cycle that fails only when crew ls reads a DONE task's PR. The import inside the function body is the usual way to hide such a cycle.",
   "fix": "Add the cross-package edges to the dependency order in TOOLS.md, or move the shared read and metric code into lib.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "record_cost's no-fail guarantee now depends on task_progress's exception set", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/review/review_records.py", "line": 26, "evidence": ".agent/tools/review/review_records.py:26", "verified": true,
   "validation": "has_metric is called outside the try block; only OSError and ValueError are caught around append_metric; task_progress.py is not in the case",
   "excerpt": "",
   "comment": "The docstring says nothing here may fail a review that already persisted. A separate process used to keep every failure away from the review. Can has_metric or append_metric raise anything other than OSError or ValueError (a lock timeout, a custom error)? If so, a review that was already saved exits non-zero.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "has_metric needle dropped the METRIC: prefix", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/review/review_records.py", "line": 26, "evidence": ".agent/tools/review/review_records.py:26", "verified": true,
   "validation": "the old check searched for \"METRIC: review run=<name> \"; the new call passes \"review run=<name> \"",
   "excerpt": "",
   "comment": "Does has_metric add the 'METRIC: ' prefix itself? If it searches for the text anywhere in PROGRESS.md, any note that mentions the run counts as already recorded, and the cost line is never written.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "in-process read may skip post-processing crew-pr-actions.py did", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/ls_data.py", "line": 34, "evidence": ".agent/tools/task/ls_data.py:34", "verified": true,
   "validation": "the new code returns gh's raw stdout from read_argv; crew-pr-actions.py is not in the case",
   "excerpt": "",
   "comment": "Did crew-pr-actions.py reshape gh's output after the call, for example building the JSON object `repo` prints? If so, record_of now parses different JSON, and landed is misread or silently returns None.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "ls_data module docstring still names crew-pr-actions.py", "kind": "documentation", "confidence": 4,
   "file": ".agent/tools/task/ls_data.py", "line": 3, "evidence": ".agent/tools/task/ls_data.py:3", "verified": true,
   "validation": "line 3 reads 'through the read half of `crew-pr-actions.py`'",
   "excerpt": "",
   "comment": "The docstring sends readers to a script that is no longer run; it should name review_pr_reads.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```