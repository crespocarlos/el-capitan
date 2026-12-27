---
name: resolve-pr
description: "Use when the user asks to handle, answer or resolve the open review comments or failing CI checks on a pull request (by number or URL), or to follow up on one: a read-only analysis proposes verdicts, edits and replies, the owner approves, then the edits are applied, pushed and replied to."
---

# Resolve PR comments

Two parts, one initial approval gate: a background `pr-resolver` analysis returns the plan, then
this session acts. The approved commit, push, replies and resolves are one `review_close` call;
it holds edits past the light tier's size, or on a `full_review` path, for a review of the staged diff,
and a finding from that review is the only later reason to ask the owner again.

## Step 1: The worktree and the dispatch

Read `pr_read(kind="status", repo=OWNER/REPO, pr=N)` first: on `closed`, say in one line that a
scheduled follow-up can stop, and stop. A status error is one line with its message, then stop.
Read the PR's head branch with `pr_read(kind="view", repo, pr, fields="headRefName")`; the PR worktree is `root` when it is on that branch, else a git worktree of
it that this session creates. `review_rounds(root=<the worktree>, repo, pr)` returns `owner`, the
close's own ownership check. If false, the PR is someone else's: stop after the plan, with no edits or
close, and say the replies are the PR author's to post. A returned `plan` is already approved: it is
this run's answer, so go to Step 3's close (unless the owner asked to plan again: discard it as option
4 does). Otherwise, on the owner's PR, unless the status `next` is `work`, answer in one line and stop:
the outcome, the owner's action, and the `waiting` and `failing` counts. `conflicts` names
`baseRefName`, `changes_requested` points to the reviewer's review summary, `wait` names the pending
checks, and `nothing` names any failing check already planned at this head (asked to plan again, dispatch
anyway). On `work`, or on someone else's PR, call `resolve_prepare(root=<the worktree>, repo, pr)` and launch
`pr-resolver` as a background subagent, as the `dispatch-agents` skill says, with its returned
prompt. A `resolve_prepare` error (`StepFailed`, naming the step) is terminal: report the step and
message, and launch no resolver. Wait for its completion notice.

## Step 2: Show the plan and ask once

Its final message is the plan: show it unchanged. A reply without the plan table counts as no report
(the `dispatch-agents` retry). The plan also has a row for each failing CI check; an approved check
row's edit is committed with the thread edits, its files among the close's `paths`, and posts no reply. A row
whose reply or cause is `not analysed` was not reached: under every option it gets no edit, reply or task
item. The handoff names it and, for a check, says to ask for a new plan: a plain follow-up counts every
failing check at this head as planned. Surface threads needing input separately, then ask the initial
approval question:

**"Apply the plan? (1) apply the edits, push, and reply to every thread / (2) apply the edits only /
(3) choose: name the edit and thread numbers / (4) defer: post nothing. Add `--no-review` to push
large edits with no review, `+ journal` to store the journal draft."**

Option 4 changes and posts nothing, and discards a kept plan (`discard_plan=true`). Option 1 is the only blanket authorization of the push. Option 2
applies and verifies the edits, posts
nothing, and the handoff names the commit, push and replies as still owed. Under option 3 the chosen
edits are pushed before any chosen reply posts, and a chosen thread tied to an unchosen edit gets no
reply: there is no change to describe. Without `+ journal` the draft is not stored.

A staged-diff review finding after an approved edit needs the owner's decision before it is addressed
or recorded; otherwise this is the run's only question.

Task items: one per approved plan row, titled by its `file:line`. An item is done when its thread
resolves, or, for a thread left open (`Ask`, `Decide`, a reply only), when its reply posts; a
check row, titled by its check's name, when its commit is pushed. Under
options 2 and 4 the items stay open, named in the handoff; an option-3 thread whose edit was not
chosen owes no reply and is removed.

## Step 3: Act on the answer

Only after the user responds, or with a kept plan: follow [acting on threads](references/acting-on-threads.md) for the
edit, verify, commit, push, reply, resolve and journal mechanics, acting on the plan's `elcap-reply`
block. Pass its `snapshot` to the close, which re-reads the unresolved threads and refuses a changed
snapshot before it edits or posts. The close pushes the commit before any reply or resolution; with no edits it posts replies
only. Every reply follows the `voice` skill. An `Ask` or `Decide` thread gets the
reply alone and stays open, never resolved. An unsettled thread's named probe runs here, with the
user's approval, as the `probing` skill says.

State the next action in plain language after the resolve result, or explain why no action is
available.
