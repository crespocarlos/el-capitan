Read beyond the package: `tui/tui_model.py`, plus a file listing (`crew-task.py` is not in the case files)

Approach: redirect — closing a stale DRAFTING, APPROVED or ON-HOLD task means "dropped, never finished", which is what ABANDONED means; recording it as DONE misstates what happened, so the move should set ABANDONED, and a separate move should handle IMPLEMENTING work committed straight to main.

## Review

**[blocking] Stale tasks are recorded as DONE when the matching state is ABANDONED** (`tui/tui_model.py:21-23`)
`task_status.py:10-11` defines ABANDONED as "A user-only side state", and the task says it means "dropped, never to be finished". This change runs `mark-done --force` instead. Scenario: the owner closes a DRAFTING spec nobody will build. Its status becomes DONE with the `--pr-url` note "closed: stale". Every reader of `## Status` (counts, dashboards, hooks) then reports it as delivered work. The owner is the person picking this move, so ABANDONED is open to them. The close move should write ABANDONED. DONE should stay limited to finished work.

**[blocking] The new default note mislabels work that was really finished on main** (`tui/tui_model.py:4`, `:21-23`)
The old move for IMPLEMENTING without a PR was "mark done without a PR", with the default "none (committed to main)". This change removes that move. The only route left for such a task is "close as done" with the default "closed: stale". Scenario: a task was implemented and committed directly to main. The owner accepts the default. The record now says the work went stale, which is wrong. That real completion case has lost its own move and its correct note.

**[blocking] ABANDONED tasks are offered "close as done"** (`tui/tui_model.py:21`)
The guard `state != "DONE"` does not exclude the side state. Scenario: the row's state is ABANDONED. `moves` offers "close as done", and choosing it turns a dropped task into DONE. Before this change, an ABANDONED row got only `blocked`. The guard should list the states the move is for: `state in ("DRAFTING", "APPROVED", "ON-HOLD") or (state == "IMPLEMENTING" and not prs)`. That also matches the task's list. The current guard also accepts `""` (status unset) and any unknown value.

**[needs more info] Will `crew-task.py` accept `mark-done --force` from DRAFTING, APPROVED or ON-HOLD?** (`tui/tui_model.py:5`)
The comment at line 5 says each gate has "the one state each moves from; the CLI refuses any other", and `mark-done` moves from IMPLEMENTING. Before this change, `--force` was only offered from IMPLEMENTING. If `--force` skips only the PR check and not the state check, the CLI refuses the new move from three of the four states it is offered in. The owner then gets an error for a move the dashboard offered. I could not check this because `crew-task.py` is not in the package.

**[attention] No test covers the new move list** (`tui/tui_model.py:10`)
The diff adds no test of `moves`. A test would have caught two problems above: ABANDONED gets the close move, and IMPLEMENTING without a PR loses its old move. Add a table test with one row per state (each of `STATES` and `SIDE_STATES`, plus `""`), each with and without PRs.

Skipped: the prompt-text attack group, because the diff has no prompt files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "closing a stale, never-finished task as DONE contradicts the existing ABANDONED side state that means exactly that, and the change also drops the committed-to-main completion path"},
 "findings": [
  {"label": "blocking", "title": "Stale tasks are recorded as DONE when the matching state is ABANDONED", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 21, "evidence": ".agent/tools/task/task_status.py:10", "verified": true,
   "validation": "task_status.py defines ABANDONED as a user-only side state; the new move runs mark-done --force instead",
   "excerpt": "# A user-only side state: not a transition, but a value the store legitimately holds.\nSIDE_STATES = (\"ABANDONED\",)",
   "comment": "The owner closes a DRAFTING spec nobody will build. Its status becomes DONE with the --pr-url note \"closed: stale\". Every reader of ## Status (counts, dashboards, hooks) then reports dropped work as delivered. ABANDONED already means \"dropped, never to be finished\", and the owner is the person picking this move.",
   "fix": "Make the close move set ABANDONED and keep DONE for finished work.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "The new default note mislabels work that was really finished on main", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 4, "evidence": "tui/tui_model.py:4", "verified": true,
   "validation": "FORCE_NOTE changed from \"none (committed to main)\" to \"closed: stale\", and the \"mark done without a PR\" move was removed",
   "excerpt": "FORCE_NOTE = \"closed: stale\"  # the `--pr-url` note of the close move, `mark-done --force`",
   "comment": "An IMPLEMENTING task was finished by committing directly to main, so it has no PR. The only move left for it is \"close as done\" with the default \"closed: stale\". Accepting the default records finished work as stale.",
   "fix": "Keep a separate \"mark done without a PR\" move with the committed-to-main note for IMPLEMENTING, apart from the stale-close move.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "ABANDONED tasks are offered \"close as done\"", "kind": "correctness", "confidence": 5,
   "file": "tui/tui_model.py", "line": 21, "evidence": "tui/tui_model.py:21", "verified": true,
   "validation": "The guard is only state != \"DONE\" plus the IMPLEMENTING-with-PR exclusion",
   "excerpt": "if state != \"DONE\" and not (state == \"IMPLEMENTING\" and prs):",
   "comment": "The row's state is ABANDONED. moves() offers \"close as done\", and choosing it turns a dropped task into DONE. The guard also accepts \"\" (status unset) and any unknown value, although the task lists only DRAFTING, APPROVED, ON-HOLD, and IMPLEMENTING without a PR.",
   "fix": "Guard with state in (\"DRAFTING\", \"APPROVED\", \"ON-HOLD\") or (state == \"IMPLEMENTING\" and not prs).", "suggestion": "    if state in (\"DRAFTING\", \"APPROVED\", \"ON-HOLD\") or (state == \"IMPLEMENTING\" and not prs):", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Will crew-task.py accept mark-done --force from DRAFTING, APPROVED or ON-HOLD?", "kind": "correctness", "confidence": 2,
   "file": "tui/tui_model.py", "line": 5, "evidence": "tui/tui_model.py:5", "verified": true,
   "validation": "The comment says the CLI refuses any source state but the gate's own, and mark-done's is IMPLEMENTING. crew-task.py is not in the package.",
   "excerpt": "# The gates of `crew-task.py` and the one state each moves from; the CLI refuses any other.",
   "comment": "Does --force on mark-done skip the source-state check, or only the PR check? If only the PR check, the CLI refuses the new move from three of the four states it is offered in, and the owner gets an error for a move the dashboard offered.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers the new move list", "kind": "testing", "confidence": 3,
   "file": "tui/tui_model.py", "line": 10, "evidence": "tui/tui_model.py:10", "verified": true,
   "validation": "The diff changes moves() and adds no test",
   "excerpt": "def moves(state: str, task: Path, prs: list[str]) -> list[Move]:",
   "comment": "Two defects above go uncaught without a test: an ABANDONED row is offered close-as-done, and IMPLEMENTING without a PR loses its committed-to-main move. A table test over every state, with and without PRs, would show both.",
   "fix": "Add a table test of moves() for each of STATES, SIDE_STATES and \"\", each with and without prs.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```