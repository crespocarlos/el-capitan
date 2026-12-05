Read beyond the package: none. A Glob of the working directory found only `.agent/tools/task/task_record_pr.py`. There are no callers, no tests, no `crew-task.py`, and no repository memory or guidance files, so I could not check any claim that something duplicates existing code.

Package note: the summary describes changes to `crew-task.py` (`mark-done --pr-url` and `mark-implementing --branch`), but the diff doesn't include them. The file also calls itself an "(excerpt)": `Pull`, `TaskState`, `tasks_in`, `head`, `candidates`, `close`, `append_pr`, `atomic_write` and `utc_stamp` are used but not defined in it. This review covers only `place` and `minimal_task`.

Approach: endorse. Matching the PR to a task by its `.task-id` `branch` is the right key, and `place` is safe to rerun (a second run finds the minimal task by branch and reports "already has"). The bugs below sit inside that design.

Skipped attack groups: Prompt text (no prompt files changed).

**[attention] A new PR on a reused branch name is filed on an old closed task**
`chosen = [r for r in matches if head(r) not in CLOSED] or matches`. When no open task matches, the code falls back to closed ones. Example: PR #10 on branch `fix-typo` gets a minimal DONE task. Later the branch is reused for PR #42. The only match is the DONE task from #10, so #42 is added to its PR list. No new task is created, and #42 never appears as its own row in `crew ls`. The same happens with an ABANDONED task: someone abandons a task, picks the work back up on the same branch and opens a PR. The PR goes onto the abandoned task, which stays ABANDONED. Both cases break the goal that "every PR shows up in `crew ls`". Possible fix: fall back to a closed match only when that task already lists this PR URL; otherwise create a minimal task (or return `candidates`).

**[attention] A PR in a repo with no tasks yet is silently dropped**
`return [minimal_task(...)] if scoped else []`. Opening the first PR in a repo that has no tasks yet returns an empty list. Nothing is recorded and no message is printed, which contradicts the summary's "every PR shows up in `crew ls`". The cause is that `minimal_task` reads `repo_remote_url` from an existing task (`owner.meta["repo_remote_url"]`). Possible fix: get the remote URL from `gh` / `git remote`. At minimum, print a line saying the PR was not recorded and why.

**[needs more info] Case of repo names in the `next(...)` lookup**
`next(r for repo in found.repos for r in scoped if r.repo.lower() == repo)` lowercases only one side. Suppose `tasks_in` matches repos case-insensitively but `found.repos` keeps the `gh` casing (`Org/Repo`). Then `scoped` is non-empty, `next` raises `StopIteration`, and the hook crashes at the moment it should create the minimal task. Does `Pull` lowercase `repos`? I couldn't check because `Pull` and `tasks_in` aren't in the package.

**[needs more info] Is this a second way to create a task?**
`minimal_task` writes `.task-id` and `SPEC.md` by hand. If `crew-task.py` already has a create path, there are now two places that define the task layout. They will drift: minimal tasks would be missing fields that `crew ls` or the DONE gate read, such as `spec_branch`. Slugs from `slug_of` can also collide. Two PRs with the same title get the same slug, and a fully non-ASCII title becomes `pr`. Does any command look tasks up by slug and assume slugs are unique? I couldn't check; `crew-task.py` isn't in the package.

**[attention] No tests for the new placement rules**
The diff adds branching logic with five outcomes (several matches, IMPLEMENTING close, append, spec-branch refusal, minimal task) and no test. Because nothing in the package is unchanged, I could only check that this diff adds none. The closed-fallback bug above is the kind of thing a single case would catch: "a DONE task on branch X, then a new PR URL on X".

```crew-reply
{"assessment": {"word": "approve", "clause": "branch-keyed placement records PRs on their task and is idempotent on rerun; the closed-task fallback and the no-tasks repo case still leave some PRs misfiled or unrecorded"},
 "findings": [
  {"label": "attention", "title": "Closed-task fallback files a new PR on an old DONE/ABANDONED task with a reused branch name", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 36, "evidence": ".agent/tools/task/task_record_pr.py:36", "verified": true,
   "validation": "chosen falls back to all matches when none is open; a single closed match takes the append_pr branch", "excerpt": "chosen = [r for r in matches if head(r) not in CLOSED] or matches",
   "comment": "PR #10 on branch `fix-typo` gets a minimal DONE task. Later the branch name is reused for PR #42. The only match is the DONE task, so #42 is appended to #10's task, no new task is created, and #42 never shows as its own row in `crew ls`. A PR opened on an ABANDONED task's branch is likewise attached to the abandoned task, which stays ABANDONED.",
   "fix": "Fall back to a closed match only when it already lists this PR URL; otherwise create a minimal task or return candidates.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "PR in a repo with no tasks is silently not recorded", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 49, "evidence": ".agent/tools/task/task_record_pr.py:49", "verified": true,
   "validation": "place returns [] when scoped is empty; minimal_task needs an existing task's repo_remote_url", "excerpt": "return [minimal_task(tasks_dir, found, scoped)] if scoped else []",
   "comment": "Opening the first PR in a repo with no tasks returns an empty list. No task is written and no message is printed, which contradicts the stated goal that every PR shows up in `crew ls`.",
   "fix": "Get repo_remote_url from gh/git so a minimal task can still be created, or at least print that the PR was not recorded and why.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Case-mismatched repo lookup can raise StopIteration in minimal_task", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_record_pr.py", "line": 19, "evidence": ".agent/tools/task/task_record_pr.py:19", "verified": true,
   "validation": "only r.repo is lowercased; found.repos casing and tasks_in matching are not in the package", "excerpt": "owner = next(r for repo in found.repos for r in scoped if r.repo.lower() == repo)",
   "comment": "Does Pull lowercase `repos`? If tasks_in matches repos case-insensitively but found.repos keeps gh's casing (`Org/Repo`), scoped is non-empty, next() raises StopIteration, and the hook crashes exactly when it should create the minimal task.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "minimal_task may be a second, hand-written task creator", "kind": "other", "confidence": 2,
   "file": ".agent/tools/task/task_record_pr.py", "line": 22, "evidence": ".agent/tools/task/task_record_pr.py:22", "verified": true,
   "validation": "writes .task-id and SPEC.md by hand; crew-task.py is not in the package to compare", "excerpt": "meta = {\"uuid\": directory.name, \"repo_remote_url\": owner.meta[\"repo_remote_url\"], \"branch\": found.branch,",
   "comment": "Does crew-task.py already have a create path? If so, there are two places defining the task layout, and minimal tasks will be missing fields that crew ls or the DONE gate read. slug_of also gives colliding slugs: identical titles share a slug, and a fully non-ASCII title becomes `pr`. If any command resolves tasks by slug, it will hit ambiguity.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the five placement outcomes", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 33, "evidence": ".agent/tools/task/task_record_pr.py:33", "verified": true,
   "validation": "Glob of the package shows only this file; the diff adds no test", "excerpt": "def place(found: Pull, tasks_dir: Path) -> list[str]:",
   "comment": "place has multi-match, IMPLEMENTING-close, append, spec-branch refusal and minimal-task outcomes, and none is tested. A broken fallback (for example, appending a new PR to an old DONE task with the same branch) would ship unnoticed.",
   "fix": "Add table tests over a temp tasks dir covering each branch, including a DONE task on a reused branch and an empty repo.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```