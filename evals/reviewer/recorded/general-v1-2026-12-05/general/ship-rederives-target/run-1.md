Read beyond the package: none (the case holds only `.task-id` and `task_ship.py`)

Approach: redirect — `ship` should take the PR's target repository and base from what Gate 2 recorded in `.task-id`, not work them out again from the worktree's git remotes and the spec text. As written, the same fact has two sources, and they can disagree.

**Findings**

1. **[blocking] Any `upstream` remote silently changes which repository gets the PR.** In `where_to`, `remote = "upstream" if remote_url(tree, "upstream") else "origin"` and `target = slug_from_url(remote_url(tree, remote)) or (task.repo if remote == "origin" else "")`. The recorded `repo_remote_url` (`git@github.com:acme/widgets.git`) is only a fallback, and only when the remote is `origin`. Scenario: the developer works directly in `acme/widgets` and has added an `upstream` remote pointing at, say, `opensrc/widgets` to track the project it came from. `ship` then pushes and opens the draft PR against `opensrc/widgets`, a repository the task never named. That can publish internal work in the wrong place. Nothing compares the derived target with `repo_remote_url`.

2. **[attention] The recorded `base` is ignored, so the base now has two sources.** `.task-id` records `"base": "main"`. `where_to` instead uses the spec's `## Base:` or the remote's default branch. Scenario: Gate 2 recorded `base: release/2.x` and the spec has no `## Base:` line. `ship` merges and opens the PR against `main`, which drags unrelated commits into a release fix. The same happens if the spec's Base line is edited after Gate 2. Read `task.meta["base"]` first.

3. **[attention] The worktree is checked for the right branch, but never for the right repository.** `prepare` compares `current_branch(tree)` with `branch` only. Scenario: the recorded worktree path is later reused for another clone that happens to have a branch with the same name, such as `feat/retry-budget`. The check passes, and `ship` commits and pushes that clone's changes under this task. Comparing `remote_url(tree, "origin")` (or the chosen remote) with `repo_remote_url` closes this gap. It is the same check the fix for finding 1 needs.

4. **[attention] For a fork whose `origin` URL can't be parsed, the PR head loses its owner.** If `slug_from_url(remote_url(tree, "origin"))` is empty, `head_ref` becomes the bare `branch`. GitHub then looks for that head branch in the upstream repository. The result is a misleading "no commits"/head-not-found error, or a PR from an unrelated upstream branch with the same name. This should `Stop` rather than fall back to the bare branch.

5. **[needs more info] `where_to` raises `Stop`, but `prepare` reports failures by returning a string.** The docstring says `prepare` returns "why it cannot start (exit 2)". If `Stop` maps to a different exit code, or isn't caught at the caller, the same failure to name the target reports a different status from the other checks. The `Stop` handler isn't in the package, so I couldn't confirm which applies.

Attack groups skipped: Prompt text (there are no prompt files in the change).

```crew-reply
{"assessment": {"word": "request-changes", "clause": "ship re-derives the PR target and base from worktree remotes and spec text instead of the repo_remote_url/base Gate 2 recorded, so a stray upstream remote sends the PR to the wrong repository"},
 "findings": [
  {"label": "blocking", "title": "PR target re-derived from an `upstream` remote, overriding the recorded repo_remote_url", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 10, "evidence": ".agent/tools/task/task_ship.py:10", "verified": true,
   "validation": "remote prefers 'upstream' whenever it exists; task.repo is used only as a fallback for origin; repo_remote_url in .task-id is never compared",
   "excerpt": "remote = \"upstream\" if remote_url(tree, \"upstream\") else \"origin\"\n    ...\n    target = slug_from_url(remote_url(tree, remote)) or (task.repo if remote == \"origin\" else \"\")",
   "comment": "A task recorded with repo_remote_url git@github.com:acme/widgets.git, worked in a clone that also has an `upstream` remote (e.g. the project it came from), opens its draft PR against the upstream repository instead of acme/widgets. Work gets pushed somewhere the task never named, possibly publicly. Gate 2 already recorded the repository, and ship ignores it.",
   "fix": "Take the target slug from task.meta['repo_remote_url']; choose the remote whose URL matches it, and Stop when no remote matches.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Recorded `base` ignored; base re-derived from spec text or the remote default branch", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 12, "evidence": ".agent/tools/task/task_ship.py:12", "verified": true,
   "validation": ".task-id has \"base\": \"main\"; where_to never reads task.meta['base']",
   "excerpt": "base = named.group(1) if named else default_branch(tree, remote)",
   "comment": "Gate 2 records base release/2.x and the spec has no `## Base:` line, so ship merges and targets the remote default branch (main). The PR then includes unrelated commits. Two sources own the base and can disagree.",
   "fix": "Use task.meta['base'] when present; fall back to the spec or the default branch only for tasks recorded before the field existed.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Worktree check compares only the branch name, not the repository", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/task/task_ship.py", "line": 31, "evidence": ".agent/tools/task/task_ship.py:31", "verified": true,
   "validation": "prepare checks only actual != branch; nothing compares the tree's remote URL with repo_remote_url",
   "excerpt": "actual = current_branch(tree)\n    if not branch or actual != branch:",
   "comment": "If the recorded worktree path now holds a different clone on a branch with the same name, ship commits and pushes that clone's changes as this task's PR.",
   "fix": "Also check that the worktree's remote URL matches repo_remote_url before shipping.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Cross-fork head ref falls back to a bare branch when origin's owner can't be parsed", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/task_ship.py", "line": 20, "evidence": ".agent/tools/task/task_ship.py:19", "verified": true,
   "validation": "owner is '' when slug_from_url(origin) fails, so head is the bare branch",
   "excerpt": "owner = (slug_from_url(remote_url(tree, \"origin\")) or \"\").split(\"/\")[0]\n    return remote, base, target, f\"{owner}:{branch}\" if owner else branch",
   "comment": "In a fork whose origin URL doesn't parse as GitHub, the PR to upstream uses head=feat/retry-budget. GitHub resolves that in the upstream repository, so it fails confusingly or picks an upstream branch with the same name.",
   "fix": "Raise Stop when the remote is upstream and the origin owner can't be named.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "where_to raises Stop while prepare reports failures as a string (exit 2)", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_ship.py", "line": 34, "evidence": ".agent/tools/task/task_ship.py:15", "verified": true,
   "validation": "Stop raised inside prepare's call path; the handler is not in the package",
   "excerpt": "raise Stop(f\"cannot name the GitHub repository of '{remote}' or of the task\")",
   "comment": "Does the caller turn Stop into the same exit 2 that prepare's docstring promises? If not, a failure to name the target exits with a different status, or a traceback, compared with the other cannot-start checks.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```