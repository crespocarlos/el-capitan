Read beyond the package: none (the only unchanged file in the package is `.agent/tools/lib/git.py`, which I read)

**Approach: redirect.** The change finds the worktree by asking `git worktree list` from the session's folder, but the session's folder is the thing that can't be trusted. The task already records the worktree it was implemented in (`.task-id` `worktree`), and that should be the first place to look.

The bug being fixed: the hook runs in whatever folder the session is in, so the DONE gate compares the review against the wrong HEAD. `branch_tree` calls `worktrees()` with no `root`, so git runs in the current directory. During `close`, that is still the payload `cwd`, because `record` changed into it and `place` runs inside that `try`. The fix therefore only works when the session folder is already a worktree of the PR's repository, which is exactly the case where the original bug was least likely.

Two options I considered:
1. **Use what already exists.** Read the task's recorded `worktree` and run the gate there, after checking that the folder still exists and has `branch` checked out. This covers every case where the PR came from the folder the task recorded. It only misses a PR pushed from some other checkout, and the current `worktrees()` lookup can stay as the fallback for that.
2. **A better version of the current design.** Pass `root=<the task's worktree>` into `worktrees()`. This also fixes the wrong-folder lookup, but it still depends on the recorded folder.

Either way, the folder that decides the lookup should come from the task, not the session.

Attack groups skipped: prompt text (there are no prompt files).

### Findings

**[blocking] The worktree lookup runs in the session folder, so the wrong-folder bug is still there** (`task_record_pr.py:13`)
`worktrees()` defaults `root` to the current directory (`git.py:9`: "default the current directory"), and that directory is the payload `cwd`.
- **Scenario:** a session opened at `~/code` (not a repository) runs `cd api && gh pr create`. `git worktree list` fails, `tree` is `None`, and `mark_done` runs in `~/code`. The gate checks HEAD in the wrong folder: the same failure this change exists to fix.
- **Fix:** resolve the worktree from the task's recorded `worktree` (or call `worktrees(root=that)`), and use the session folder only as a fallback.

**[attention] The lookup matches on branch name alone, so it can pick another repository's worktree** (`task_record_pr.py:13`)
The tuple `(path, name)` is matched only on `name == branch`. Nothing checks that the folder belongs to the repository whose remote URL the task records.
- **Scenario:** the session runs in repository A, which has its own `fix-login` worktree. The PR is for repository B's `fix-login`. The gate changes into A's worktree and compares B's review against A's HEAD. It then either reports a false failure or passes on the wrong commit.
- **Fix:** compare the worktree's `remote.origin.url` with the task's recorded remote before using it.

**[attention] `except GitError` does not catch what `worktrees()` actually raises** (`task_record_pr.py:14`)
`git.py:10-11` calls `subprocess.run(..., timeout=10, check=True)` with no wrapper. Its failures come out as `CalledProcessError`, `TimeoutExpired`, or `FileNotFoundError` (no git installed). `GitError` is not defined in `git.py`, and there is no code that converts these errors into it.
- **Scenario:** the session folder is not a git repository. `git worktree list` exits 128 and `CalledProcessError` escapes from `close`. The PR has already been appended by `append_pr`, but the gate never runs and none of the hook's output is printed.
- I couldn't see the module's imports (the file is an excerpt), so this rests on `git.py` as shown.
- **Fix:** catch `(subprocess.SubprocessError, OSError)` in `branch_tree`, or make `worktrees()` raise `GitError`.

**[attention] When no worktree is found, the gate runs silently in the session folder** (`task_record_pr.py:24-27`)
If `tree is None`, `mark_done` runs in the session folder, and the output never says which folder it checked.
- **Scenario:** the branch's worktree was removed after the push. The gate checks the session folder's HEAD and prints "stays …" with a fix command. The operator then runs that command from the same wrong folder and gets the same failure, with no hint that the folder was the cause.
- **Fix:** add a line saying which folder was checked, or that no worktree has `branch` checked out. Also put a `cd <worktree>` in the `MARK_DONE` hint.

**[attention] No test covers resolving the worktree when the session is in another folder**
The package adds `branch_tree` and the `chdir` around `mark_done` but includes no test. The case to cover: a payload `cwd` outside the PR's repository, with the branch checked out in a sibling worktree, should run the gate in that worktree. A broken version that never changes folder would currently pass unnoticed.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the worktree is resolved by running git in the session's cwd, the same untrusted folder the change exists to escape, while the task already records its worktree"},
 "findings": [
  {"label": "blocking", "title": "branch_tree resolves worktrees from the session cwd, so the wrong-folder bug persists", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 13, "evidence": ".agent/tools/lib/git.py:9", "verified": true,
   "validation": "worktrees() defaults root to the current directory; close runs inside record's chdir(payload cwd)",
   "excerpt": "\"\"\"`(path, branch)` for every worktree of the repository at `root`, default the current directory.\"\"\"",
   "comment": "A session at ~/code (not a repo) that runs `cd api && gh pr create`: git worktree list fails in ~/code, tree is None, and mark_done checks HEAD in ~/code, the exact wrong-folder failure this change targets. The lookup only works when the session folder is already a worktree of the PR's repo.",
   "fix": "Resolve the folder from the task's recorded `.task-id` worktree (verify it exists and has `branch` checked out), or call worktrees(root=<that worktree>); use the session cwd only as a fallback.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Worktree match is by branch name only, with no check of the repository", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 13, "evidence": ".agent/tools/task/task_record_pr.py:13", "verified": true,
   "validation": "matches `name == branch` with no remote comparison against the task's recorded remote URL",
   "excerpt": "return next((path for path, name in worktrees() if name == branch), None)",
   "comment": "The session runs in repo A, which has a `fix-login` worktree, and the PR is repo B's `fix-login`: the gate chdirs into A's worktree and checks B's review against A's HEAD, giving a false failure or a pass on the wrong commit.",
   "fix": "Confirm the worktree's origin URL equals the task's recorded remote before using it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "except GitError does not catch the exceptions worktrees() raises", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 14, "evidence": ".agent/tools/lib/git.py:10", "verified": true,
   "validation": "subprocess.run(..., timeout=10, check=True) with no wrapper; GitError is not defined in git.py",
   "excerpt": "out = subprocess.run([\"git\", \"worktree\", \"list\", \"--porcelain\"], cwd=root, capture_output=True, text=True,\n                         timeout=10, check=True).stdout",
   "comment": "In a session folder that is not a git repo, git exits 128 and CalledProcessError escapes close() after append_pr has already written the PR: the gate never runs and none of the hook's lines are printed. TimeoutExpired and FileNotFoundError (no git) escape the same way.",
   "fix": "Catch (subprocess.SubprocessError, OSError) in branch_tree, or have worktrees() raise GitError.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Silent fallback to the session folder when no worktree is found", "kind": "other", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 24, "evidence": ".agent/tools/task/task_record_pr.py:24", "verified": true,
   "validation": "tree None skips chdir and no output line names the folder checked",
   "excerpt": "if tree is not None:\n            os.chdir(tree)",
   "comment": "The branch's worktree was removed after the push: the gate checks the session folder's HEAD and prints the 'stays ... run: mark-done' hint. The operator reruns it from the same wrong folder and fails again, with no clue that the folder was the cause.",
   "fix": "Print which folder the gate checked (or that no worktree has the branch) and include a `cd <worktree>` in the MARK_DONE hint.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers resolving the worktree from a foreign session cwd", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 10, "evidence": ".agent/tools/task/task_record_pr.py:10", "verified": true,
   "validation": "package contains no test for branch_tree or the chdir around mark_done",
   "excerpt": "def branch_tree(branch: str) -> Path | None:",
   "comment": "An implementation that never changes folder would pass unnoticed: no test checks that a payload cwd outside the PR's repo, with the branch checked out in a sibling worktree, runs mark_done in that worktree.",
   "fix": "Add a test with two worktrees and a payload cwd elsewhere, asserting the cwd seen by mark_done.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```