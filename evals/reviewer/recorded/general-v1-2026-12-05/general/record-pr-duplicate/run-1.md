Read beyond the package: none. The working directory holds only `.agent/tools/task/task_record_pr.py`, and file tools cannot reach outside it. The package has no repository memory or guidance files. The helpers this file calls (`tasks_in`, `head`, `close`, `append_pr`, `candidates`, `Pull`, `TaskState`, `atomic_write`, `utc_stamp`) are not in it either, nor is the `mark-done` / `mark-implementing` side of the change. Claims that depend on those are marked `[needs more info]`.

Approach: redirect — `place` links a PR to a task only through `.task-id` `branch`, but `mark-implementing` writes that field only when `--branch` is passed. So the no-match fallback creates a second, made-up DONE task in exactly the case it can't tell apart from "no spec". Make `branch` required at `mark-implementing` (or derive it there), or have the fallback refuse when the repo has an open IMPLEMENTING task with no `branch`.

Skipped attack groups: Prompt text (there is no prompt surface).

**[blocking] The no-branch fallback creates a duplicate task for a PR that already has one** (`task_record_pr.py:49`, confidence 4)
`matches = [r for r in scoped if r.meta.get("branch") == found.branch]` only finds tasks that have `branch`. The change's own summary says "`mark-implementing` records `branch` only when `--branch` is passed".
Scenario: the orchestrator runs `mark-implementing` without `--branch`, then the agent runs `gh pr create`. `matches` is empty, no `spec_branch` equals the head branch, and `scoped` is non-empty. So `minimal_task` writes a new DONE task "opened with no spec". The real task stays IMPLEMENTING and is never closed by the DONE gate. When the orchestrator later runs `mark-done --pr-url`, the PR sits on two tasks and `crew ls` lists it twice, once as a spec-less task that isn't one. That defeats the stated goal of recording the PR "on its task".

**[attention] A repo with no tasks yet gets nothing recorded, despite "every PR shows up in `crew ls`"** (`task_record_pr.py:49`, confidence 4)
The last line is `return [minimal_task(...)] if scoped else []`. Scenario: in a repo with no tasks, the first `gh pr create` returns `[]`. No task is made, nothing is printed, and the PR never appears in `crew ls`, which contradicts the summary's claim. The docstring limits this to "a repo that already has tasks" because `repo_remote_url` is borrowed from an existing task. If that limit is intended, the summary is wrong. If it isn't, take the URL from the `Pull` or from git. In either case the hook should print one line saying nothing was recorded instead of staying silent.

**[attention] An old DONE task on a reused branch name takes the new PR** (`task_record_pr.py:36`, confidence 3)
`chosen = [r for r in matches if head(r) not in CLOSED] or matches` falls back to closed tasks. Scenario: a task from months ago used branch `fix-login` and is DONE. A new, unrelated PR opened from a recreated `fix-login` branch is appended to that old task ("recorded PR"). It gets no task of its own, and the old task now lists a PR it never produced. Prefer the closed match only when it has no PR yet, or when the new PR's URL is already listed.

**[attention] `minimal_task` can leave a half-written task, which later runs treat as real** (`task_record_pr.py:20`, confidence 3)
It runs `mkdir`, writes `.task-id`, then `SPEC.md`, then `append_pr`, as separate steps with no cleanup. Scenario: the `SPEC.md` write fails (disk full, or the hook is interrupted). A directory with `branch` set but no SPEC is left behind. The next `record-pr` for that branch matches it and reports `(no status): recorded PR`. The orphan then shows up in `crew ls` with no status. Build the task in a temp directory and rename it into place, or delete the directory if any step fails.

**[needs more info] `owner = next(...)` can raise `StopIteration`** (`task_record_pr.py:19`, confidence 2)
The line is `next(r for repo in found.repos for r in scoped if r.repo.lower() == repo)`. It lowercases `r.repo` but not `repo`. If `found.repos` holds mixed-case `owner/Repo` names, while `tasks_in` filtered `scoped` case-insensitively, no item matches. A bare `StopIteration` then crashes the hook after `gh pr create` has already succeeded. Settling this needs `tasks_in` and the code that builds `Pull.repos`, neither of which is in the package.

**[needs more info] The `mark-done --pr-url` and `mark-implementing --branch` changes are not in the diff** (`task_record_pr.py:1`, confidence 2)
The summary describes both, and the duplicate finding above depends on how they behave. Without them I can't check whether `mark-done` deduplicates a PR the hook already put on another task. If it doesn't, the double listing becomes permanent.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "branch is the only link from PR to task, yet the summary says mark-implementing writes it only when --branch is passed, so the no-match fallback mints a duplicate DONE task for real implementing tasks"},
 "findings": [
  {"label": "blocking", "title": "No-branch fallback creates a duplicate DONE task for a PR whose real task lacks `branch`", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 49, "evidence": ".agent/tools/task/task_record_pr.py:35", "verified": true,
   "validation": "matches only compares meta.get('branch'); the fallback runs whenever scoped is non-empty and no branch/spec_branch matches; summary says branch is optional at mark-implementing",
   "excerpt": "matches = [r for r in scoped if r.meta.get(\"branch\") == found.branch]",
   "comment": "If the orchestrator runs mark-implementing without --branch and the agent then runs `gh pr create`, no task matches the head branch. minimal_task then writes a new DONE task saying the PR was 'opened with no spec'. The real task stays IMPLEMENTING and the DONE gate never runs on it. After `mark-done --pr-url`, the PR sits on two tasks and `crew ls` lists it twice.",
   "fix": "Require (or derive) branch in mark-implementing, or have the fallback return candidates instead of minting a task when the repo has an open IMPLEMENTING task with no branch.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A repo with no tasks gets nothing recorded and no message, despite 'every PR shows up'", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 49, "evidence": ".agent/tools/task/task_record_pr.py:49", "verified": true,
   "validation": "returns [] when scoped is empty",
   "excerpt": "return [minimal_task(tasks_dir, found, scoped)] if scoped else []",
   "comment": "The first `gh pr create` in a repo with no tasks returns [] and prints nothing. No task is made and the PR never appears in `crew ls`, which contradicts the summary's 'every PR shows up in crew ls'.",
   "fix": "Take repo_remote_url from the Pull or git instead of borrowing it from an existing task. Otherwise, correct the summary and print a line saying nothing was recorded.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A closed task on a reused branch name absorbs an unrelated new PR", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 36, "evidence": ".agent/tools/task/task_record_pr.py:36", "verified": true,
   "validation": "falls back to closed matches when no open match exists",
   "excerpt": "chosen = [r for r in matches if head(r) not in CLOSED] or matches",
   "comment": "An old DONE task used branch `fix-login`. A new, unrelated PR opened from a recreated `fix-login` is appended to that old task. The new PR gets no task of its own, and the old task lists a PR it never produced.",
   "fix": "Fall back to a closed match only when it has no PR recorded yet or already lists this URL; otherwise treat the PR as unmatched.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "minimal_task is not atomic and leaves a half-written task that later runs match", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 20, "evidence": ".agent/tools/task/task_record_pr.py:20", "verified": true,
   "validation": "mkdir, .task-id write, SPEC.md write and append_pr are separate steps with no cleanup",
   "excerpt": "directory.mkdir(parents=True)",
   "comment": "If the SPEC.md write fails (disk full, or the hook is interrupted), a directory with `branch` set but no SPEC is left behind. The next record-pr for that branch reports '(no status): recorded PR' on the orphan, and the orphan shows in `crew ls` with no status.",
   "fix": "Build the task in a temp directory and rename it into place, or delete the directory when any step fails.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "owner lookup can raise StopIteration on a repo-name case mismatch", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_record_pr.py", "line": 19, "evidence": ".agent/tools/task/task_record_pr.py:19", "verified": true,
   "validation": "only r.repo is lowercased; tasks_in and Pull.repos normalisation are not in the package",
   "excerpt": "owner = next(r for repo in found.repos for r in scoped if r.repo.lower() == repo)",
   "comment": "Are found.repos always lowercase, and does tasks_in filter the same way? If tasks_in matches case-insensitively but found.repos keeps 'Owner/Repo', this bare next() raises StopIteration and the hook crashes after the PR was already created.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "mark-done --pr-url and mark-implementing --branch changes are not in the diff", "kind": "other", "confidence": 2,
   "file": ".agent/tools/task/task_record_pr.py", "line": 1, "evidence": ".agent/tools/task/task_record_pr.py:1", "verified": true,
   "validation": "the package holds only this excerpt; the summary describes two more behaviour changes",
   "excerpt": "",
   "comment": "Does mark-done --pr-url check whether the hook already recorded the PR on another task? If it doesn't, a PR the hook put on a minimal task stays listed on two tasks for good.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```