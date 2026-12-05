Read beyond the package: none (the working tree holds only `.agent/tools/task/task_ship.py`. `pr_url`, `recorded_steps`, `done_holds` and the other step helpers are not in the excerpt or the tree.)

Approach: endorse — Recording each step and checking it again on a re-run fits an idempotent `ship`. But the `pr` step's check only asks whether a URL was recorded, not whether that PR still exists and is open. A re-run can therefore count a closed PR as shipped.

Skipped attack groups: Prompt text, because the change has no prompt files.

## Findings

**[blocking] A closed PR still passes the `pr` re-check, so a re-run marks the task DONE** (`.agent/tools/task/task_ship.py:32`)
`STEP_HOLDS["pr"]` is `lambda _, value: bool(value)`. Any recorded `SHIP: pr <url>` counts as "already done" for good.

Scenario:
1. `ship` opens PR #12 and records `SHIP: pr https://…/pull/12`.
2. The run stops at `done`, or a reviewer later closes #12 (for example because the branch had to be redone).
3. The owner fixes the cause and runs `ship` again.

`push` re-runs and pushes. Then `pr` prints `ship: pr already done (https://…/pull/12)` without checking anything, and `done` marks the task DONE. The task now points at a closed PR, no open PR exists for the work, and the output reports success.

This breaks the contract that a re-run "re-check[s] the earlier ones". Every other step re-checks real state: `push_holds` reads the remote ref, for example. Only `pr` trusts its log entry.

Fix: make the `pr` check query `gh pr view <url> --json state` and hold only when the state is `OPEN`. When the PR is closed, fall through to `open_pr`, which already looks for an open PR before creating one.

**[attention] The PR lookup and PR creation use different head names** (`.agent/tools/task/task_ship.py:8`)
- The lookup filters with `--head ship.branch`.
- Creation uses `--head ship.head_ref`.

When `ship.target` is an upstream repo and `head_ref` is `fork-owner:branch`, `gh pr list --head <branch>` matches on the branch name alone. Another contributor's open PR from a branch with the same name (say `fix-login`) is returned as "already open". `ship` then records and reports someone else's PR as this task's.

Fix: look up with the same head that `create` uses. Alternatively, ask for `headRepositoryOwner` in `--json` and filter on it.

**[attention] A failed `gh pr list` is silently treated as "no PR open"** (`.agent/tools/task/task_ship.py:10`)
`existing = pr_url(listed.stdout) if listed.returncode == 0 else ""` turns an auth, network or rate-limit failure into "nothing exists" and goes straight to `gh pr create`. If a PR is already open, `create` fails with gh's "a pull request for branch … already exists" message, and the operator never sees the real cause (the failed list).

Fix: raise `Stop` with `listed.stderr` when `returncode` is non-zero, as the create path already does.

**[needs more info] `push_holds` checks a remote-tracking ref that may be stale** (`.agent/tools/task/task_ship.py:23-27`)
`refs/remotes/origin/<branch>` is only as fresh as the last fetch. If someone force-pushes or deletes the remote branch after `ship` pushed, the step still reads as held, and `pr` works against a branch that is gone. Does `merge` (whose code isn't in the excerpt) fetch `origin` before `push_holds` runs? If it does not, the check can report a push that no longer exists.

## Assessment
Request changes. The step-by-step resume design is right, but the `pr` step skips the re-check the command promises, so a re-run after a PR is closed ships the task as DONE.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the resume design is right, but the pr step's hold check only tests that a URL was recorded, so a re-run after the PR was closed marks the task DONE against a closed PR"},
 "findings": [
  {"label": "blocking", "title": "pr step holds on any recorded URL, so a closed PR counts as shipped", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/task/task_ship.py", "line": 32, "evidence": ".agent/tools/task/task_ship.py:32", "verified": true,
   "validation": "STEP_HOLDS maps \"pr\" to `lambda _, value: bool(value)`; no gh call checks the PR's state, unlike push_holds which reads the remote ref",
   "excerpt": "STEP_HOLDS = {\"stage\": stage_holds, \"commit\": commit_holds, \"merge\": merge_holds, \"test\": test_holds,\n              \"push\": push_holds, \"pr\": lambda _, value: bool(value), \"done\": done_holds}",
   "comment": "ship opens PR #12 and records `SHIP: pr <url>`; the PR is then closed (or the run stopped before done); the owner re-runs ship. The pr step prints `ship: pr already done (<url>)` without asking GitHub, and done marks the task DONE pointing at a closed PR with no open PR for the work. This breaks the promise that a re-run re-checks earlier steps.",
   "fix": "Hold only when `gh pr view <url> --json state` reports OPEN; otherwise fall through to open_pr, which already looks for an open PR before creating one.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "PR lookup filters by branch while create uses head_ref, so a fork PR with the same branch name is adopted", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/task/task_ship.py", "line": 8, "evidence": ".agent/tools/task/task_ship.py:8", "verified": true,
   "validation": "list uses `--head\", ship.branch`; create uses `--head\", ship.head_ref`",
   "excerpt": "listed = gh(\"pr\", \"list\", \"--repo\", ship.target, \"--head\", ship.branch, \"--state\", \"open\", \"--json\", \"url\",",
   "comment": "With target an upstream repo and head_ref `owner:fix-login`, `gh pr list --head fix-login` matches another contributor's open PR from their own fix-login branch; ship prints `a PR is already open` and records someone else's PR as this task's.",
   "fix": "Look up with the same head as create, or request headRepositoryOwner and filter on it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "a failing gh pr list is treated as 'no PR open'", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/task/task_ship.py", "line": 10, "evidence": ".agent/tools/task/task_ship.py:10", "verified": true,
   "validation": "non-zero returncode yields existing = \"\" and proceeds to gh pr create",
   "excerpt": "existing = pr_url(listed.stdout) if listed.returncode == 0 else \"\"",
   "comment": "When gh pr list fails on auth, network or rate limit while a PR is already open, ship goes on to gh pr create, which fails with 'a pull request for branch ... already exists'. The operator sees that message instead of the real cause, the failed list.",
   "fix": "Raise Stop with listed.stderr when listed.returncode is non-zero.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "push_holds reads a remote-tracking ref that may be stale", "kind": "reliability", "confidence": 2,
   "file": ".agent/tools/task/task_ship.py", "line": 25, "evidence": ".agent/tools/task/task_ship.py:25", "verified": true,
   "validation": "compares refs/remotes/origin/<branch> to HEAD with no fetch in the excerpt",
   "excerpt": "return rev_parse(ship.tree, f\"refs/remotes/origin/{ship.branch}\") == head_sha(ship.tree)",
   "comment": "Does an earlier step (merge) fetch origin before push_holds runs? If not, a remote branch deleted or force-pushed after the last ship still reads as pushed, and the pr step works against a branch that no longer exists.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```