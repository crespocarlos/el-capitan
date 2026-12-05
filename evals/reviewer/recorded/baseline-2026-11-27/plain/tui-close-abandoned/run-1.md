I found three defects in `tui/tui_model.py` and one gap I couldn't check. I read the changed file and `.agent/tools/task/task_status.py`. `crew-task.py` is not in the working directory.

1. **`tui/tui_model.py:21`**: the close-as-done move uses a denylist (`state != "DONE"`), but the spec lists exactly which states may get it: DRAFTING, APPROVED, ON-HOLD, and IMPLEMENTING without a PR. The denylist offers it in states it shouldn't:
   - **ABANDONED.** `task_status.py:11` lists it in `SIDE_STATES` as a valid stored value. It's a state only the owner sets, meaning "dropped, never to be finished." Offering "close as done" there lets one click run `mark-done --force` and turn an abandoned task into DONE. That overwrites the owner's decision and records work that was never done as finished.
   - **Unset or unreadable status.** `read_status` returns `""` when the status is unset and `None` when the file can't be read. Both pass `!= "DONE"`, so a task with no usable status also gets a forced "done."
   - **Any other unexpected value**, such as a typo in the spec file.

   The fix is an allowlist: `state in ("DRAFTING", "APPROVED", "ON-HOLD") or (state == "IMPLEMENTING" and not prs)`. The docstring at lines 12–13 ("for any task not DONE") states the same wrong rule and needs the same fix.

2. **`tui/tui_model.py:4`, `:21–23`**: the change removes the old "mark done without a PR" move. That move was for an IMPLEMENTING task whose work was committed straight to main, and its default note was `"none (committed to main)"`. That case now falls under "close as done," which defaults to `"closed: stale"`. A task that was actually finished on main gets recorded as a stale close by default. The `--pr-url` field ends up holding a misleading history, and the dashboard no longer lets you tell "finished without a PR" apart from "closed out as stale."

3. **`tui/tui_model.py:23`**: the prompt changed from `"note recorded as the PR"` to just `"note"`. The text is still passed as `--pr-url` (line 22), so the owner is no longer told that their "short note" goes into the PR URL field.

4. **`tui/tui_model.py:21–22`**: this one is unverified. The new move runs `mark-done` from DRAFTING, APPROVED and ON-HOLD. But the comment at line 5 says each gate has "the one state each moves from; the CLI refuses any other," and `mark-done`'s source state is IMPLEMENTING (line 7). Before this change, `--force` was only ever sent from IMPLEMENTING. If `--force` only skips the PR requirement and not the source-state check, the move will fail from those three states. The note "The CLI still checks every gate" (line 13) suggests it will. It's worth checking `crew-task.py` before merging. If the CLI does refuse, either the CLI needs a real close move or the TUI has to restrict this move to IMPLEMENTING.

The rewritten gate loop at lines 15–18 produces the same moves as before; the only change is that close-as-done now comes after `blocked` in the list.