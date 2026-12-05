Read beyond the package: `.agent/tools/task/task_status.py` (the diff doesn't change it). `task_state.py` and `task_report.py` aren't in the package, so I couldn't read them.

**Who uses this:** the owner at a terminal running `crew ls --status implementing`. Scripts or agents reading `crew ls --json` may also use the flag.

Assessment: the flag lets the owner filter to one or more states. But if they type the state wrong, they get an empty listing and exit 0, which looks the same as "no tasks in that state". That breaks the main use case: the owner can't trust that an empty result means nothing is IMPLEMENTING.

Criteria: 1 satisfied, 1 partially satisfied, 0 contradicted, 1 unverified
- Repeatable `--status STATE` filtering the listing: **satisfied** (`action="append"`, and `select` keeps rows whose state is in the set).
- `--status implementing` shows every IMPLEMENTING task: **partially satisfied.** It works when the state is spelled right, but a misspelling silently matches nothing (finding 1).
- The help promises "shows stale IMPLEMENTING tasks unfolded": **unverified.** Neither `select` nor this diff does any unfolding, and `print_listing` isn't in the package (finding 3).

1. **[blocking] A misspelled state returns an empty listing with exit 0.** `select` upper-cases whatever the owner types and compares it with the task states. It never checks the value against `ACCEPTED`. So `crew ls --status implementng` (or `--status in-progress`, or `--status hold` instead of `on-hold`) prints an empty table and exits 0. The owner concludes nothing is in flight. An agent reading `--json` gets `[]` and reaches the same wrong answer. The repository already has the check for this: `task_status.token()` raises `StatusError` with the list of valid states, and its docstring says a typo should fail "where it is written rather than silently matching no transition rule". Fix: validate each `--status` value in argparse with `type=` and `token`, or with case-insensitive `choices=ACCEPTED`. A typo then exits 2 and prints the valid states.

2. **[needs more info] `--status done` without `--all`.** `--all` "adds done specs", but this diff doesn't show whether `print_listing` drops DONE rows before or after `select` runs. If it drops them, `crew ls --status done` prints nothing unless `--all` is also given, which is the same empty-looking result as finding 1. Does `--status DONE` (and `ABANDONED`) imply `--all`? If not, the help should say that `--all` is required.

3. **[nit] The help text promises behaviour the diff doesn't implement.** It says "shows stale IMPLEMENTING tasks unfolded", but nothing in `select` or `main` changes how rows are folded. If `print_listing` doesn't already do this when `args.status` is set, the help misleads the owner looking for stale tasks. Either drop the clause or point to where it happens.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the filter works for correctly spelled states, but a typo yields an empty listing with exit 0, indistinguishable from 'no tasks in that state', which defeats the 'see every IMPLEMENTING task' purpose while token() already exists to reject it"},
 "findings": [
  {"label": "blocking", "title": "A misspelled --status value silently lists nothing and exits 0", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/task/ls_data.py", "line": 16, "evidence": ".agent/tools/task/ls_data.py:16", "verified": true,
   "validation": "select upper-cases the given states and filters with membership only; no check against ACCEPTED. task_status.token() raises StatusError for unknown values and is not used.",
   "excerpt": "wanted = {state.upper() for state in states or []}\nreturn [r for r in rows if not wanted or head(r) in wanted]",
   "comment": "`crew ls --status implementng` (or `--status hold` instead of `on-hold`) matches no row, so the owner gets an empty table and exit 0, and an agent reading `--json` gets `[]`. Both look exactly like 'no task is IMPLEMENTING', so the owner draws the wrong conclusion about what is in flight. task_status.token() already exists so that a typo fails where it is written.",
   "fix": "Validate each --status value at parse time, e.g. `type=` wrapping task_status.token (raise argparse.ArgumentTypeError on StatusError), or case-insensitive choices from ACCEPTED, so a typo exits 2 and lists the valid states.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does --status DONE work without --all?", "kind": "other", "confidence": 2,
   "file": ".agent/tools/task/crew-ls.py", "line": 32, "evidence": ".agent/tools/task/crew-ls.py:23", "verified": false,
   "validation": "--all 'list done specs too'; print_listing (task_report.py) is not in the package, so whether it drops DONE rows after select is unknown.",
   "excerpt": "", "comment": "If print_listing still hides done specs unless --all is given, `crew ls --status done` prints an empty listing that looks like 'nothing is done'. Does --status DONE/ABANDONED imply --all, and if not, should the help say so?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Help promises 'stale IMPLEMENTING tasks unfolded' that this diff does not implement", "kind": "documentation", "confidence": 2,
   "file": ".agent/tools/task/crew-ls.py", "line": 25, "evidence": ".agent/tools/task/crew-ls.py:25", "verified": true,
   "validation": "select only filters; main passes the filtered rows to print_listing unchanged; no unfolding logic in the diff.",
   "excerpt": "help=\"only tasks in STATE (repeatable); shows stale IMPLEMENTING tasks unfolded\")",
   "comment": "Cost: if print_listing does not already unfold stale IMPLEMENTING rows when --status is set, an owner who trusts the help may miss stale tasks that stay folded. Either drop the clause or confirm where it happens.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```