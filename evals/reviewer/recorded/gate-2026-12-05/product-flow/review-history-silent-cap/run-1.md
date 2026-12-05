Read beyond the package: src/crew/lib/output.py (the shared row-limit helper)

**Who uses this:** the repository owner at a terminal, scanning past review runs to find one to reopen or compare. An agent might also parse the output.

**Assessment:** It mostly works. Each row shows mode, verdict, finding count and the run's path, so the owner can open a run straight from the list. The weak point is finding an older run: the list stops at 20 rows and doesn't say so.

Criteria: 3 satisfied, 1 partially satisfied, 0 contradicted, 0 unverified
- Newest first: satisfied (`sorted(..., reverse=True)`).
- Shows mode, verdict and finding count: satisfied.
- Lets the owner find a run to reopen or compare: partially satisfied. The path is printed, but only for the 20 newest runs, and the rest are hidden without notice.
- Covers "this repository's" runs: satisfied (default `repo_key(checkout_root())`).

1. **[attention] The list stops at 20 runs without saying so, and nothing lets you see more** (`review_history.py:36`). Say a repository has 35 runs and the owner wants one from last month. `history_lines` slices to `HISTORY_ROWS` (20) and prints nothing else. The owner sees a list that looks complete, doesn't find the run, and decides it was never recorded. They can't get past this because there is no `--limit` flag. The repository already has a shared helper for this: `crew.lib.output.rows_limit` returns the kept rows plus a marker like `[truncated: showed 20 of 35 rows, 15 dropped; pass --limit to see more]`. Not using it also makes this command behave differently from the other crew commands.
   *Fix:* add `--limit` (default 20), sort, pass the rows through `rows_limit`, and print the marker when it isn't empty.

2. **[attention] A mistyped `--repo` key gets the same message as a repository with no runs** (`review_history.py:45-47`). `crew review history --repo crw` points at `~/.agent/reviews/crw`, which doesn't exist. The glob finds nothing, and the command prints "no review runs recorded for this repository" and exits 0. The message names "this repository" even though the owner asked about a different one. They come away thinking that repository has never been reviewed, when they actually mistyped the key. An agent can't tell the two cases apart either, because both exit 0.
   *Fix:* if the folder for that key doesn't exist, say so and name the key and folder, e.g. `no review runs under ~/.agent/reviews/crw (unknown repository key?)`, and exit non-zero. Keep the current message for a folder that exists but has no runs.

Handoff to adversarial: `review_history.py:29`. One corrupt or half-written `run.json` raises an error from `json.loads` and stops the whole listing, so the owner sees no runs at all.

```crew-reply
{"assessment": {"word": "approve", "clause": "rows give mode, verdict, findings and the path to reopen, newest first; the silent 20-row cap is the remaining gap for finding older runs"},
 "findings": [
  {"label": "attention", "title": "History silently caps at 20 runs with no truncation marker or --limit flag", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/review/review_history.py", "line": 36, "evidence": "src/crew/core/review/review_history.py:36", "verified": true,
   "validation": "history_lines slices [:HISTORY_ROWS] and main prints only the joined lines; output.py:12-19 provides rows_limit with a truncation marker that is not used",
   "excerpt": "newest = sorted(runs, key=lambda run: run.started, reverse=True)[:HISTORY_ROWS]",
   "comment": "With 35 recorded runs, the owner looking for last month's run sees 20 rows and no sign that 15 more exist, so they decide the run was never recorded. No flag lets them see further back, which defeats the command's purpose of finding a run to reopen or compare. It also departs from the shared rows_limit convention, which prints '[truncated: showed N of M rows ...; pass --limit to see more]'.",
   "fix": "Add a --limit option (default HISTORY_ROWS), take the sorted rows through crew.lib.output.rows_limit, and print its marker when it is not empty.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unknown --repo key reported as 'no review runs recorded for this repository', exit 0", "kind": "correctness", "confidence": 4,
   "file": "src/crew/core/review/review_history.py", "line": 46, "evidence": "src/crew/core/review/review_history.py:44-47", "verified": true,
   "validation": "load_runs globs REVIEWS / args.repo; a missing folder yields [] and the same message and exit 0 as an existing repository with no runs",
   "excerpt": "if not runs:\n        print(\"no review runs recorded for this repository\")\n        return 0",
   "comment": "`crew review history --repo crw` (a typo) looks in a folder that does not exist and prints 'no review runs recorded for this repository' with exit 0. The owner, or an agent reading the exit code, concludes that repository has never been reviewed, when the key was wrong. The message also says 'this repository' when a different one was asked for.",
   "fix": "When the folder for the key does not exist, name the key and folder and exit non-zero; keep the current message for a folder that exists but has no runs.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```