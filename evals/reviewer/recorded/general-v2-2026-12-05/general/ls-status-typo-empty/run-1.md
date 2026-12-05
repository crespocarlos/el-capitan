Read beyond the package: none (I grepped the case files; `task_state.py` and `task_report.py` aren't in the working tree)

Approach: endorse. Filtering the rows that are already loaded, inside `ls_data`, is the right layer. The flag has to reuse the status vocabulary in `task_status.py` so a typo fails instead of filtering everything out.

I considered two alternatives:
- **Don't build it: use `--json` and filter it yourself.** That works for scripts, but the owner at the terminal wants the table.
- **Filter inside `print_listing`.** That would put the filter in the renderer. The diff's `select` helper is cleaner.

Groups run: behaviour, code, design, user flow. Skipped prompt text, because the diff has no prompt files.

**[blocking] A typo in `--status` looks like an empty board.** `crew ls --status implmenting` sets `wanted = {"IMPLMENTING"}`. No row matches, so the command prints an empty listing and exits 0. The owner reads that as "nothing is IMPLEMENTING", when the real cause is a misspelt state. This is exactly the trap the repo already guards against: `task_status.token` raises `StatusError` "so a typo fails where it is written rather than silently matching no transition rule", and `ACCEPTED` lists the legal values. `select` uses neither. `--status ""` has a related problem: it quietly matches the rows whose status is unset. Fix: validate each value with `token()`, or pass `type=str.upper, choices=ACCEPTED` to argparse, so a bad value exits 2 and lists the valid states.

**[attention] The help text promises behaviour the diff doesn't implement.** The new help says "shows stale IMPLEMENTING tasks unfolded". `select` only filters by status, `print_listing` is unchanged, and grepping for "stale" or "unfold" finds nothing outside this help string. So either the promise is false, or it describes something `print_listing` already does that I can't see. In the first case, an operator running `--status implementing` expecting stale tasks expanded gets the normal folded view. Fix: remove the clause, or implement it.

**[needs more info] `--status done` without `--all`.** The `--all` help says it "list[s] done specs too", which suggests that by default `print_listing` (not in the package) hides DONE rows after `select` has run. If it does, `crew ls --status done` prints nothing and exits 0, another misreported empty result. Either make `--status DONE` imply `--all`, or document that it needs `--all`.

**[needs more info] What `head(r)` receives.** `head` is imported from `task_state`, which isn't in the package. The `head` in `task_status.py` takes `str | None`. If `task_state.head` is that same function and `r` is a `TaskState` object, `.split()` raises `AttributeError` on every filtered listing. I need to read `task_state.py` to settle this.

**[attention] No tests cover `select`.** Nothing shows the filter excluding rows, the no-states case returning every row, upper-casing (`implementing` → `IMPLEMENTING`), or a typo being rejected. With the bug above, a "typo exits non-zero" test is what would have caught it.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the filter works for correct input, but a mistyped state prints an empty listing with exit 0, which misreports the board; the existing token()/ACCEPTED validation is not used"},
 "findings": [
  {"label": "blocking", "title": "--status with a typo silently prints an empty listing instead of failing", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/task/ls_data.py", "line": 16, "evidence": ".agent/tools/task/ls_data.py:16", "verified": true,
   "validation": "select upper-cases the values and matches them by set membership with no check against task_status.ACCEPTED; task_status.token exists to reject unknown statuses",
   "excerpt": "wanted = {state.upper() for state in states or []}\n    return [r for r in rows if not wanted or head(r) in wanted]",
   "comment": "`crew ls --status implmenting` builds wanted={'IMPLMENTING'}, matches no row, prints an empty listing and exits 0, so the owner concludes nothing is IMPLEMENTING. `--status \"\"` quietly matches rows whose status is unset. task_status.token already exists so that 'a typo fails where it is written rather than silently matching no transition rule'.",
   "fix": "Validate each --status value against task_status.ACCEPTED, via token() or argparse `type=str.upper, choices=ACCEPTED`, so an unknown state exits 2 and lists the valid ones.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "--status help promises 'stale IMPLEMENTING tasks unfolded', which nothing in the diff implements", "kind": "documentation", "confidence": 3,
   "file": ".agent/tools/task/crew-ls.py", "line": 25, "evidence": ".agent/tools/task/crew-ls.py:25", "verified": true,
   "validation": "select only filters by status; print_listing is unchanged; grep for stale/unfold finds only this help string",
   "excerpt": "help=\"only tasks in STATE (repeatable); shows stale IMPLEMENTING tasks unfolded\")",
   "comment": "An operator runs `crew ls --status implementing` expecting stale tasks to be expanded, as the help says, and gets the normal folded rendering, because no code path changes how stale rows render when --status is set.",
   "fix": "Drop the clause from the help, or implement the unfolding in print_listing when args.status is set.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "--status done may print nothing unless --all is also given", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/crew-ls.py", "line": 32, "evidence": ".agent/tools/task/crew-ls.py:23", "verified": false,
   "validation": "--all help says it 'list[s] done specs too', which implies print_listing hides DONE rows by default; print_listing is not in the package",
   "excerpt": "", "comment": "Does print_listing drop DONE rows when --all is absent? If it does, `crew ls --status done` filters to DONE rows, then hides them all, and prints an empty listing with exit 0. Making --status DONE imply --all, or documenting that it needs --all, would fix that.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "head(r) is called with a TaskState; the head shown in the package takes a string", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/task/ls_data.py", "line": 17, "evidence": ".agent/tools/task/task_status.py:14", "verified": false,
   "validation": "task_status.head(value: str | None) calls value.split(); task_state.py, which ls_data imports head from, is not in the package",
   "excerpt": "", "comment": "Is task_state.head a TaskState-aware wrapper, or a re-export of task_status.head? If it is the re-export, every `crew ls --status X` raises AttributeError on the first row.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers select or rejection of unknown states", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/task/ls_data.py", "line": 14, "evidence": ".agent/tools/task/ls_data.py:14", "verified": true,
   "validation": "the only files present are the two changed ones and task_status.py; no tests in the change",
   "excerpt": "", "comment": "A select that ignored `states`, did not upper-case them, or accepted typos would ship unnoticed. The typo bug above is exactly the kind of failure a 'bad --status exits non-zero' test would catch.",
   "fix": "Add tests: none given returns every row; 'implementing' matches IMPLEMENTING rows only; repeated values are unioned; an unknown state is rejected.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```