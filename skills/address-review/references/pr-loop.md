# The owner's PR review loop

A PR review of the owner's PR, then rounds that address it, then one close.
Someone else's PR gets none of this: its review writes `comments.md` and posts nothing.

## Whose PR

`PR_TREE` is the checkout of the PR's head branch (`headRefName` from `pr_read(kind="view", repo,
pr)`): `root` when it is checked out there, else a worktree of it that the session or harness creates. The PR is the owner's when `review_rounds(root=PR_TREE, repo, pr)` returns `owner: true`,
the close's own check; a colleague's PR in the same org repository is not. A self review is a round
when `pr_read(kind="view", root, fields="number")` names `root`'s PR and that call on `root`
returns `owner: true` and lists this review.

## Rounds

Every read and edit of the loop happens in `PR_TREE`, never in the checkout the review ran from. A
long batch of fixes may go to a separate harness worker in that tree; the worker's changes come back
as edits to review, never as a commit.

1. Commit and push nothing: the close does both.
2. End the round with the report, and say that the close will post its outcomes. The reason of every
   finding not fixed becomes public text on the PR, so quote each one as recorded: the owner sees it before the go.
3. A further round starts from the owner's reply, or from a self review in `PR_TREE` and another
   round addressing it. Only a self review sees the uncommitted fixes; a PR review reads GitHub's
   head.

## Close

The close is the loop's one external write, and the owner's message asking for it is its go: never run it
from a round, and ask nothing more once given. The one exception is the reset question in step 1,
because the close must not post a decision the owner never made.

1. **Outcomes.** `review_rounds(root=PR_TREE, repo, pr)` lists the reviews the close reports:
   the newest PR review of this PR and the self-review rounds run in `PR_TREE` after it. For
   each, `review_outcomes(review_dir=<it>, acted=<fingerprints applied, adapted or rejected>)`
   refuses while one has no outcome: record it ([outcome logging](outcome-logging.md)) and call again, since the summary comment
   reads the outcomes and their reasons. After a session reset nothing says what was acted on, or
   whether the owner saw it: call `review_outcomes(review_dir=<it>)` for each listed review, show the owner every
   finding recorded as other than `fixed` (its reason is in the `outcomes.jsonl` beside the review
   directory), ask about each one with no outcome, and record the answers before the close.
2. **Commit message.** One line in the repository's conventional format.
3. **Replies.** Read unresolved threads with `pr_read(kind="threads", repo, pr)`. A thread a fix
   answers gets a reply per the `voice` skill, `Fixed in {commit}: <what changed and why>`, with
   `resolve: false` when answered only in part. Other threads get no reply; the close lists them as open.
4. **Run** `review_close(root=PR_TREE, repo, pr, title, replies={<thread_id>: {comment_id, body,
   resolve}}, paths)`, `paths` being the files the rounds changed; if unknown, omit it and list the staged files in the go message. Its refusals, order, bodies and re-run are `src/TOOLS.md` → "The
   close". After an error, fix the cause (in a round, when it is the fixes) and run the same close
   again, with the same replies.
5. **Report** the commit, threads replied to, resolved and skipped, the comment URL,
   `open` unchanged, and any `warning`. State the next action only when the resulting facts require one.
