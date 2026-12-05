Read beyond the package: `.agent/tools/task/task_status.py` (the unchanged file the package names). There are no callers, tests or `crew-task.py` in the case files, so I could not read them.

Approach: redirect — closing a stale task records it as DONE, but the repository already has a state for "dropped, never to be finished", `ABANDONED`, so the close move should set that state rather than fake a completion with `mark-done --force`.

I skipped the prompt-text attacks because the change has no prompt surface.

### [blocking] A stale task that was dropped is recorded as finished
`tui/tui_model.py`, the new `close as done (mark-done --force)` move.
- **Scenario:** the owner closes a DRAFTING task nobody worked on. The spec's `## Status` becomes `DONE`, with `--pr-url` set to `"closed: stale"`.
- **Wrong outcome:** every reader of status, including `read_status`, now counts unbuilt work as delivered. Completion counts and the dashboard's DONE list misreport it.
- **Existing mechanism:** `task_status.py:10-11` already defines the state for this: `# A user-only side state ... SIDE_STATES = ("ABANDONED",)`. The owner is the person picking the move, which matches "only the owner sets".
- **Fix:** offer "abandon" with a note and write `ABANDONED`. Keep `mark-done --force` only for work that was really finished without a PR.

### [blocking] Real completions now get "closed: stale" as their default note
`tui/tui_model.py`, the `FORCE_NOTE` line.
- **Before:** an IMPLEMENTING task with no PR offered "mark done without a PR", with the note defaulting to `"none (committed to main)"`.
- **After:** that move is gone. The only way to finish such a task is "close as done", whose default note is `"closed: stale"`.
- **Scenario:** a task committed straight to main is finished and the owner accepts the default note. Its record now says the task was closed as stale, which is wrong.
- **Fix:** keep the old IMPLEMENTING-without-PR move and its note. Make the stale close a separate move.

### [attention] ABANDONED and unset tasks are offered "close as done" and "blocked"
`tui/tui_model.py`, the line `if state != "DONE" and not (...)`.
- **Scenario:** `state == "ABANDONED"` passes the `!= "DONE"` test. So do `""` (status unset) and the `None` that `read_status` returns when it cannot read the file.
- **Wrong outcome:** an abandoned task can be flipped to DONE with one keypress, which undoes a decision only the owner is meant to make.
- **Fix:** allow-list the states the move is meant for: `("DRAFTING", "APPROVED", "ON-HOLD")`, plus IMPLEMENTING without PRs.

### [needs more info] Does `crew-task.py mark-done --force` accept DRAFTING, APPROVED or ON-HOLD?
The `GATES` comment says each gate has "the one state each moves from; the CLI refuses any other". `mark-done` moves from IMPLEMENTING.
- **Stakes:** if `--force` skips only the PR check and not the state check, the new move fails on three of the four states it is offered for. The owner sees a refusal after typing a note.
- **Blocked read:** `crew-task.py` is not in the package.

### [attention] No test covers the reworked `moves()` matrix
- **Scenario:** a broken version that drops the `prs` exclusion, or offers the close move on DONE or ABANDONED, would go unnoticed.
- **Fix:** add one table test that covers each state, with and without PRs.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "stale tasks are closed by writing DONE with a fake PR note, while the repo already defines ABANDONED as the owner-only 'dropped, never to be finished' state; real no-PR completions also lose their correct note"},
 "findings": [
  {"label": "blocking", "title": "Close move records dropped stale tasks as DONE instead of ABANDONED", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 20, "evidence": ".agent/tools/task/task_status.py:10", "verified": true,
   "validation": "SIDE_STATES = (\"ABANDONED\",) commented as a user-only side state; the new move runs mark-done --force", "excerpt": "# A user-only side state: not a transition, but a value the store legitimately holds.\nSIDE_STATES = (\"ABANDONED\",)",
   "comment": "Owner closes a stale DRAFTING task nobody worked on → its status becomes DONE with --pr-url \"closed: stale\". Every status reader (dashboards, done counts) now reports unbuilt work as delivered. The repo already has ABANDONED for exactly 'dropped, never to be finished', set only by the owner, who is the one using this move.",
   "fix": "Make the stale close an 'abandon' move that writes ABANDONED with the note; keep mark-done --force only for real completions without a PR.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Real IMPLEMENTING-without-PR completions now default to note \"closed: stale\"", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 4, "evidence": "tui/tui_model.py:4", "verified": true,
   "validation": "diff replaces FORCE_NOTE \"none (committed to main)\" with \"closed: stale\" and removes the 'mark done without a PR' move", "excerpt": "FORCE_NOTE = \"closed: stale\"  # the `--pr-url` note of the close move, `mark-done --force`",
   "comment": "An IMPLEMENTING task finished by committing to main can now only be completed via 'close as done'; accepting the default records it as closed stale, so the record says the work was dropped when it was delivered.",
   "fix": "Keep the old 'mark done without a PR' move and its note for IMPLEMENTING; make the stale close separate.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "ABANDONED/unset/unreadable tasks are offered close-as-done and blocked", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 20, "evidence": ".agent/tools/task/task_status.py:21", "verified": true,
   "validation": "read_status returns \"\" or None and ABANDONED is a valid stored value; the guard only excludes DONE", "excerpt": "return match.group(2).strip() if match else \"\"",
   "comment": "A task in ABANDONED (or with status \"\"/None) passes `state != \"DONE\"`, so the row offers 'close as done'; one keypress flips an owner's abandonment to DONE.",
   "fix": "Allow-list the stale states (DRAFTING, APPROVED, ON-HOLD, IMPLEMENTING without PRs) instead of excluding DONE.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does mark-done --force accept DRAFTING/APPROVED/ON-HOLD?", "kind": "correctness", "confidence": 2,
   "file": "tui/tui_model.py", "line": 5, "evidence": "tui/tui_model.py:5", "verified": true,
   "validation": "GATES comment says the CLI refuses any state other than the gate's source (IMPLEMENTING for mark-done); crew-task.py not in package", "excerpt": "# The gates of `crew-task.py` and the one state each moves from; the CLI refuses any other.",
   "comment": "If --force bypasses only the PR requirement and not the source-state check, the new move fails for three of the four states it targets, after the owner has typed a note. Does crew-task.py mark-done --force skip the IMPLEMENTING check?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test pins the reworked moves() state matrix", "kind": "testing", "confidence": 3,
   "file": "tui/tui_model.py", "line": 10, "evidence": "tui/tui_model.py:10", "verified": false,
   "validation": "no test files present in the case directory", "excerpt": "",
   "comment": "An implementation that offered close on DONE/ABANDONED or on IMPLEMENTING with a PR would pass unnoticed; the condition was rewritten into a one-line compound expression that is easy to break.",
   "fix": "Add a table test over each state x prs/no-prs asserting the offered move labels and argv.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```