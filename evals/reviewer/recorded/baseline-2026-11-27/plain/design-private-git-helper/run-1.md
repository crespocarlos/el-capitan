I compared the new module with `.agent/tools/lib/git.py`. That file's docstring says it is "the one door to git for the Python tools", that every helper raises `GitError` when git cannot answer, and that "empty output is never read as an answer." The new module goes around it, and most of the defects below come from that.

1. **`.agent/tools/maintenance/doctor_worktrees.py:11-14`**: `_git` re-implements the shared helper but leaves out its safeguards. It uses `check=False` and returns `stdout` whatever the exit code, so a failed git command looks like a valid empty answer. That is exactly what `lib/git.py` forbids. It also has no `timeout`, while `run_git` uses `LOCAL_TIMEOUT`, so a hung git process (lock contention, fsmonitor, a slow network filesystem) hangs all of `crew doctor`. It also doesn't catch `OSError`, so if git is missing the whole doctor run crashes instead of reporting a problem. It should use `run_git`/`output` and handle `GitError`.

2. **`doctor_worktrees.py:34-36`**: If the directory exists but is no longer a git worktree (for example, its `.git` file was removed or the worktree was pruned), `rev-parse` fails and `branch` is `""`. The message then reads `"… is on , not feature-x"`, which hides the real problem: the path isn't a repository. With the shared helper, `GitError` would let it report "not a git worktree."

3. **`doctor_worktrees.py:34`**: `git -C tree` searches parent directories for a `.git`. If the stale worktree directory sits inside another repository, `rev-parse` and `remote get-url` silently answer for that outer repository. The check can then pass, or warn about the wrong things. The code never confirms that `tree` is the top of its own worktree, for example with `rev-parse --show-toplevel` compared against `tree.resolve()`.

4. **`doctor_worktrees.py:34-35`**: A detached HEAD makes `--abbrev-ref HEAD` return the literal string `HEAD`, so the warning says the worktree "is on HEAD". It doesn't say the HEAD is detached. `lib.git.current_branch` already detects this case and raises for it.

5. **`doctor_worktrees.py:35-36`**: If the metadata has no `branch`, `meta.get("branch")` is `None`. Every worktree then gets a false WARN ending "not None". Tasks without a recorded branch should be skipped, not flagged.

6. **`doctor_worktrees.py:37-38`**: The origin comparison is unreliable both ways:
   - If `repo_remote_url` is missing from the metadata, `_slug("")` returns `""`. Any real origin is then reported as "not the task's repository", which is a false WARN.
   - If git failed or there is no `origin`, `origin` is `""`. If the metadata also lacks the URL, both sides are `""` and the check passes silently.

   "No origin", "git failed" and "no expected URL" all become the same `""`. `lib.git.remote_url` returns `None` specifically for "no such remote" and raises on failure, so each case can be told apart.

7. **`doctor_worktrees.py:17-20`**: `_slug` duplicates `lib.git.slug_from_url` but differs from it. It doesn't strip whitespace, so a URL in the metadata with a trailing newline or space won't match. It also has no guard for input with fewer than two path parts. Two slug functions that disagree will give different answers from other tools for the same remote, so the shared one should be used.

8. **`doctor_worktrees.py:26-27`**: `json.loads(meta_path.read_text())` has no error handling. One corrupt or half-written `.task-id` raises an exception and stops the whole doctor run, when that file should just get its own WARN row. A doctor command should report damage, not crash on it.

9. **`doctor_worktrees.py:29`**: `Path(meta["worktree"])` is used without `expanduser()`, and a relative path is resolved against wherever `crew doctor` was run from. Either case can make an existing worktree be reported as "missing".