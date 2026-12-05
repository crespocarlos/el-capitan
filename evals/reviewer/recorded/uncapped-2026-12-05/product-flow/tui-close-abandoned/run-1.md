Read beyond the package: none. The package holds only `tui/tui_model.py` and `.agent/tools/task/task_status.py`. I could not read `crew-task.py`.

The person affected is the task owner using the TUI dashboard, picking a move from a task row.

**Assessment:** the change does add a close move for the four stale cases the spec names. But the condition that decides who sees the move is written as "anything not DONE" instead of the four named states. As a result, owner-only ABANDONED tasks and tasks with no status are also offered "close as done", and choosing it records them as DONE.

Criteria: 2 satisfied, 0 partially satisfied, 1 contradicted, 0 unverified
- **Satisfied:** the close move is offered for DRAFTING, APPROVED, ON-HOLD, and IMPLEMENTING without a PR (line 21). IMPLEMENTING with a PR is excluded, as intended.
- **Satisfied:** the owner types a short note (`ask="note"`, `default=FORCE_NOTE`).
- **Contradicted:** ABANDONED is meant to stay a side state that only the owner sets, meaning "dropped, never to be finished". The move is offered to ABANDONED rows too.

1. **[blocking] An ABANDONED task is offered "close as done", which rewrites it as DONE** (`tui/tui_model.py:21`). The check `state != "DONE" and not (state == "IMPLEMENTING" and prs)` also lets through `ABANDONED` (listed as `SIDE_STATES` in `task_status.py:11`). It also lets through `""`, which `read_status` returns when a task has no status. Here is what happens: the owner opens a row they abandoned months ago and sees "close as done (mark-done --force)". They accept the default note, and `--force` gets past the CLI gate. The task now reads DONE with the note "closed: stale", so the dashboard reports as finished a task the owner deliberately dropped. The fix is to offer the move only for the states the spec names: `state in ("DRAFTING", "APPROVED", "ON-HOLD") or (state == "IMPLEMENTING" and not prs)`.

2. **[attention] Finishing an IMPLEMENTING task that has no PR now defaults to "closed: stale"** (`tui/tui_model.py:4`). Before this change, that case had its own move, "mark done without a PR", with the default note "none (committed to main)". That move covered real completions, such as work committed straight to main. Now the only option is "close as done", whose default note says the task was stale. An owner who finished the work and presses Enter on the default records it as a stale closure, so the history misreports how the task ended. The fix is either to keep a separate "mark done without a PR" move for IMPLEMENTING with the old default, or to use a neutral default note for IMPLEMENTING.

3. **[nit] The prompt now just says "note", so the owner can't tell where the text goes.** The old prompt said "note recorded as the PR", which explained that the text is stored in the PR field (`--pr-url`). Without that, a note like "superseded by #42" is not obviously going to show up as the task's PR. The cost is a confusing PR field later.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the close move is gated on 'not DONE' rather than the four stale states the spec names, so owner-only ABANDONED (and unset) tasks can be closed as DONE"},
 "findings": [
  {"label": "blocking", "title": "Close as done is offered to ABANDONED (and unset-status) tasks, rewriting them as DONE", "kind": "correctness", "confidence": 4,
   "file": "tui/tui_model.py", "line": 21, "evidence": "tui/tui_model.py:21", "verified": true,
   "validation": "Condition is `state != \"DONE\" and not (state == \"IMPLEMENTING\" and prs)`; task_status.py:11 lists ABANDONED as a legitimate stored side state and read_status returns \"\" for unset status, both pass the condition.",
   "excerpt": "    if state != \"DONE\" and not (state == \"IMPLEMENTING\" and prs):\n        found.append(Move(\"close as done (mark-done --force)\", (\"mark-done\", str(task), \"--force\", \"--pr-url\"),",
   "comment": "The spec limits this move to stale tasks: DRAFTING, APPROVED, ON-HOLD, or IMPLEMENTING without a PR. ABANDONED is a side state only the owner sets, meaning dropped and never to be finished. With this condition, an ABANDONED row (and a row with no status, which read_status returns as \"\") is also offered \"close as done (mark-done --force)\". The owner accepts the default note, `--force` gets past the CLI gate, and the task now reads DONE with \"closed: stale\". The dashboard then reports as finished a task the owner deliberately dropped.",
   "fix": "Offer the move only for the states the spec names: DRAFTING, APPROVED, ON-HOLD, or IMPLEMENTING without a PR.",
   "suggestion": "    if state in (\"DRAFTING\", \"APPROVED\", \"ON-HOLD\") or (state == \"IMPLEMENTING\" and not prs):",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Finishing an IMPLEMENTING task with no PR now defaults to the note 'closed: stale'", "kind": "correctness", "confidence": 3,
   "file": "tui/tui_model.py", "line": 4, "evidence": "tui/tui_model.py:4", "verified": true,
   "validation": "The diff removes the 'mark done without a PR' move and its default 'none (committed to main)'; IMPLEMENTING without a PR now only gets 'close as done' with FORCE_NOTE = 'closed: stale'.",
   "excerpt": "FORCE_NOTE = \"closed: stale\"  # the `--pr-url` note of the close move, `mark-done --force`",
   "comment": "Before this change, an IMPLEMENTING task with no PR, such as work committed straight to main, had a \"mark done without a PR\" move with the default note \"none (committed to main)\". That move is gone. The only option now is \"close as done\" with the default \"closed: stale\". An owner who actually finished the work and accepts the default records it as a stale closure, so the task history misreports how it ended.",
   "fix": "Keep a separate 'mark done without a PR' move for IMPLEMENTING with the old default, or use a neutral default note when state is IMPLEMENTING.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "The prompt 'note' no longer says the text is recorded as the PR", "kind": "other", "confidence": 3,
   "file": "tui/tui_model.py", "line": 23, "evidence": "tui/tui_model.py:23", "verified": true,
   "validation": "ask changed from 'note recorded as the PR' to 'note' while the args still end in '--pr-url'.",
   "excerpt": "", "comment": "The note is still passed as `--pr-url`, but the prompt now just says \"note\". The owner may type something like \"superseded by #42\" without realising it becomes the task's PR field. The cost is a confusing PR value in the task record later.",
   "fix": "Keep the wording 'note recorded as the PR'.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```