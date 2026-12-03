# The owner's PR review loop

`crew review PR` on the owner's PR, then `crew review address` rounds, then one `crew review close`.
Someone else's PR gets none of this: its review writes `comments.md` and posts nothing.

## Whose PR

`PR_TREE` is the checkout of the PR's head branch (`headRefName` from `crew_pr_read(kind="view", repo,
pr)`): `root` when it is checked out there, else a worktree of it that the session or harness creates. The PR is the owner's when `crew_review_rounds(root=PR_TREE, repo, pr)` returns `owner: true`,
the close's own check; a colleague's PR in the same org repository is not. A self review is a round
when `crew_pr_read(kind="view", root, fields="number")` names `root`'s PR and that call on `root`
returns `owner: true` and lists this review.

## Rounds

Every read and edit of the loop happens in `PR_TREE`, never in the checkout the review ran from. A
long batch of fixes may go to a separate harness worker in that tree; the worker's changes come back
as edits to review, never as a commit.

1. Commit and push nothing: the close does both.
2. End the round by showing what the close will post: each finding with its outcome and recorded
   reason. Rejection reasons become public text on the PR, so the owner sees them before the go.
3. A further round starts from the owner's reply, or from `crew review` (self mode) in `PR_TREE` and
   another `crew review address`. Only a self review sees the uncommitted fixes; `crew review PR`
   reads GitHub's head.

Rounds ask only the Step 3 question, where the owner accepts or rejects each finding.

## Close

`crew review close` is the loop's one external write, and the owner's message is its go: never run it
from a round, and ask nothing more once given. The one exception is the reset question in step 1,
because the close must not post a decision the owner never made.

1. **Outcomes.** `crew_review_rounds(root=PR_TREE, repo, pr)` lists the reviews the close reports:
   the newest `crew review PR` of this PR and the self-review rounds run in `PR_TREE` after it. For
   each, `crew_review_outcomes(review_dir=<it>, acted=<fingerprints applied, adapted or rejected>)`
   refuses while one has no outcome: record it (Step 3b) and call again, since the summary comment
   reads the outcomes and their reasons. After a session reset nothing says what was acted on: call
   `crew_review_outcomes(review_dir=<it>)` for each listed review, ask the owner about every finding
   with no outcome, and record the answers before the close.
2. **Commit message.** One line in the repository's conventional format.
3. **Replies.** Read unresolved threads with `crew_pr_read(kind="threads", repo, pr)`. A thread a fix
   answers gets a reply per the `voice` skill, `Fixed in {commit}: <what changed and why>`, with
   `resolve: false` when answered only in part. Other threads get no reply; the close lists them as open.
4. **Run** `crew_review_close(root=PR_TREE, repo, pr, title, replies={<thread_id>: {comment_id, body,
   resolve}}, attribution, paths)`, `paths` being the files the rounds changed; if unknown, omit it and list the staged files in the go message. Its refusals, order, bodies and re-run are `src/crew/TOOLS.md` → "The
   close". After an error, fix the cause (in a round, when it is the fixes) and run the same close
   again, with the same replies.
5. **Report** the commit, threads replied to, resolved and skipped, the comment URL,
   `open` unchanged, and any `warning`. State the next action only when the resulting facts require one.
