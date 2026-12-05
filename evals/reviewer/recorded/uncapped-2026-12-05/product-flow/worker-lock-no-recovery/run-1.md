Read beyond the package: `.agent/tools/task/task_lock.py`

**Who uses this:** the agent working in the user's main checkout, which runs the denied `git` command and gets this hook's message, and the user who reads what that agent reports. The user's own terminal is not hooked.

**Assessment:** while a builder is alive, the hook does what the spec asks. It does not handle the common failure: a builder that crashes, is cancelled, or whose session is killed never reaches its last step, so the lock stays behind. The deny message then tells the person to wait for a builder that no longer exists, and nothing in it shows how to get out.

Criteria: 3 satisfied, 0 partially satisfied, 0 contradicted, 2 unverified
- The hook denies `checkout`, `switch`, `restore` and `reset --hard` when a lock exists: **satisfied** (lines 18–22, 43–45).
- Only a lock under 6 hours old denies: **satisfied** (`STALE_SECONDS=21600`, which matches `task_lock.py:17`).
- The builder is exempt: **satisfied** (lines 39–42).
- The orchestrator writes the lock at dispatch: **unverified**. `task_lock.py` is an excerpt, and the write path is not in the package.
- The builder removes the lock as its last step: **unverified**. `remove_lock` exists, but no caller is in the package.

1. **[blocking]** If a builder dies before removing its lock, the user's main checkout is stuck for up to 6 hours, and the deny message gives no way out.
   - **Scenario:** a builder dispatched into the main checkout crashes, or the user cancels it. `.crew-worker.lock` stays with a recent `started=`. The user asks their agent to `git switch main`. The hook denies it with "The builder for task T holds /repo. … wait for it, or run git -C against another tree."
   - **Why it is a dead end:**
     - There is nothing to wait for, because the builder is gone.
     - "Another tree" does not help, because this tree is the one the user needs.
     - The lock file is hidden through `.git/info/exclude` (`task_lock.py:7`), so `git status` never shows it.
     - The message does not name the file or the documented `crew-progress.py lock remove <tree>` command.
   - **Result:** the agent either keeps retrying or reports to the user that it is blocked, with no way to clear the lock.

2. **[attention]** The deny message does not show how old the lock is, so nobody can tell a live builder from a dead one.
   - The hook reads `started` (line 37) but leaves it out of the message.
   - Whether a lock is 2 minutes old or 5 hours 50 minutes old, the message says the same "wait for it". The agent and the user cannot tell whether waiting will ever work.
   - **Fix:** include the start time, or the elapsed time, and when the lock expires (`started + 6h`). Pair this with the recovery step from finding 1.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard protects a live builder, but a builder that crashes or is cancelled leaves an excluded, invisible lock that blocks branch changes in the user's main checkout for up to 6 hours, and the deny message says to wait and gives no recovery step"},
 "findings": [
  {"label": "blocking", "title": "Orphaned lock from a dead builder traps the main checkout with no recovery path in the deny message", "kind": "other", "confidence": 4,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 44, "evidence": ".claude/hooks/guard/worker-tree.sh:44", "verified": true,
   "validation": "The deny text only says to wait or use another tree. task_lock.py:7 says the lock is excluded via .git/info/exclude, and task_lock.py:10 documents `crew-progress.py lock remove <tree>`, which the message never mentions.",
   "excerpt": "if [ $(( $(date +%s) - started )) -lt \"$STALE_SECONDS\" ]; then\n  hook_deny \"The builder for task ${task:-unknown} holds $root. Do not change its branch or files from outside; wait for it, or run git -C against another tree.\"\nfi",
   "comment": "A builder dispatched into the user's main checkout crashes or is cancelled before its last step, so .crew-worker.lock stays with a fresh started=. The user's agent then runs `git switch main` and is denied with \"wait for it, or run git -C against another tree\". No builder is left to wait for, and the main checkout is the tree the user needs. The lock is hidden from `git status` by .git/info/exclude, and the message names neither the file nor `crew-progress.py lock remove`, so the agent and the user cannot recover. They lose checkout, switch, restore and reset --hard for up to 6 hours.",
   "fix": "Name the lock file and the recovery step in the deny message, e.g. 'If no builder for task T is running, clear the lock with `crew-progress.py lock remove <root>` (or delete <root>/.crew-worker.lock)'. Consider having the orchestrator remove the lock when it sees a builder end abnormally.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Deny message omits the lock's age and expiry, so a live builder cannot be told from a dead one", "kind": "other", "confidence": 4,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 44, "evidence": ".claude/hooks/guard/worker-tree.sh:37", "verified": true,
   "validation": "The hook reads started= at line 37 and uses it only in the age check at line 43, never in the message text.",
   "excerpt": "started=$(awk -F= '$1==\"started\"{print $2}' \"$lock\" 2>/dev/null || true)",
   "comment": "Whether the lock was taken 2 minutes or 5h50m ago, the agent gets the same \"wait for it\". It cannot tell whether waiting will ever work or whether the lock is orphaned, so it either retries blindly or gives up without telling the user when the block lifts.",
   "fix": "Include the start time or elapsed time, and the expiry (started + 6h), in the deny text.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```