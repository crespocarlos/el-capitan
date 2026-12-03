# Acting on approved threads

Step 3 detail, run inline by the main session, never by the read-only analysis subagent. Loaded after
the user answers the approval question (a kept plan is that answer); nothing here runs before that.

## The order is fixed

A reply says the fix is in the branch, and a thread resolved before the push sends the reviewer to a
branch that does not carry it. So:

1. Apply each approved edit and verify it.
2. Under Step 2's option 1, option 3 with chosen threads, or a kept plan, unless the owner chose
   `--no-review`, run `crew review changes` on the staged approved edits and finish that review. If it emits
   findings or a `request-changes` assessment, call `crew_review_outcomes(review_dir=<the review>)`
   for its directory and each decision's fingerprint, persona and label. Stop and ask the owner how
   to handle them. After an owner-approved follow-up edit, review the current staged diff again before
   continuing.
3. Under option 1, or option 3 with the chosen threads, run the close (below): it commits,
   pushes, then replies to and resolves each thread, in that order.

A run stopped before the push posts nothing: no reply, no resolution, and the handoff names the
commit as what is still owed. Option 2 runs no close.

## Code changes

For each approved edit: apply it, then verify it before any reply claims it is fixed. Verification
uses the repository's own commands — take them from project guidance, never from a convention of the
repo you last worked in.

1. **Scope check** — `git status --porcelain` must list exactly the approved paths and nothing else. A
   path-scoped `git diff` cannot show an extra file at all, and an untracked one never appears in a
   diff: this check, not a diff, is what catches a leftover probe or an unrequested edit. A stray path
   is reverted or raised with the user, never described as part of the fix. The close checks again
   just before it commits: given `paths`, it refuses a staged set that differs from them.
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

## Thread comments

Every reply follows the `voice` skill: `Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`
alike. A reply is public text under the user's name going to a reviewer, so the voice rules are part of
the deliverable rather than a style preference. If the skill is unavailable, stop and report it: post
nothing.

Each reply is the draft the user approved: say what changed and why, name the check that backs it, or
why it remains as-is. No verdict label. Put every code symbol, path, command, field, API, and
identifier in inline backticks; leave prose unquoted. A fixed thread's body is `Fixed in {commit}:
<what changed and why>.`; the close fills in `{commit}`.

An `Ask` or `Decide` thread is never resolved (`resolve: false`): `Ask` gets its question as the
reply, `Decide` gets the decision named, and both stay open for the author. Edits the user excluded
are not applied; threads the user excluded get no reply.

## The close

One call does the commit, push, replies and resolves, in the PR's worktree (the path the plan opens
with): `crew_review_close(root=<the worktree>, repo, pr, title, replies={<thread_id>: {comment_id,
body, resolve}}, attribution, threads_only=true, snapshot, paths=[<the approved files>])`. `thread_id`,
`comment_id` and `snapshot` come from the plan's block, `repo` and `pr` from its opening lines; the
close checks `snapshot` against the live threads before it starts the run and refuses a changed set,
and `paths` are the approved edits' files, relative to the worktree. The title is one repository-format commit line, naming what the review asked for
when that fits. The normal path arrives after the staged-diff review above; `--no-review` adds
`no_review=true`. The defer answer is `discard_plan=true` alone.

The call keeps the plan; a later call without `replies`, `snapshot` and `paths` resumes it. A refusal
with step `review` names the missing condition: when staged bytes changed, review the current staged
diff again; when findings lack outcomes, return to the owner for a decision on each, then record it
with `crew_review_record_outcome` using the fields from `crew_review_outcomes`. After an
owner-approved edit, review the current staged diff again; after an owner-approved non-edit outcome,
retry the close. On `crew review address`, stop.

With nothing to commit it posts the replies only; the rest of its contract is `src/crew/TOOLS.md` →
"The close". After an error, report it: the handoff names what is still owed, and the
same call run again resumes. Report the commit, the threads replied to, resolved and skipped, its
`open` list and any `warning`.

## Journal

The plan carries the journal draft; it is stored only when the Step 2 answer added `+ journal`, and
nothing is asked again here: `crew_mem_journal(title="PR review: <PR title>", body=<the approved
prose>, tags=[...], repo=<scope>)`. Without `+ journal`, or with no draft, report `journal: none`. A
`memory` error prints `warning: memory unavailable`, and the run continues.
