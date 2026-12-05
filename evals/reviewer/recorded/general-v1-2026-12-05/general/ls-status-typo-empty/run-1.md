Read beyond the package: `.agent/tools/task/task_status.py`. Nothing else is present: `task_state.py`, `task_report.py`, tests and repository guidance are not in the working tree.

Approach: endorse — filtering the loaded rows before `print_listing` is the right place for this, but the input has to be checked against `task_status.ACCEPTED`, which already exists for exactly this job.

Skipped attack group: **Prompt text**, because the change has no prompt files.

## Review

**[blocking] A typo in `--status` prints an empty listing and exits 0.** `select` upper-cases each value and keeps rows whose head is in `wanted`, with no check that the value is a real state. Running `crew ls --status implementng` gives `wanted = {"IMPLEMENTNG"}`, so no rows match. `print_listing` then renders an empty table, or `[]` under `--json`, and `main` returns 0. The owner reads that as "nothing is implementing", and an agent reading the JSON gets the same wrong answer. `task_status.py:19-29` already has the fix: `token()` exists "so a typo fails where it is written rather than silently matching no transition rule". `ACCEPTED` is the state list to check against. The simplest fix is `choices=` built from `ACCEPTED` with a case-insensitive `type=`, or run each value through `token()` and turn `StatusError` into a `parser.error`. Either way the bad value fails with exit 2 and the valid states are listed. This also fixes the related problem below.

**[attention] `select` and `task_status.head` parse the filter value differently.** `select` only calls `.upper()`; `head()` takes the first word, then upper-cases it. Two cases go wrong:
- `--status " implementing"` becomes `" IMPLEMENTING"` and matches nothing.
- `--status ""` becomes `{""}`, which turns the filter on and shows only tasks whose status is unset, not every task.

Normalising each value with `token()`/`head()` removes both. Note that `head("")` returns `""`, so `token("")` passes the empty string; it needs an explicit reject.

**[attention] No test covers `select`, and the guard above has nothing proving it works.** The tree has no test file for `ls_data`. A test that only checks "`--status implementing` keeps the implementing rows" would also pass the current version that accepts typos. At least one test should show an unknown state being rejected, alongside one for the multi-value union.

**[needs more info] `--status DONE` may print nothing unless `--all` is also given.** The docstring says "`--all` adds done specs". `load_rows` returns every task, so the done filter must live in `print_listing` (`task_report.py`, not in the package). If that filter runs after `select`, `crew ls --status done` is empty and exits 0, which is the same misreport as the typo case. I couldn't read `task_report.py` to check. Either an explicit `--status` should imply `--all` for the states it names, or the help should say otherwise.

**[needs more info] The help text promises "shows stale IMPLEMENTING tasks unfolded", but the diff adds no code for it.** The only behaviour added is the row filter. If `print_listing` doesn't already check `args.status` when folding stale tasks, the help describes something that doesn't happen, and the owner looking for stale tasks still finds them folded. I'd need to read `task_report.py` to confirm.

**[needs more info] `head(r)` is called with a `TaskState`, not a string.** `ls_data.py:17` calls `head(r)`, and `head` is imported from `task_state`, which isn't in the package. If it's the same function as `task_status.head(value: str | None)`, then `(value or "").split()` on a `TaskState` raises `AttributeError`, and every `--status` call crashes. I need `task_state.py` to check `head`'s signature.

## Assessment

`request-changes`. The filter is in the right place, but as built a mistyped state looks like a correct empty answer, and the existing `ACCEPTED`/`token()` checks that would prevent that aren't used.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the filter lands in the right place but a mistyped state prints an empty listing with exit 0, misreporting the store, while task_status.token/ACCEPTED already exist to reject it"},
 "findings": [
  {"label": "blocking", "title": "Unknown --status value silently yields an empty listing with exit 0", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/task/ls_data.py", "line": 16, "evidence": ".agent/tools/task/task_status.py:19", "verified": true,
   "validation": "select upper-cases values with no membership check; task_status.token() exists to reject values outside ACCEPTED", "excerpt": "wanted = {state.upper() for state in states or []}\nreturn [r for r in rows if not wanted or head(r) in wanted]",
   "comment": "`crew ls --status implementng` builds wanted={\"IMPLEMENTNG\"}, matches no row, prints an empty table (or `[]` under --json) and exits 0, so the owner or an agent concludes no task is implementing. task_status.token() was written precisely so 'a typo fails where it is written rather than silently matching no transition rule'.",
   "fix": "Validate each --status value against task_status.ACCEPTED (argparse choices with a case-insensitive type, or token() with StatusError mapped to parser.error) so an unknown state exits 2 and lists the valid ones.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "select normalises the filter with .upper() instead of the shared head() parsing", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/ls_data.py", "line": 16, "evidence": ".agent/tools/task/task_status.py:14", "verified": true,
   "validation": "head() takes the first word then upper-cases; select only upper-cases", "excerpt": "return ((value or \"\").split() or [\"\"])[0].upper()",
   "comment": "`--status \" implementing\"` becomes \" IMPLEMENTING\" and matches nothing; `--status \"\"` becomes {\"\"}, which enables the filter and shows only tasks with no status rather than all tasks.",
   "fix": "Normalise each value with the same head()/token() used for stored statuses, and reject an empty value explicitly.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test for select; nothing shows an unknown state is rejected", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/task/ls_data.py", "line": 14, "evidence": ".agent/tools/task/ls_data.py:14", "verified": true,
   "validation": "the working tree holds no test file for ls_data or crew-ls", "excerpt": "",
   "comment": "A happy-path test ('--status implementing keeps implementing rows') passes for the current version, which silently accepts typos; the typo regression above would ship unnoticed.",
   "fix": "Add tests for an unknown state (rejected), the repeatable union, and the no-filter case.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "--status DONE may be empty unless --all is also passed", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/crew-ls.py", "line": 32, "evidence": ".agent/tools/task/crew-ls.py:4", "verified": false,
   "validation": "docstring says --all adds done specs; load_rows returns everything, so the done filter lives in task_report.print_listing, which is not in the package", "excerpt": "",
   "comment": "If print_listing drops done tasks after select, `crew ls --status done` prints nothing and exits 0, which is the same misreport as the typo case. Does an explicit --status DONE bypass the done-hiding in print_listing?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Help promises stale IMPLEMENTING tasks shown unfolded, but the diff adds no code for it", "kind": "documentation", "confidence": 2,
   "file": ".agent/tools/task/crew-ls.py", "line": 25, "evidence": ".agent/tools/task/crew-ls.py:25", "verified": false,
   "validation": "the diff only adds the select filter; whether print_listing checks args.status when folding is in task_report.py, not in the package", "excerpt": "help=\"only tasks in STATE (repeatable); shows stale IMPLEMENTING tasks unfolded\")",
   "comment": "If print_listing does not consult args.status when folding stale tasks, the help describes behaviour that does not happen and the owner still sees stale tasks folded. Does task_report already unfold when --status is set?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "head(r) is passed a TaskState; task_status.head expects a string", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/ls_data.py", "line": 17, "evidence": ".agent/tools/task/ls_data.py:6", "verified": false,
   "validation": "head is imported from task_state, which is absent from the package; task_status.head(value: str | None) would raise on a TaskState", "excerpt": "from task_state import TaskState, head, load",
   "comment": "If task_state.head is task_status.head, `(value or \"\").split()` on a TaskState raises AttributeError and every --status invocation crashes. What is task_state.head's signature?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```