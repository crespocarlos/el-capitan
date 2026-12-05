Read beyond the package: none. The working directory holds only `.task-id` and `task_ship.py`, so I could not read the definitions of `TaskState`, `task.repo`, `slug_from_url` or `mark-implementing`.

**Review: `crew-task.py ship`, target and base selection**

```
Approach: endorse — one `ship` command that runs in the worktree recorded at Gate 2 and refuses when that worktree is on the wrong branch is the right shape; the defects are inside it, not in the approach.
Alternatives considered:
- Keep the manual commit / push / `gh pr create` steps (don't build it) — loses: nothing then ties the PR to the task's recorded branch and worktree, and that tie is the whole reason for the command.
- Have `ship` take everything (repository, base, branch, worktree) from `.task-id`, the record Gate 2 wrote, and use git remotes only to resolve the push remote — wins against the diff as written: the task has one owner for each fact. The diff does this for branch and worktree, but works out the target repository and the base again from the worktree.
```

`prepare` follows the record for `branch` and `worktree`, which is right. `where_to` does not. Gate 2 records `repo_remote_url` (`git@github.com:acme/widgets.git`) and `base` (`main`) in `.task-id`, and `where_to` ignores both: it takes the repository from whatever remotes the worktree has, and the base from the spec or the remote's default branch. Each of these facts now has two owners, and they will disagree on ordinary setups.

1. **[blocking] The PR target repository comes from the clone's remotes, not from the task's `repo_remote_url`.** `remote = "upstream" if remote_url(tree, "upstream") else "origin"`, then `target = slug_from_url(remote_url(tree, remote))`. `task.repo` is only a fallback, and only used when the remote is `origin`.
   - **Failure:** a task recorded for `acme/widgets`, in a worktree whose clone also has an `upstream` remote (say `bigcorp/widgets`, a common fork setup). `ship` opens the draft PR against `bigcorp/widgets`, with head `acme:feat/retry-budget`, and nothing stops it.
   - The same split happens when `origin` was re-pointed after Gate 2.
   - The command's contract is "open the task's draft PR", so the work lands, possibly publicly, in a repository the task never named.
   - **Fix:** `.task-id` owns the target. Use the slug from `repo_remote_url`, pick the push remote whose URL matches it, and refuse when no remote matches.

2. **[attention] The base ignores the recorded `base`.** `base = named.group(1) if named else default_branch(tree, remote)`, so `meta["base"]` is never read.
   - **Failure 1:** a task recorded with base `release/2.x` and a spec with no `## Base:` line. `ship` merges and targets the remote's default branch (`main`). The PR then carries unrelated commits, or the merge step conflicts.
   - **Failure 2:** with an `upstream` remote, the default branch is read from a different repository than the one Gate 2 used.
   - **Fix:** use `task.meta["base"]` first. If you keep the spec's `## Base:` as an override, refuse when it disagrees with the recorded base, rather than picking one silently.

3. **[nit] `where_to` reads the current branch from git again** (`branch = current_branch(tree)`), although `prepare` has just checked it against the recorded `branch`. It is harmless now. The cost: the head ref has a third source for the branch, which goes wrong if `where_to` is ever called without that check. Pass `branch` in from `prepare`.

```crew-reply
{"assessment": {"word": "approve", "clause": "ship is the right single-step mechanism and correctly enforces the recorded branch/worktree; the target repo and base must also come from .task-id rather than re-derived from remotes"},
 "findings": [
  {"label": "blocking", "title": "PR target repository is re-derived from worktree remotes (upstream preferred) instead of the task's recorded repo_remote_url", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 10, "evidence": ".agent/tools/task/task_ship.py:10-13; .task-id:3", "verified": true,
   "validation": "where_to picks 'upstream' when present and targets slug_from_url of that remote; task.repo is used only as a fallback when remote is origin; .task-id records repo_remote_url git@github.com:acme/widgets.git",
   "excerpt": "remote = \"upstream\" if remote_url(tree, \"upstream\") else \"origin\"\n    target = slug_from_url(remote_url(tree, remote)) or (task.repo if remote == \"origin\" else \"\")",
   "comment": "Gate 2 records the task's repository in .task-id (repo_remote_url), but ship picks the target from the clone's remotes. A task recorded for acme/widgets, shipped from a clone that also has an `upstream` remote (bigcorp/widgets), gets its draft PR opened against bigcorp/widgets with head acme:feat/retry-budget. The same happens when origin was re-pointed after Gate 2. Nothing checks the target against the recorded repository, so the PR lands, possibly publicly, in a repository the task never named.",
   "fix": "Take the target slug from task.meta['repo_remote_url'], choose the push remote whose URL matches it, and raise Stop when no remote matches, instead of preferring 'upstream'.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Base comes from the spec's `## Base:` or the remote's default branch and ignores the base recorded in .task-id", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 12, "evidence": ".agent/tools/task/task_ship.py:11-12; .task-id:8", "verified": true,
   "validation": "base = named.group(1) if named else default_branch(tree, remote); meta['base'] is never read, though .task-id records \"base\": \"main\"",
   "excerpt": "named = SPEC_BASE.search(task.text)\n    base = named.group(1) if named else default_branch(tree, remote)",
   "comment": "A task recorded at Gate 2 with base release/2.x, whose spec has no `## Base:` line, is shipped against the remote's default branch (main). ship merges main and targets it, so the PR carries unrelated commits or the merge step conflicts. When an `upstream` remote exists, the default branch is also read from a different repository than the one Gate 2 used.",
   "fix": "Use task.meta['base'] first. If the spec's `## Base:` stays as an override, refuse when it disagrees with the recorded base rather than picking one silently.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "where_to reads the current branch from git again instead of using the branch prepare already checked", "kind": "other", "confidence": 3,
   "file": ".agent/tools/task/task_ship.py", "line": 16, "evidence": ".agent/tools/task/task_ship.py:16,30-32", "verified": true,
   "validation": "prepare checks current_branch(tree) == meta['branch'], then where_to calls current_branch(tree) again to build the head ref",
   "excerpt": "branch = current_branch(tree)",
   "comment": "Harmless today, but the head ref gets a third source for the branch, which goes wrong if where_to is ever called without prepare's check. Passing the checked branch in removes that path.",
   "fix": "Pass the checked branch from prepare into where_to.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```