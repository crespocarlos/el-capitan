Read beyond the package: `.agent/tools/lib/git.py` (in the working directory, unchanged by the diff). No other Python file exists in the case, so `doctor_worktrees.py` has no other in-repo consumers or tests to check.

**Approach: redirect.** The check is worth having, but it should read git through `.agent/tools/lib/git.py` rather than its own `_git` and `_slug`. That module calls itself "The one door to git for the Python tools" and promises "empty output is never read as an answer". The new private helpers break that promise.

**Alternatives considered:**
- **Use what exists** (`current_branch`, `remote_url`, `slug_from_url`, and catching `GitError`): this wins. It covers every read the doctor makes. It also adds a timeout, says when the remote is absent instead of returning an empty string, and reports a detached HEAD. The doctor would then report "not a git repository" or "no origin" for those cases rather than nothing or a misleading message.
- **Keep the private helpers but harden them** (check the return code, add a timeout): this loses. It still leaves two copies of the same git-reading logic to keep in step, and the next tool would copy the pattern a third time.
- **Don't build it:** this loses. Nothing else tells you when a task's worktree has been deleted, moved to another branch, or re-cloned from another repository.

**What will change next, and what it costs:**
- A non-GitHub or nested remote (for example a GitLab subgroup) needs a different way of turning a URL into `owner/name`. With the private copy, that fix has to go in two places, and until it does the doctor and the other tools disagree about whether two remotes match.
- A timeout or retry policy for git calls gets set once in `run_git`, but the doctor would not pick it up.

Both are cheap only if the doctor goes through the shared module.

**Findings:**
- **Blocking:** `_git` is a second way into git, and it treats empty output as an answer.
- **Attention:** the URL-to-`owner/name` rule is now kept in two places that differ.

Handoff to adversarial: `doctor_worktrees.py:27`. One malformed `.task-id` makes `json.loads` raise, which aborts the whole doctor run.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the check is right, but it bypasses the tools' one git module, so empty git output becomes wrong verdicts and the slug rule now has two owners"},
 "findings": [
  {"label": "blocking", "title": "Private _git helper bypasses lib/git.py and reads empty output as an answer", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 11, "evidence": ".agent/tools/lib/git.py:1", "verified": true,
   "validation": "lib/git.py's docstring says it is 'The one door to git for the Python tools' and that 'empty output is never read as an answer'. Its run_git uses check=True and a timeout; the new _git uses check=False, has no timeout, and returns stdout either way.",
   "excerpt": "\"\"\"The one door to git for the Python tools (excerpt). Every helper raises `GitError` when git cannot answer;\nempty output is never read as an answer.\"\"\"",
   "comment": "Take a task whose recorded worktree is a directory that is no longer a git repository. git fails, `_git` returns \"\", and the doctor prints \"<task>: <tree> is on , not main\" instead of saying the directory is not a repository. Take a worktree with no origin and a `.task-id` with no `repo_remote_url`: both sides become \"\", so the comparison passes and the task gets no warning. A git call that hangs (a lock, or a network filesystem) hangs `crew doctor`, because there is no timeout. lib/git.py already handles all three cases.",
   "fix": "Import from lib/git.py: use current_branch(tree) and remote_url(tree), catch GitError and report it as a WARN row (not a repository, or detached HEAD), and report a None remote as 'no origin'. Delete _git.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "_slug duplicates lib/git.py slug_from_url, so the rule has two owners", "kind": "other", "confidence": 5,
   "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 17, "evidence": ".agent/tools/lib/git.py:41", "verified": true,
   "validation": "slug_from_url strips whitespace, returns None for an empty URL and for a URL with no '/', and is the shared owner. _slug skips the strip and returns '' or the bare string in those cases.",
   "excerpt": "def slug_from_url(url: str | None) -> str | None:\n    \"\"\"`owner/name` of a GitHub remote URL (ssh or https), or None.\"\"\"",
   "comment": "Suppose repo_remote_url was saved with a trailing newline. slug_from_url strips it and gives 'o/r', but _slug does not strip, so the doctor sees 'r\\n' and reports a mismatch the other tools would not. Any future change to how remotes are parsed (for example, GitLab subgroups) has to go into both copies, and until both change, the doctor and the other tools disagree about whether a worktree belongs to its task.",
   "fix": "Delete _slug and compare slug_from_url(remote_url(tree)) with slug_from_url(meta.get('repo_remote_url')). When either side is None, report a warning instead of treating the two as equal.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```