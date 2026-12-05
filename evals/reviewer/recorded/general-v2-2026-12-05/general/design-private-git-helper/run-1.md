Read beyond the package: none (`.agent/tools/lib/git.py` is part of the package; Glob shows only the two files, so there are no tests here to read)

# Review: new `crew doctor` worktree check (`doctor_worktrees.py`)

The goal is sound: warn when a task's recorded worktree is missing, on the wrong branch, or cloned from a different repository. But the module adds its own private git access and slug parser. The tools already have one entry point to git for that job, `.agent/tools/lib/git.py`, which says: "The one door to git for the Python tools… Every helper raises `GitError` when git cannot answer; empty output is never read as an answer." The new `_git` breaks that rule on purpose (`check=False`, returns stdout whatever happened), and the false and confusing WARN rows below all come from that.

Approach: redirect — build the check on `lib/git.py`'s `current_branch`, `remote_url` and `slug_from_url`, and handle `GitError` as its own doctor row, rather than adding a private `_git` and `_slug` that treat a failed git call as an answer.

Alternatives I weighed:
- **Use what exists:** the shared module already has every primitive this check needs. The only thing it lacks is the doctor loop itself, which is why the module should exist but be smaller.
- **Keep a private helper but add `check=True`:** this still copies `run_git`'s error and timeout handling and still has two slug parsers.

Halfway runs: the check is read-only, so stopping halfway and running it again is safe.

Skipped: the prompt-text attack group (the change has no prompt files).

## Findings

**1. [blocking] `_git` copies `lib/git.run_git` and reports a git failure as an answer** (`doctor_worktrees.py:11-14`)
- **What happens:** the recorded worktree directory still exists but is no longer a git checkout. For example, `git worktree prune` ran, or the `.git` file points at a deleted gitdir.
- **Result:** `rev-parse` fails, and `_git` returns `""`. Doctor prints `"<task>: /path is on , not feat-x"`, and then a second row, `"has origin (none)"`. Neither row says "this is not a git repository," so the operator chases a branch problem that doesn't exist.
- **Also:** there is no timeout (the shared module uses `LOCAL_TIMEOUT = 10`), so one git call that hangs on a lock hangs all of `crew doctor`.

**2. [blocking] A detached HEAD is reported as a branch named `HEAD`** (`doctor_worktrees.py:34-36`)
- **What happens:** a worktree is left at a detached HEAD, for example mid-rebase or after `git checkout <sha>`.
- **Result:** `rev-parse --abbrev-ref HEAD` returns `"HEAD"`, so the row reads `"is on HEAD, not feat-x"`, as if a branch called HEAD were checked out.
- **Existing answer:** `lib/git.current_branch` already treats this case as `GitError("detached HEAD")`, so this module and the shared module now disagree about what a detached HEAD means.

**3. [attention] Missing metadata fields give empty-equals-empty matches or nonsense rows** (`doctor_worktrees.py:37-39`)
- **Missing `repo_remote_url`, no origin:** `_slug("") == _slug("")` holds, so the remote check passes silently when it should flag that nothing is known.
- **Missing `repo_remote_url`, origin present:** doctor warns "not the task's repository" without saying the task never recorded one.
- **Missing `branch`:** doctor prints `"not None"`.
- **Root cause:** `lib/git.slug_from_url` returns `None` for empty input, so a guard is natural there. The private `_slug` returns `""`, which hides the case.

**4. [attention] `_slug` duplicates `lib/git.slug_from_url`** (`doctor_worktrees.py:17-20`)
- **Duplicate of:** `.agent/tools/lib/git.py:41-47`.
- **How the copies already differ:** `_slug` returns `""` where the shared one returns `None` (empty input, or a URL with no `/`), and `_slug` does not `strip()`.
- **Cost:** the slug rule now has two owners. If ssh-alias handling or GitLab subgroups are added to one, the other will start reporting matching repositories as mismatched.

**5. [attention] One unreadable `.task-id` crashes the whole doctor run** (`doctor_worktrees.py:26`)
- **What happens:** one task directory holds a truncated or half-written `.task-id`.
- **Result:** `json.loads` raises `JSONDecodeError`, so `crew doctor` exits with a traceback. Every other task's check and every later doctor check is lost.
- **Fix:** catch the error and add a WARN row naming the unreadable file. Diagnosing a broken state like this is what a doctor command exists for.

**6. [attention] No tests for the new check**
- **Searched:** Glob of the working directory finds only these two files, and the package contains no tests.
- **Risk:** a version that never compares branches, or that treats empty output as a match (finding 3), would pass review unnoticed.
- **Cases to cover:** missing directory, wrong branch, detached HEAD, a directory that is not a repository, a different origin, and the same repository written once as ssh and once as https.

## Assessment

Request changes. The check addresses the right problem, but the new private git helper reads failed git calls as answers, so doctor prints false or confusing WARN rows. It should be rebuilt on the shared `lib/git.py` helpers.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the check targets the right problem but bypasses lib/git.py, the tools' one door to git, with a private _git that reads failed git calls as answers and so produces false or confusing doctor rows"},
 "findings": [
  {"label": "blocking", "title": "Private _git duplicates lib/git.run_git and turns git failures into empty answers", "kind": "correctness", "confidence": 5, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 13, "evidence": ".agent/tools/lib/git.py:15-19", "verified": true, "validation": "_git uses check=False and no timeout and returns stdout; lib/git.run_git uses check=True, timeout=LOCAL_TIMEOUT and raises GitError, and its docstring says empty output is never read as an answer", "excerpt": "result = subprocess.run([\"git\", \"-C\", str(tree), *args], capture_output=True, text=True, check=False)\nreturn result.stdout.strip()", "comment": "When a task's recorded worktree directory exists but is no longer a git checkout (after `git worktree prune`, or a .git file pointing at a deleted gitdir), rev-parse fails, _git returns \"\", and doctor prints \"<task>: /path is on , not feat-x\" plus \"has origin (none)\". Neither row says the directory is not a repository. With no timeout, one git call stuck on a lock also hangs all of `crew doctor`. This also starts a second way to reach git beside lib/git.py, which calls itself the one door to git for the Python tools.", "fix": "Drop _git; call lib.git.current_branch and lib.git.remote_url, catch GitError, and emit a WARN row saying git could not read the worktree, with the error text.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Detached HEAD is reported as being on a branch named HEAD", "kind": "correctness", "confidence": 5, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 34, "evidence": ".agent/tools/lib/git.py:26-31", "verified": true, "validation": "rev-parse --abbrev-ref HEAD returns the literal \"HEAD\" when detached; lib/git.current_branch raises GitError for that case, and this module does not", "excerpt": "branch = output(root, [\"rev-parse\", \"--abbrev-ref\", \"HEAD\"])\nif branch == \"HEAD\":\n    raise GitError(f\"{root}: detached HEAD\")", "comment": "A worktree left at a detached HEAD (mid-rebase, or after checking out a sha) produces \"<task>: /path is on HEAD, not feat-x\", which tells the operator a branch called HEAD is checked out. The shared helper already treats a detached HEAD as its own condition, so the two modules now disagree about it.", "fix": "Use current_branch and report a detached HEAD as its own WARN row.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Missing repo_remote_url or branch in the task metadata gives empty-equals-empty matches or 'not None' rows", "kind": "correctness", "confidence": 4, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 38, "evidence": ".agent/tools/maintenance/doctor_worktrees.py:35-39", "verified": true, "validation": "_slug(\"\") returns \"\", so a missing repo_remote_url compared with a missing origin is equal; meta.get('branch') is None when absent", "excerpt": "if _slug(origin) != _slug(meta.get(\"repo_remote_url\", \"\")):", "comment": "A .task-id without repo_remote_url, checked against a worktree with no origin, passes silently because \"\" == \"\". The same .task-id against a worktree that has an origin is reported as \"not the task's repository\" although the task never recorded one. A .task-id without branch prints \"is on main, not None\".", "fix": "When the metadata lacks branch or repo_remote_url, emit a row saying the task does not record it instead of comparing; slug_from_url returning None makes that guard natural.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "_slug duplicates lib/git.slug_from_url and already differs from it", "kind": "other", "confidence": 5, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 17, "evidence": ".agent/tools/lib/git.py:41-47", "verified": true, "validation": "slug_from_url does the same rstrip/removesuffix/split, plus strip() and returning None for empty or single-part input; _slug returns \"\" instead and does not strip", "excerpt": "tail = url.strip().rstrip(\"/\").removesuffix(\".git\")\nparts = tail.replace(\":\", \"/\").split(\"/\")\nreturn \"/\".join(parts[-2:]) if len(parts) >= 2 else None", "comment": "The owner/name rule now has two owners. When one is changed (an ssh host alias, GitLab subgroups), doctor and the other tools will disagree about whether a remote is the task's repository, and doctor will start reporting matching repositories as mismatched.", "fix": "Import slug_from_url from lib/git.py and delete _slug.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "One unreadable .task-id crashes the whole doctor run", "kind": "reliability", "confidence": 4, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 26, "evidence": ".agent/tools/maintenance/doctor_worktrees.py:26", "verified": true, "validation": "json.loads(meta_path.read_text()) has no try/except", "excerpt": "meta = json.loads(meta_path.read_text())", "comment": "When one task directory holds a truncated or half-written .task-id, json.loads raises JSONDecodeError and `crew doctor` exits with a traceback. Every other task's check and every later doctor check is lost, at the moment the operator most needs a diagnosis.", "fix": "Catch OSError and JSONDecodeError, and append a WARN row naming the unreadable .task-id.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the new worktree check", "kind": "testing", "confidence": 3, "file": ".agent/tools/maintenance/doctor_worktrees.py", "line": 23, "evidence": ".agent/tools/maintenance/doctor_worktrees.py:23", "verified": true, "validation": "Glob of the working directory finds only lib/git.py and this module; the package contains no tests", "excerpt": "def check_worktrees(tasks: Path = TASKS) -> list[tuple[str, str]]:", "comment": "No test covers the new check, so a version that never compares branches, or that treats an empty git output as a match (the not-a-repository and missing-metadata cases above), would pass review unnoticed.", "fix": "Add tests with a temporary tasks dir and real git repos: missing dir, wrong branch, detached HEAD, a directory that is not a repository, a different origin, and the same repository written once as ssh and once as https.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```