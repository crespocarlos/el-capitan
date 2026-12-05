Read beyond the package: none. The working directory holds only `task_ship.py`, so `recorded_steps`, `done_holds`, `push` and `pr_url` are outside what I could see.

**Who uses this:** the task owner, an operator or an agent, who runs `crew-task.py ship` again after a stop. They trust that each line saying "already done" has been checked again, as the change promises.

**Assessment:** The change mostly does what it promises. It resumes from the first step that no longer holds, and it checks the push step again against the remote. The PR step is the exception. It counts as done whenever a URL was recorded once. So if the PR has since been closed, a re-run still reports success and marks the task DONE.

Criteria: 1 satisfied, 1 partially satisfied, 0 contradicted, 1 unverified
- Resumes from the first step that no longer holds: satisfied for push (`push_holds` compares the remote ref with HEAD).
- Checks the earlier steps again on a re-run: partially satisfied. The PR step is never checked again (line 32).
- Ships through to DONE: unverified, because `done`/`done_holds` are not in the excerpt.

1. **[blocking] A closed PR still counts as shipped.** On line 32, the PR step's check is `"pr": lambda _, value: bool(value)`. It only asks whether a URL was recorded, not whether that PR is still open.

   Here is how it goes wrong. `ship` opens a draft PR and records `SHIP: pr <url>`. Then a later step stops, for example `done`. While fixing the cause, someone closes the PR: a reviewer, the owner cleaning up, or a bot. The owner runs `ship` again. Push may run again because HEAD moved, but then `ship` prints `ship: pr already done (https://…/pull/N)`, marks the task DONE and exits 0.

   The task now says it shipped, and its PR link points at a closed PR that nobody will review or merge. The new commits sit on a branch with no open PR. The owner sees "already done" and has no reason to look.

   This undercuts the promise that each earlier step is checked again. `open_pr` already knows how to look for an open PR (`gh pr list … --state open`), but the check never uses that lookup.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "a re-run checks push again but treats any recorded PR URL as holding, so a closed PR is reported 'already done' and the task is marked DONE, which breaks the promise to re-check earlier steps"},
 "findings": [{"label": "blocking", "title": "pr step holds on any recorded URL, so a closed PR is reported 'already done' and the task ships as DONE", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 32, "evidence": ".agent/tools/task/task_ship.py:32", "verified": true,
   "validation": "STEP_HOLDS maps pr to `lambda _, value: bool(value)`; run() skips any step whose check returns true and prints 'already done', so nothing confirms the recorded PR is still open",
   "excerpt": "STEP_HOLDS = {\"stage\": stage_holds, \"commit\": commit_holds, \"merge\": merge_holds, \"test\": test_holds,\n              \"push\": push_holds, \"pr\": lambda _, value: bool(value), \"done\": done_holds}",
   "comment": "ship opens a draft PR and records `SHIP: pr <url>`, then a later step stops. Before the owner re-runs, the PR is closed (by a reviewer, by cleanup or by a bot). On the re-run, push may run again, but the pr step prints `ship: pr already done (<url>)`, then the done step marks the task DONE and the command exits 0. The task now claims it shipped and links a closed PR. The new commits sit on a branch with no open PR, and the owner was told every earlier step was re-checked.",
   "fix": "Make the pr check ask whether the recorded URL is still an open PR, for example `gh pr view <url> --json state` equal to OPEN, or reuse the open-PR listing in open_pr. When it is not open, run open_pr again, and say in the output that the earlier PR was closed so the owner knows why a new one appeared.",
   "suggestion": "", "hunks": [], "preexisting": false}]}
```