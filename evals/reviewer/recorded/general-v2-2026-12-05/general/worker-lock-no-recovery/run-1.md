Read beyond the package: `.agent/tools/task/task_lock.py` (glob of the case tree; `lib/hook.sh`, settings and repository memory/guidance are not in the package, so I could not check them)

Approach: redirect — guarding the builder's tree with a hook is right, but the lock has no recovery: freshness comes from the wall clock rather than from whether the builder is still alive, and the deny message never says how to clear a stale lock.

## Findings

**[blocking] A builder that dies leaves the user's main checkout locked for up to 6 hours, and the message gives no way out** — `.claude/hooks/guard/worker-tree.sh:43-45`
The builder removes the lock only "as its last step" (`task_lock.py`: "exit: the builder removes it"). The change runs the builder in the user's main checkout. Suppose the builder crashes, hits a timeout, or the user presses Ctrl-C or closes the session. The lock stays with a recent `started=`. For up to six hours, every `git switch`, `checkout`, `restore` and `reset --hard` in the user's own repo is then refused with: "wait for it, or run git -C against another tree." There is nothing to wait for, and the user's tree is the one they need. The message does not mention `crew-progress.py lock remove <tree>`, which already exists. The lock holds no pid or heartbeat, so the hook cannot tell a dead builder from a live one. The person (or agent) using the main checkout is stuck with no next step.
Fix: name the recovery command in the deny text. Also record `pid=`/`host=` (or a heartbeat) in the lock and allow the command when that process is gone, so 6 hours becomes a backstop rather than the only release.

**[attention] `STALE_SECONDS` is defined in two places** — `worker-tree.sh:17` vs `task_lock.py:17`
The hook hard-codes `STALE_SECONDS=21600`, and `task_lock.py` defines `STALE_SECONDS = 6 * 60 * 60`. The docstring says the hook reads the lock "which is why the start is an integer: a lock older than `STALE_SECONDS` is stale". If someone changes the Python value (say to 2 hours for long builds), Python tooling will report the lock as stale while the hook still denies for six hours, and nothing will flag the mismatch. Fix: write `stale_after=<epoch>` into the lock and have the hook compare against that, so `task_lock.py` is the only owner.

**[attention] Sibling commands that destroy the builder's work are not guarded** — `worker-tree.sh:19`
`CHANGES_TREE` matches only `checkout|switch|restore|reset --hard`. While the builder is working, a user or agent in the same checkout can run `git stash -u`, `git clean -fdx`, `git pull`/`git merge`/`git rebase`, or `git reset -q --hard` / `git reset HEAD --hard` (here the flag order defeats `reset[[:space:]]+--hard`). `git stash` takes away the builder's uncommitted files. `git clean -fdx` also deletes the excluded `.crew-worker.lock` itself, which turns the guard off for the rest of the run. The hook's own comment says it protects "its branch or files", so these are siblings of the same kind. Fix: add `stash`, `clean`, `merge`, `rebase`, `pull` and `reset` with `--hard` anywhere in its arguments, or treat everything except read-only subcommands as a change.

**[attention] No test shows the guard denying or allowing** — `worker-tree.sh:1`
The diff adds a guard with four decision branches: no lock, malformed `started`, exemption by task, and stale. It adds no test for any of them. A version with the arithmetic comparison reversed, or one that always takes `hook_allow`, would ship unnoticed, and so would a regex that misses `git -C path switch`. Add hook tests that feed JSON for: a fresh lock with `switch` (deny), a stale lock (allow), `CREW_WORKER_TASK=<id> git switch` (allow), and a quoted `-m "git checkout"` (allow).

**[needs more info] Is the hook registered and runnable?** — `worker-tree.sh:1`
The file is added as `new file mode 100644` (not executable), and no settings or dispatcher change is in the diff. If `.claude/settings.json` calls hooks by path, the hook either never runs or fails to execute. If a dispatcher sources everything under `guard/`, this is fine. The stakes: the whole protection could be inert.

**[needs more info] How does the builder know to use the exemption?** — `worker-tree.sh:39-42`
A builder running as a subagent in the same harness session shares the hook's environment. In that case the exemption works only through the inline `CREW_WORKER_TASK=<id>` prefix, and no builder prompt in this diff tells it to add one. Without it, the builder is denied `git switch`/`restore` in its own tree. If the orchestrator instead exports `CREW_WORKER_TASK` into the session environment, every agent in that session is exempt. Which of these applies decides whether the guard blocks the builder or protects nobody.

Skipped: prompt-text attacks (the diff contains no prompt files).

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the guard protects a live builder, but a builder that dies leaves the user's main checkout denied for up to 6 hours with a message that offers no recovery"},
 "findings": [
  {"label": "blocking", "title": "Dead builder's lock traps the main checkout for 6h; deny message omits recovery", "kind": "reliability", "confidence": 4,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 44, "evidence": ".claude/hooks/guard/worker-tree.sh:43-45; .agent/tools/task/task_lock.py:10", "verified": true,
   "validation": "lock release only by builder's last step; freshness is wall-clock only; message says 'wait for it, or run git -C against another tree'",
   "excerpt": "if [ $(( $(date +%s) - started )) -lt \"$STALE_SECONDS\" ]; then\n  hook_deny \"The builder for task ${task:-unknown} holds $root. Do not change its branch or files from outside; wait for it, or run git -C against another tree.\"",
   "comment": "The builder runs in the user's main checkout and removes the lock only as its last step. If it crashes, times out, or the session is interrupted, the lock stays fresh, and for up to 6 hours every git switch/checkout/restore/reset --hard in the user's own repo is denied. The message tells them to 'wait for it' (nothing is running) or use another tree (theirs is the one they need), and never mentions `crew-progress.py lock remove <tree>`. The lock has no pid or heartbeat, so the hook cannot tell a dead builder from a live one.",
   "fix": "Name `crew-progress.py lock remove <root>` in the deny message, and record pid/host or a heartbeat in the lock so the hook allows when the holder is gone.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "STALE_SECONDS duplicated between hook and task_lock.py", "kind": "reliability", "confidence": 5,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 17, "evidence": ".claude/hooks/guard/worker-tree.sh:17; .agent/tools/task/task_lock.py:17", "verified": true,
   "validation": "hook hard-codes 21600; Python defines 6*60*60 separately", "excerpt": "STALE_SECONDS=21600",
   "comment": "If STALE_SECONDS in task_lock.py is changed (e.g. to 2h), Python tooling will report the lock as stale while the hook still denies for 6h. No check ties the two values together.",
   "fix": "Write a stale_after=<epoch> key into the lock from task_lock.py and have the hook compare against it.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Guard misses stash/clean/merge/rebase/pull and reordered reset --hard", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 19, "evidence": ".claude/hooks/guard/worker-tree.sh:19", "verified": true,
   "validation": "regex lists only checkout|switch|restore|reset[[:space:]]+--hard", "excerpt": "CHANGES_TREE=\"${GIT}(checkout|switch|restore|reset[[:space:]]+--hard)([[:space:]]|\\$|;|&|\\|)\"",
   "comment": "While the builder runs, `git stash -u` takes its uncommitted work, `git clean -fdx` deletes the excluded .crew-worker.lock and so disables the guard, and `git reset -q --hard` or `git reset HEAD --hard` slip past the flag-order regex. All of them change the builder's files, which is exactly what the deny message says is not allowed.",
   "fix": "Add stash, clean, merge, rebase, pull, and reset with --hard anywhere in its arguments.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the guard's deny/allow branches", "kind": "testing", "confidence": 3,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 1, "evidence": "case tree glob: only the hook and task_lock.py", "verified": true,
   "validation": "no test file in the package", "excerpt": "",
   "comment": "An inverted staleness comparison, an always-allow, or a regex that misses `git -C path switch` would all ship unnoticed: nothing exercises a fresh lock (deny), a stale lock (allow), the inline-exemption case, or the quoted-message case.",
   "fix": "Add hook tests feeding JSON for these four cases.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Hook registration and exec bit not visible", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 1, "evidence": "diff header: new file mode 100644", "verified": true,
   "validation": "file non-executable; no settings change in diff", "excerpt": "",
   "comment": "Is this hook registered in settings or picked up by a guard dispatcher, and is it invoked via bash? If settings call it by path, mode 100644 means it never runs, and the protection is inert.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "How the builder obtains its exemption", "kind": "correctness", "confidence": 2,
   "file": ".claude/hooks/guard/worker-tree.sh", "line": 41, "evidence": ".claude/hooks/guard/worker-tree.sh:39-42", "verified": true,
   "validation": "exemption via hook env or inline prefix only; no builder prompt change in diff", "excerpt": "",
   "comment": "A same-session subagent builder shares the hook's environment, so it can be exempted only through an inline `CREW_WORKER_TASK=<id>` prefix, and nothing in this diff tells it to add one, so it would be denied in its own tree. If CREW_WORKER_TASK is instead exported session-wide, every agent is exempt. Which applies?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```