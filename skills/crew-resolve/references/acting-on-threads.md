# Acting on approved threads

Step 3 detail, run inline by the main session, never by the read-only analysis subagent. Loaded after
the user answers the approval question; nothing here runs before that.

## The order is fixed

A reply says the fix is in the branch, and a thread resolved before the push sends the reviewer to a
branch that does not carry it. So:

1. Apply each approved edit and verify it.
2. Commit, then push — only under Step 2's option 1, or option 3 with edits chosen.
3. Reply on each approved thread.
4. Resolve it, or leave it open per its verdict.

A run stopped before the commit posts nothing: no reply, no resolution, and the handoff names the
commit as what is still owed. Skipping ahead is not a shortcut — a reply with no commit behind it is
exactly the false claim this order exists to prevent.

## Code changes

For each approved edit: apply it, then verify it before any reply claims it is fixed. Verification
uses the repository's own commands — take them from project guidance, never from a convention of the
repo you last worked in.

1. **Scope check** — `git status --porcelain` must list exactly the approved paths and nothing else. A
   path-scoped `git diff` cannot show an extra file at all, and an untracked one never appears in a
   diff: this check, not a diff, is what catches a leftover probe or an unrequested edit. A stray path
   is reverted or raised with the user, never described as part of the fix. Then confirm
   `git diff --cached --name-status` matches the approved set before the commit, so an unintended
   file cannot ride along on the `git add`.
2. **Tests** — run the narrowest test file covering each edited path. Report the command and its
   result; `no test covers <path>` is a complete answer, not a failed gate, because a review fix has
   no acceptance criteria to derive a suite from. A test that fails is reported, never made to pass by
   moving its expected value — that is the overfitting case Step 4 refuses.
3. **Lint** — the repository's lint command on the edited files.
4. **Type-check** — scoped to the affected package. When `node_modules` is a symlink, run
   `tsc --noEmit -p <nearest tsconfig>` (an emitting build writes through the link), and record it as
   skipped with that reason only when the repo has no no-emit form.

Three failed attempts at one step stop the edit: revert what was applied (`git checkout -- <file>`, or
re-apply the clean hunk), report the failure, and leave the thread open, since resolving it tells the
reviewer "handled" about work the checks contradict. Reverting matters beyond this run: an edit left in
the tree is read by the next run's Already-Addressed check as the fix. The reply says what was verified
and what was not; a check skipped without a named reason reads as a check that passed.

Read the thread and the file's diff together before replying. The edit answers that thread and
nothing beyond it; anything else it fixed goes to the user as a separate observation, not into the
reply as part of the fix.

## Commit and push

One commit for the approved edits, in the PR's worktree (the path the plan opens with). `git add` only the files those edits touched.
The message follows `crew commit`'s format — `type(scope): imperative description`, one line, 72
characters at most — and names what the review asked for when that fits.

```bash
git add <approved files> && git commit -m "<type(scope): description>" && git push -u origin HEAD
```

Chain all three: `&&` between add and commit alone leaves the push to run after a rejected commit, and
the sha recorded next would be the previous tip. When any stage fails, stop — do not record a sha, do
not reply, and report which stage failed. Record the short sha only from a successful commit
(`crew_repo_facts(root=<the worktree>, field="head_short")`) and check it equals the commit you just
made, because every reply quotes it.

`-u origin HEAD` on a branch with no upstream yet; plain `git push` once it tracks one. A rejected push
is reported, never forced: a non-fast-forward means another commit reached the branch, and `--force`
would discard it.

## Thread comments

Every reply follows the `voice` skill: `Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`
alike. A reply is public text under Carlos's name going to a reviewer, so the voice rules are part of
the deliverable rather than a style preference. If the skill is unavailable, stop and report it: post
nothing.

Two calls per thread, each `execute=true` because the user approved it (without it the tool only
returns the plan); `thread_id`, `comment_id` and `run` come from the plan's block, `repo` and `pr`
from its opening lines. Passing `run` lands each end on this resolve's own run:

1. **Reply** with the draft the user approved: say what changed and why, name the check that backs it,
   or why it remains as-is. No verdict label. Put every code symbol, path, command, field, API, and
   identifier in inline backticks; leave prose unquoted:
   `crew_pr_thread(action="reply", repo, pr, thread_id, comment_id, body="Fixed in <short sha>: <what
   changed and why>.", run, execute=true)`.
2. **Resolve** the thread: `crew_pr_thread(action="resolve", repo, pr, thread_id, run, execute=true)`.

An `Ask` or `Decide` thread is never resolved: `Ask` gets its question as the reply, `Decide` gets the
decision named, and both stay open for the author. Edits the user excluded are not applied; threads
the user excluded are left open with no comment.

## Journal

The plan carries the journal draft; it is stored only when the Step 2 answer added `+ journal`, and
nothing is asked again here: `crew_mem_journal(title="PR review: <PR title>", body=<the approved
prose>, tags=[...], repo=<scope>)`. Without `+ journal`, or with no draft, report `journal: none`. A
`memory` error prints `warning: memory unavailable`, and the run continues.
