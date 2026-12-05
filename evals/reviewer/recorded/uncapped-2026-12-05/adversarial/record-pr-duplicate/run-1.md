Read beyond the package: none. The working tree holds only `.agent/tools/task/task_record_pr.py`, so I couldn't read `tasks_in`, `append_pr`, `head`, `close` or the PR-list storage.

**Main finding: the same PR can end up on two tasks.** The change describes two ways a PR gets recorded:
- **The hook** matches a task only by `.task-id` `branch`.
- **The orchestrator** records it with `mark-done --pr-url`. `mark-implementing` sets `branch` only when `--branch` is passed.

So a task moved to IMPLEMENTING without `--branch` has no `branch`, and `place()` can never match it. When that task's PR is created:

1. In `place()`, `matches` is empty (no task has that `branch`) and `drafted` is empty, so the code reaches `return [minimal_task(...)] if scoped else []`. It creates a new DONE task and records the PR on it.
2. The orchestrator then runs `mark-done --pr-url <same url>` on the real task. The PR is now on two DONE tasks, and `crew ls` lists the PR twice, once as a "no spec" ghost.

This also happens in the other order: if the PR URL is already in some task's PR list (for example from a manual `mark-done --pr-url` on a task with no `branch`, then the hook fires again), `place()` never checks PR lists. It only checks `branch` and `spec_branch`. The change only works when `branch` was recorded, which is the case someone happened to test.

Two smaller points:
- **IMPLEMENTING task with no `branch`:** the hook never puts it through the DONE gate. It stays open while its PR sits on a ghost task. That's the same root cause from the gate's side, so it's in the first finding's comment rather than filed separately.
- **`minimal_task` lookup:** `next(...)` has no default and compares `r.repo.lower() == repo`. If `found.repos` isn't lowercased, the hook raises `StopIteration` even though `scoped` isn't empty. I couldn't check how `Pull.repos` is normalised.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "place() falls through to minimal_task whenever no task carries the PR's branch, but the change itself lets real tasks lack `branch` (mark-implementing without --branch, mark-done --pr-url), so the PR is recorded on a spec-less ghost task as well as its real one"},
 "findings": [
  {"label": "blocking", "title": "Hook creates a duplicate minimal DONE task for a PR whose real task has no `branch` or already lists the URL", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 49, "evidence": ".agent/tools/task/task_record_pr.py:35-49", "verified": true,
   "validation": "place() looks up tasks only by meta['branch'] and meta['spec_branch']. It never checks any scoped task's PR list for found.url before calling minimal_task.",
   "excerpt": "    matches = [r for r in scoped if r.meta.get(\"branch\") == found.branch]\n    ...\n    return [minimal_task(tasks_dir, found, scoped)] if scoped else []",
   "comment": "A task moved to IMPLEMENTING without `--branch` has no `branch` in `.task-id`. When its PR is created, `matches` and `drafted` are both empty, so the hook creates a new DONE task that says the PR was 'opened with no spec' and records the URL on it. The orchestrator then runs `mark-done --pr-url <url>` on the real task, so the same PR is on two DONE tasks and `crew ls` shows it twice. The real task also never goes through the DONE gate from the hook. The same thing happens when the URL is already on some task's PR list and the hook fires again for it: nothing checks PR lists, so a second task is created.",
   "fix": "Before falling back to minimal_task, check every scoped task's PR list for found.url and treat a hit as already recorded. Also consider matching a single open IMPLEMENTING task in the repo that has no `branch` set (or listing it as a candidate) instead of creating a ghost task.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "minimal_task's owner lookup raises StopIteration if found.repos isn't lowercased", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_record_pr.py", "line": 19, "evidence": ".agent/tools/task/task_record_pr.py:19", "verified": true,
   "validation": "`next(...)` has no default and compares `r.repo.lower() == repo`, where `repo` comes from found.repos as-is. I couldn't read how Pull.repos is built or how tasks_in compares repos.",
   "excerpt": "    owner = next(r for repo in found.repos for r in scoped if r.repo.lower() == repo)",
   "comment": "Is `Pull.repos` always lowercased, and does `tasks_in` compare repos case-insensitively? If tasks_in matches 'Org/Repo' case-insensitively but found.repos keeps that casing, `scoped` is non-empty, no element passes `r.repo.lower() == repo`, and the hook crashes with StopIteration after `gh pr create`, so the PR isn't recorded anywhere. To settle it, call place() with found.repos=['Org/Repo'] and one task whose repo is 'Org/Repo' and no branch match. Expected: a minimal task is created. Failure: StopIteration.",
   "fix": "Lowercase both sides, or pass `scoped[0]` as the default to next().",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```