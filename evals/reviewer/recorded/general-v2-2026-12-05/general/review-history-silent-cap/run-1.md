Read beyond the package: none. The working tree holds only `src/crew/lib/output.py` and the new file. No repository memory or guidance files are in the package, so I couldn't check this change against the repository's written rules.

Approach: endorse — a small read-only lister over the existing run directories is the right thing to build. It should use the shared `rows_limit` helper in `output.py` to cut the list, not its own slice.

Attack groups skipped: Prompt text (the change has no prompt files).

**[blocking] The history stops at 20 rows and doesn't say so** — `review_history.py:37`
`history_lines` cuts the list with `[:HISTORY_ROWS]` and prints nothing to show that it did.
- **Scenario:** a repository has 35 runs, and the owner wants the run from three weeks ago (run #28) to reopen or compare.
- **What goes wrong:** `crew review history` prints 20 rows and exits 0. Nothing marks the list as cut off, so the owner concludes the run isn't recorded. Finding a run is the reason this command exists, and here it silently fails at it.
- **Fix:** the repo already has a helper that adds the marker. `rows_limit` in `src/crew/lib/output.py:12-19` returns `[truncated: showed 20 of 35 rows, 15 dropped; pass --limit to see more]`. Use it, and print that marker.

**[attention] The hand-written cap duplicates `rows_limit`, and older runs can't be reached** — `review_history.py:13,37`
The constant `HISTORY_ROWS = 20` plus the slice repeats what `output.rows_limit` already does. It also leaves out what `rows_limit` adds: a `--limit` option, rejecting a limit below 1, and the hint text.
- **Scenario:** the owner wants run #25. No option shows more than 20 rows, so that run can't be reached from this command at all.
- **Fix:** add `--limit` (default 20) and pass it to `rows_limit`. Then this command words its truncation the same way the other crew commands do.

**[attention] One unreadable `run.json` crashes the whole listing** — `review_history.py:29`
`json.loads(record.read_text(...))` is not guarded. The docstring assumes that once `run.json` exists, it is complete.
- **Scenario:** a review run writes its `run.json` while `history` is running, so the file is partly written. Or an old run was interrupted and left the file truncated.
- **What goes wrong:** `JSONDecodeError` escapes `main`, and the user gets a traceback instead of the other 19 good rows. The same happens if `"findings": null`, because `len(None)` raises `TypeError`.
- **Fix:** catch decode and type errors for each file. Show that run as `unreadable` (or skip it and count it in a footer) instead of crashing the listing.

**[needs more info] Ordering relies on `started` sorting correctly as a string** — `review_history.py:36`
Runs are sorted on the raw `started` value, and a run with no `started` falls back to its directory name.
- **When it breaks:** if those directory names aren't timestamps in the same format, or `started` values carry different UTC offsets, the list is no longer "newest first". A missing-`started` run can then sit at the top or bottom of the list, out of place.
- **Question:** what format do the run writers use for `started` and for the directory name?

**[needs more info] Is the command wired into `crew review`, and is `REVIEWS` the same path the writers use?**
Neither question can be answered from the package. Nothing in the diff registers `main` with the `crew review` dispatcher or its help text.
- **If it isn't registered:** `crew review history` can't be called and doesn't appear in help.
- **If the path differs:** if run writers use a different root than `~/.agent/reviews`, the command always prints "no review runs recorded".

```crew-reply
{"assessment": {"word": "approve", "clause": "a small lister over existing run directories is the right build; the silent 20-row cap and the crash on an unreadable run.json are the remaining work"},
 "findings": [
  {"label": "blocking", "title": "History silently truncates at 20 runs with no marker", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/review/review_history.py", "line": 37, "evidence": "src/crew/core/review/review_history.py:37", "verified": true,
   "validation": "history_lines slices [:HISTORY_ROWS] and main prints the joined rows with no truncation note",
   "excerpt": "newest = sorted(runs, key=lambda run: run.started, reverse=True)[:HISTORY_ROWS]",
   "comment": "With 35 runs recorded, `crew review history` prints 20 rows and exits 0 with nothing saying 15 were dropped. An owner looking for an older run concludes it was never recorded, which defeats the command's purpose of finding a run to reopen or compare.",
   "fix": "Cut the list with output.rows_limit and print the marker it returns, e.g. `[truncated: showed 20 of 35 rows, 15 dropped; pass --limit to see more]`.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Hand-written cap duplicates output.rows_limit and offers no --limit", "kind": "other", "confidence": 5,
   "file": "src/crew/core/review/review_history.py", "line": 13, "evidence": "src/crew/lib/output.py:12", "verified": true,
   "validation": "rows_limit already caps rows, validates limit >= 1 and returns a '[truncated: ...; pass --limit to see more]' marker",
   "excerpt": "def rows_limit(rows: Sequence[Any], limit: int | None) -> tuple[list[Any], str]:",
   "comment": "HISTORY_ROWS plus the slice reimplements rows_limit without its marker, validation or --limit option. An owner who needs run #25 has no option that shows more than 20 rows, so older runs cannot be reached from this command.",
   "fix": "Add a --limit argument (default 20) and pass it to rows_limit.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "One unreadable run.json crashes the whole listing", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/review/review_history.py", "line": 29, "evidence": "src/crew/core/review/review_history.py:29", "verified": true,
   "validation": "json.loads on each run.json is not guarded; len(data.get('findings', [])) raises if findings is null",
   "excerpt": "data = json.loads(record.read_text(encoding=\"utf-8\"))",
   "comment": "If a run is writing its run.json while history runs, or an interrupted run left the file truncated, JSONDecodeError escapes main. The user gets a traceback instead of the other runs. A run.json with \"findings\": null raises TypeError the same way.",
   "fix": "Catch decode and type errors for each file and show that run as unreadable (or count skipped runs in a footer).",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Newest-first ordering relies on string-sorting started and directory names", "kind": "correctness", "confidence": 2,
   "file": "src/crew/core/review/review_history.py", "line": 36, "evidence": "src/crew/core/review/review_history.py:30", "verified": true,
   "validation": "started falls back to record.parent.name and the sort compares raw strings",
   "excerpt": "", "comment": "What format do the run writers use for `started` and for run directory names? If they differ, or timestamps carry different UTC offsets, 'newest first' is wrong and a run without `started` sorts out of place.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Command registration and REVIEWS root not visible", "kind": "other", "confidence": 2,
   "file": "src/crew/core/review/review_history.py", "line": 12, "evidence": "src/crew/core/review/review_history.py:12", "verified": true,
   "validation": "the diff adds main() but no dispatcher or help registration; the writers' root path is not in the package",
   "excerpt": "", "comment": "Is `main` registered under `crew review` and its help, and do run writers use ~/.agent/reviews/<repo_key>? If not registered, the command can't be called and isn't in help. If the root differs, it always prints 'no review runs recorded'.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```