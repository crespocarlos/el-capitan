Read beyond the package: none. The package holds only `task_ship.py` and `.task-id`. `TaskState`, `Stop`, `remote_url`, `slug_from_url`, `default_branch`, `current_branch` and `SPEC_BASE` are not in it, so I could not read their callers, tests or definitions.

Approach: redirect — Gate 2 already records which repository and base the task belongs to, so `ship` should read those values from `.task-id` rather than work them out again from git remotes and the spec.

**Skipped attack groups:** Prompt text, because the change contains no prompt files.

## Findings

**[blocking] The PR target is worked out again from the remotes instead of taken from the recorded `repo_remote_url`** (`task_ship.py:10-13`)
`where_to` picks `"upstream" if remote_url(tree, "upstream") else "origin"`. It falls back to the task's own repository only when `origin` is chosen and its URL can't be parsed. Gate 2 recorded `"repo_remote_url": "git@github.com:acme/widgets.git"`.
- **Scenario:** the developer cloned `acme/widgets` as `origin` and also added an `upstream` remote, for example pointing at the project it was forked from or at a mirror. `ship` then opens the draft PR against that other repository, not `acme/widgets`. The new PR still reports success, just in the wrong place, and branch protection and CI for the task's real repository never run.
- **Design issue:** this gives the task's repository two owners, the recorded `.task-id` and whatever remotes the worktree happens to have, and they can disagree.
- **Fix:** take the target slug from `task.meta["repo_remote_url"]`. Use the remotes only to find which remote points at that repository, and decide fork or not by comparing it with `origin`.

**[blocking] The recorded `base` is ignored** (`task_ship.py:11-12`)
The base comes from the spec's `## Base:` heading or `default_branch(tree, remote)`. The `"base": "main"` that Gate 2 wrote is never read.
- **Scenario:** a task is recorded with `base: release/2.x` but its spec has no `## Base:` line. `ship` merges `main` (the remote's default branch) into the branch, re-runs the spec's tests against that merge, and opens the PR into `main`. That pulls unrelated commits into the task branch and targets the wrong line of development.
- A related case: when `upstream` is chosen, its default branch can differ from the branch the worktree was created from.
- **Fix:** use `task.meta["base"]` first. If the spec's `## Base:` is kept, refuse to ship when it disagrees with the recorded base.

**[attention] An unparseable `upstream` URL stops `ship` even though the task's repository is known** (`task_ship.py:13-15`)
`task.repo if remote == "origin" else ""` means that once an `upstream` remote exists, the task's recorded repository is never used as a fallback.
- **Scenario:** `upstream` is an HTTPS URL to a non-GitHub mirror, or any URL `slug_from_url` can't parse. `ship` then raises `cannot name the GitHub repository of 'upstream' or of the task`, even though `.task-id` names `acme/widgets`. The operator cannot ship without deleting a remote.
- This disappears if the first finding is fixed.

**[attention] A fork PR's head ref quietly drops the owner** (`task_ship.py:19-20`)
`owner = (slug_from_url(remote_url(tree, "origin")) or "").split("/")[0]` followed by `... if owner else branch`.
- **Scenario:** `upstream` is chosen but `origin` uses a URL form `slug_from_url` can't parse. The head ref becomes plain `feat/retry-budget`, which the PR command looks for in the upstream repository. The PR fails after the push has already happened, or attaches to a same-named branch in upstream.
- **Fix:** raise `Stop` when a fork's owner can't be named, instead of falling back to the bare branch name.

**[needs more info] `prepare` can fail in two different ways**
The docstring says `prepare` returns "why it cannot start (exit 2)" as a string, but `where_to` raises `Stop` from inside it. If the caller maps `Stop` to a different exit code, or doesn't catch it before printing, the same kind of failure ("cannot start") would end differently depending on where it was found. The caller isn't in the package, so I could not check this.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "ship re-derives the PR's target repository and base from git remotes and the spec, ignoring the repo_remote_url and base Gate 2 recorded in .task-id, so it can open the PR against the wrong repository or base"},
 "findings": [
  {"label": "blocking", "title": "PR target repository re-derived from remotes instead of the recorded repo_remote_url", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 10, "evidence": ".agent/tools/task/task_ship.py:10", "verified": true,
   "validation": "where_to picks upstream whenever it exists and only uses task.repo as an origin-only fallback; .task-id records repo_remote_url git@github.com:acme/widgets.git",
   "excerpt": "remote = \"upstream\" if remote_url(tree, \"upstream\") else \"origin\"\n    named = SPEC_BASE.search(task.text)\n    base = named.group(1) if named else default_branch(tree, remote)",
   "comment": "A worktree of acme/widgets (origin) that also has an `upstream` remote, such as the repo it was forked from or a mirror, gets its draft PR opened against the upstream repository instead of the acme/widgets repository Gate 2 recorded. The repository the task belongs to now has two owners (.task-id and the worktree's remotes) that can disagree.",
   "fix": "Read the target slug from task.meta['repo_remote_url']. Use the remotes only to find the remote matching it and to decide fork or not.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Recorded base ignored; base taken from spec heading or the remote's default branch", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 12, "evidence": ".agent/tools/task/task_ship.py:12", "verified": true,
   "validation": ".task-id has \"base\": \"main\" but where_to never reads task.meta['base']",
   "excerpt": "base = named.group(1) if named else default_branch(tree, remote)",
   "comment": "A task recorded with base release/2.x whose spec has no `## Base:` line ships against the remote's default branch (main). ship merges main into the task branch, re-runs tests on that merge, and opens the PR into main.",
   "fix": "Use task.meta['base'] first. Refuse to ship when the spec's `## Base:` disagrees with it.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unparseable upstream URL stops ship even though the task's repository is recorded", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 13, "evidence": ".agent/tools/task/task_ship.py:13", "verified": true,
   "validation": "the task.repo fallback applies only when remote == 'origin'",
   "excerpt": "target = slug_from_url(remote_url(tree, remote)) or (task.repo if remote == \"origin\" else \"\")",
   "comment": "With an `upstream` remote whose URL slug_from_url cannot parse (a non-GitHub mirror, for example), ship raises \"cannot name the GitHub repository of 'upstream' or of the task\" even though .task-id names acme/widgets. The operator cannot ship without removing the remote.",
   "fix": "Resolve the target from the recorded repo_remote_url first.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Fork head ref falls back to a bare branch name when origin's owner cannot be parsed", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/task_ship.py", "line": 20, "evidence": ".agent/tools/task/task_ship.py:19-20", "verified": true,
   "validation": "owner is '' when slug_from_url(origin) fails, and head_ref becomes branch",
   "excerpt": "owner = (slug_from_url(remote_url(tree, \"origin\")) or \"\").split(\"/\")[0]\n    return remote, base, target, f\"{owner}:{branch}\" if owner else branch",
   "comment": "When upstream is chosen and origin's URL is unparseable, the head ref is plain `feat/retry-budget`. The PR command looks for it in the upstream repository, so PR creation fails after the push or attaches to a same-named upstream branch.",
   "fix": "Raise Stop when a fork's owner cannot be named.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "prepare reports failures both as a returned string (exit 2) and as a raised Stop", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_ship.py", "line": 33, "evidence": ".agent/tools/task/task_ship.py:33", "verified": true,
   "validation": "prepare's docstring promises a str for exit 2, but where_to raises Stop from inside it; the caller is not in the package",
   "excerpt": "remote, base, target, head_ref = where_to(task, tree)",
   "comment": "Does the caller map Stop to the same exit 2 as prepare's string result? If not, a 'cannot start' condition exits differently, or surfaces as a traceback, depending on which check found it.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```