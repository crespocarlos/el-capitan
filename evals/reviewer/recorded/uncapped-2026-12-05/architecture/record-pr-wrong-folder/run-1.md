Read beyond the package: `.agent/tools/lib/git.py` (the only other file in the case; the `.task-id` reader, `place` and `mark_done` are not included)

Approach: redirect. Moving into the branch's worktree before the DONE gate is the right idea, but the hook looks for that worktree in the wrong repository. The task already records its repository and worktree, and those should decide where the gate runs.

Alternatives considered:
- **Don't build it; run `mark_done` in the session folder as before.** This is the bug the change exists to fix. If the session's HEAD is not the PR branch, the gate checks the review against the wrong commit.
- **Look up the worktree from the task's recorded `worktree` instead.** Call `worktrees(root=<task worktree>)` and match the branch, or use the recorded path directly once its branch matches. This wins. It uses a fact the system already owns, and it works whatever folder the session runs in. The diff's version only works when the session already sits in the same repository as the PR.
- **Have `mark_done` take a repository or worktree argument and stop relying on the process working directory.** This is cleaner long term: it would remove both `os.chdir` dances and the global state they change. It touches `mark_done` and everything that calls it, so it suits a follow-up, not this fix.

Likely next changes:
- PRs opened with `gh pr create -R` against another repository.
- Several clones of one repository.

Both stay cheap only if the lookup goes through the task's recorded remote and worktree. With the current lookup, each of them needs another guess in `branch_tree`.

**[attention] `branch_tree` searches the session folder's repository, not the PR's**

`record()` changes into the payload `cwd` and then calls `place`, which leads to `close`. From there, `branch_tree` calls `worktrees()` with no `root`. Per `git.py:9`, that lists the worktrees of "the repository at `root`, default the current directory", meaning whichever repository the session happens to be in.

Here is how it goes wrong. A session runs in repository A, or in `~`. The agent runs `cd ../B && gh pr create` (or `gh pr create -R org/B`) for branch `feat/x`. Two outcomes are possible:
- **A has no `feat/x`.** `branch_tree` returns `None`, and the DONE gate runs in A, checking B's review against A's HEAD. That is the same wrong-folder failure the change was meant to fix.
- **A also has a branch with that name.** The hook moves into A's worktree and runs the gate there, which is still the wrong place.

**[attention] The task's worktree now has two sources of truth**

The task records the worktree it was built in (`.task-id` `worktree`). The new code works the worktree out again from the session's repository and the branch name. The two answers differ whenever the session is not in the task's repository. The task record should be the one that decides; `branch_tree` should only confirm that the branch is checked out there.

Handoff to adversarial: `task_record_pr.py:14`: `branch_tree` catches only `GitError`, but `worktrees` uses `check=True`, which raises `CalledProcessError` when the session folder is not a git repository. Unless `GitError` is an alias for it (its definition is not in the package), the hook would crash before the DONE gate runs.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the worktree lookup uses the session folder's repository instead of the task's recorded worktree, so a session outside the PR's repository still runs the DONE gate in the wrong folder"},
 "findings": [
  {"label": "attention", "title": "branch_tree resolves worktrees from the session cwd's repository, not the PR's", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_record_pr.py", "line": 13, "evidence": ".agent/tools/lib/git.py:9", "verified": true,
   "validation": "worktrees(root=None) runs `git worktree list` with cwd=None; record() has already chdir'd to the payload cwd before place/close call branch_tree",
   "excerpt": "def worktrees(root: Path | None = None) -> list[tuple[Path, str]]:\n    \"\"\"`(path, branch)` for every worktree of the repository at `root`, default the current directory.\"\"\"",
   "comment": "A session running in repository A (or ~) runs `cd ../B && gh pr create` for branch feat/x. branch_tree lists A's worktrees: with no feat/x it returns None, so mark_done runs in A and checks B's review against A's HEAD, which is the same wrong-folder failure this change targets. If A also has feat/x, the hook moves into A's worktree instead.",
   "fix": "Look up the worktree from the task: read the task's recorded `worktree`, call worktrees(root=that path) and match the branch, or use the recorded path directly once its branch matches.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The task's worktree now has two sources: the .task-id record and a branch-name lookup in the session's repository", "kind": "other", "confidence": 3,
   "file": ".agent/tools/task/task_record_pr.py", "line": 22, "evidence": ".agent/tools/task/task_record_pr.py:22", "verified": true,
   "validation": "close() calls branch_tree(branch) and never consults the task's recorded worktree or remote",
   "excerpt": "    tree = branch_tree(branch)",
   "comment": "The task records its worktree in .task-id, and close() works it out again from the session's repository and the branch name. Whenever the session is not in the task's repository, the two answers differ, and the gate follows the guess instead of the record.",
   "fix": "Let the task's recorded worktree decide where the gate runs, and use the branch name only to confirm it is checked out there.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```