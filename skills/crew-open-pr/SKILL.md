---
name: crew-open-pr
description: "Only when the message starts with 'crew open pr': write the PR description, then after approval ship the task (commit, push, draft PR, DONE) with the crew_task_ship tool."
---

**Workflow**: build | **Stage**: open-pr

# Open Pull Request

## When Invoked

### Step 1: Gather context

**Check for an existing PR first:** `crew_pr_read(kind="view", root, fields="number,state,url")`. An error
is the ordinary case (no PR for this branch yet); any other failure looks the same, which is why the
ship step below still reports what GitHub says. When it returns a PR, the PR was opened another way
(by hand, or by an earlier run that stopped): run [Session Capture](#session-capture) with its URL, so
the task records it and is marked done now, then stop and report:

> "A PR already exists for this branch: #N (STATE): URL. Run `crew resolve PR` to address review
> comments, or push new commits directly."

Then gather, in one batch: `crew_repo_facts(root, field="branch")`,
`crew_task_context(root, artifacts="spec,review", max_chars=6000)` (its `task_dir` is `TASK_DIR`,
empty with no task), `crew_repo_facts(root, field="origin_repo")` and `crew_repo_facts(root,
remote="upstream", field="repo")`. Do not read the repository through `gh` here: the repo facts answer both remotes
locally.

**Target upstream first.** With an upstream repo, `origin` is a fork and the PR targets `upstream`;
only with no `upstream` remote does it target `origin`. `TARGET_REPO` is that repo, and `BASE` is
`crew_repo_facts(root, network=true, remote=<"upstream" or "origin">, field="default_branch")`.

**Stack gate.** `BASE` is the default branch unless SPEC.md's `base:` names a parent branch; do not
ask whether the branch stacks. A base that fully matches (whole branch name) a `landing_bases` pattern
from the repo's `AGENTS.md` (release branches such as `9.x`) is a normal base: no stack message, no
question, and say "Base is X (landing base)" once. With no `landing_bases` the default branch only is
normal. For any other base, print exactly this one line and ask once:

> Base is X, not <default>. Merging this lands the change in X only. Merge order: #a -> #b -> <default>. Reply `stack` to open it or `<default>` to retarget.

`stack` keeps the named base; `<default>` retargets to the default branch. List in the merge order
only PRs that exist (look them up); with none, omit the clause. An autonomous run stops with that
line at the top of the final message and opens nothing, after
`crew_task_transition(move="block", task_dir=TASK_DIR, reason="<reason>")`. With an `upstream` remote,
<!-- crew-lint: allow-shell-read: no crew_* verb checks a branch on a remote -->
a non-default base must exist there: check with `gh api "repos/$TARGET_REPO/branches/$BASE" --silent`;
if it does not, the PR cannot target upstream. Say so, and switch to `origin` only after the user
confirms.

Read these sources (in order of priority):

1. **SPEC.md**: goal, context, and **Acceptance criteria**, distilled into **reviewer-sized** "How to
   test" bullets (max 3–5). Read the frontmatter's `tests` layers only to mention automation.
2. **Commit log**: `git log $BASE..HEAD --oneline` for what was done.
3. **Full diff**: `git diff $BASE...HEAD --stat` for scope; `git diff $BASE...HEAD` for details if the
   stat is small enough (<30 files).

### Step 2: Generate the description

Use the template in [pr-template.md](./references/pr-template.md)

Enforce summary quality:
- Write `## Summary` as human prose, not a change-log dump.
- Lead with user-visible behavior and outcome; include implementation detail only if it clarifies
  risk/scope.
- Gate length to the change size (see the template): small changes get a sentence or two; only
  large, cross-cutting work warrants a second paragraph.
- Do not group the summary by layer with per-file rename lists.

### Step 3: Approve, then ship

Show the title, description, `BASE`, and `TARGET_REPO`, and wait for approval (Gate 2); nothing is
committed or pushed before it. A `BASE` that is neither the default branch nor a landing base passes
the Step 1 stack gate first. With a task that has a report, show the builder's unverified claims in
the confirmation: `crew_task_report(task_dir=TASK_DIR, action="claims", limit=5)` (the full list stays
in REPORT.md). Read the `post_pr` labels from the SPEC.md frontmatter returned by
`crew_task_context(root, task_dir=TASK_DIR, artifacts="criteria,spec")`. List them under
**Informational post-PR verification**. They do not block `DONE`. Do not suggest `phase=true` when
`post_pr` is a one-PR task's only remaining proof. The unchecked criteria that cite no open task id are yours (a scoped builder walks those
citing its tasks), never another phase's. For an unnamed branch, say its
phase criteria block done and ask whether to ship with `phase=true`, which records the PR and keeps
the task `IMPLEMENTING`. Mark criteria only when their named command, `rg`/`pytest` line, or file
inspection satisfies them; list that evidence beside open criteria.

For an already-`IMPLEMENTING` one-PR task blocked only by a CI-only checkbox, replace it with
equivalent `post_pr` labels, keep tests and review evidence, then ship normally. Do not use
`phase=true` for this conversion.

Title format: a conventional commit line (`type(scope): description`, 72 characters at most); it is
both the commit message and the PR title. If the repo uses a PR template, fill in its sections
rather than the default format. After approval, write the approved description to a file `BODY`
(`$TASK_DIR/artifacts/pr-body.md`; with no task, a temporary file) and call
`crew_task_ship(title, body_file=BODY, base=BASE, repo=TARGET_REPO, task_dir=TASK_DIR, root, attribution)`,
with `attribution` the commit attribution line your harness gives (omitted when it gives none) and no
`task_dir` with no task (it ships the branch of `root`, no `mark-done`). If `crew_task_context`
failed, stop and report instead.

`ship` is the one way a task is committed and its PR opened. It runs no tests, because verification
is `crew_task_verify`'s during implement and the PR's CI after. It runs in the task's recorded worktree and never asks: it stages tracked changes and untracked files
git does not ignore, commits (after the credential scan the commit hook runs), merges the base once,
pushes (never forced), opens or reuses the draft PR, and marks the task done. Each finished step is a
`SHIP` entry in PROGRESS.md for that branch. A program (one PR per phase) ships every phase but the
last with `phase=true`: the PR is recorded, the task stays `IMPLEMENTING`, and later phases' boxes
may stay open. The last phase ships without it.

- **Success** returns `shipped`, the PR URL and the steps; keep the URL and the steps for Step 4.
- **A `failed` error** names the step it stopped at: a risky file or a credential, a merge conflict,
  a push or `gh` failure, or a `mark-done` refusal. Show it in full. Once the cause is fixed (a fix
  is a new commit, never an amend), call it again: it re-checks the finished steps and resumes, and
  a merge already in HEAD is not repeated.
- **A `refused` error** means nothing ran: the task is not `IMPLEMENTING`, its worktree is missing, on
  another branch or repository, `root` is not that worktree, no finished review fits it
  (re-run crew review), `mark-done` would refuse it, or `BASE` or `TARGET_REPO` differ from
  ship's own resolution (the spec's `base:`, else the default branch of the remote whose repository
  is `TARGET_REPO`). Report the error; do not retry with other values unless the user approves them.
  With no task, a refusal that offers `unreviewed=<reason>` says why no finished review covers the
  branch; one that names the base merge came after the commit and merge, before the push. Ask the
  owner to choose: the remedy it names (run or finish `crew review`, ship with the task it names, or
  `git add -N` a held-back file), then `crew open pr` again; or ship with `unreviewed=<reason>`.
  Pass only a reason the owner gives, never one you write: the PR body states it, so shipping
  without a review stays the owner's visible choice.

PRs are always opened as drafts; the user marks them ready. Do not publish review comments, inline
findings, or review summaries before `ship` has pushed.

### Step 4: Report back

Show the PR URL and a one-line summary. When ship's first step starts `review ` or `shipped without
a review`, repeat it: it names the review ship checked, or the owner's reason to ship without one.

## Session Capture

For a PR that already existed (Step 1), record it and mark the task `DONE`: a task is done once a PR
for it is open. With a task, `crew_task_transition(move="done", task_dir=TASK_DIR, pr_url=<the URL>, root=<the
implementation checkout, when the task records no worktree>)`
adds the URL to the task's PR list and refuses unless the spec is `IMPLEMENTING`, every criterion is
checked, and a review's `Reviewed at:` commit is an ancestor of HEAD. Show a refusal's error with its
reason and the PR URL, and say the task is not marked done.

**Closing confirmation.** Last, ask the one journal and memory question of the workflow per
[closing confirmation](references/closing-confirmation.md); it is the build workflow's only place
either is asked (the respond workflow's is `crew resolve PR`'s `+ journal`).

## Rules

- **Derive, don't invent.** The summary comes from SPEC.md and commits, not from re-reading the
  code.
- **Narrative over inventory.** Explain behavior and intent in prose; avoid laundry lists of renamed
  files/fields/steps.
- **Ask before creating.** Show the title + description and wait for "looks good", the same pattern
  as crew-commit.
- **Open as a draft.** The user marks it ready.

## Plain-language gates

Use plain language, without compressed summaries, before:

- Shipping: show the full PR title, description, branch, base branch, and target repo; it pushes and
  opens a PR, which is public and triggers CI immediately
- Any fork workflow where the target repo differs from origin: call out the fork explicitly to avoid
  misfiling the PR

Continue after the PR URL is returned. The build workflow is complete at that point; review comments
arrive on the PR.

> Next: <the `next` of `crew_task_ship`>
