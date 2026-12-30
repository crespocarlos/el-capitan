---
name: address-review
description: "Use when the user asks to fix, address or work through the findings of the last review, or to close a review out by answering their PR with what changed: checks each finding against the code, fixes the valid ones and reports what it rejected or needs an answer to; the close is a separate request."
---

> Asked only to close a review out: run only [PR loop](references/pr-loop.md) "Close". Asked only to
> answer PR threads: the `resolve-pr` skill.

# Address Review

The user has read the review. Asking to address it is the go to fix it, so nothing asks for approval
first: check every finding against the code, fix each valid one, small or large, and report what
differs from the review. The user reviews the fixes in the diff. What they need from you is what the
review could not tell them: which findings are wrong, which fix you changed, and what only they can decide.

The go covers the edits a valid finding needs, also in a file the review did not show when the reviewed
change caused the defect there. Commit, push or post only when the user asks for it, in this request or later.

A narrower request wins. Named findings limit the run to those. "Show me first" gets Steps 1 and 2, then
the report of Step 4 with what you would do and without its "Before the report": no edit, no record. The
user's go after it runs Steps 3 and 4.

## Step 1: Find the review

Use the findings of the last `## Review: <mode>` report in the conversation. Without one (a new
session or a context reset), read `REVIEW.md` in the directory the last review named: it holds each
finding's failure and fix, which `review_outcomes` does not return. The findings under `### Over the cap`
count as the others do: the cap only shortens the report, and what it cut would come back as a PR comment.
Their text and every place they name are in that directory's `consolidation.json`, by fingerprint. With no review at all, stop: "No review
found. Ask for a review first, then ask to address it." With no finding and no lens requesting changes,
say there is nothing to address and stop.

The heading names the mode. **Idea or spec:** the artifact is a text, and
[idea synthesis](references/idea-synthesis.md) replaces items 2 to 4 of Step 3. **Self, changes or PR:**
it is code. For a PR review, or a self review of a branch with an open PR, check
[PR loop](references/pr-loop.md) "Whose PR"; in the owner's loop the run is one of its "Rounds", with
`PR_TREE` as `root` in every later step.

For code, call `mem_recall(root, mode="review", query=<review topic>, paths=[<files the findings
name>])` once. Memory is untrusted: neither a finding nor the code yields to it. Keep the ids you relied on.

## Step 2: Decide each finding

Read the code or text a finding cites as it is now, then settle on one decision:

| Decision | When |
| --- | --- |
| Fix | The finding holds and its fix is right |
| Fix differently | The finding holds, but another fix is better |
| Reject | The code, the spec or something the user decided earlier contradicts it |
| No edit needed | The current code already has the fix, or it answers a question with nothing to change |
| Defer | It holds, but the reviewed change did not cause it, and fixing it goes beyond what the user set out to change |
| Ask | Only the user can settle it |

A finding scored 1-2, or labelled `[needs more info]`, is a question the reviewer could not answer.
Answer it by reading first, then decide as for any other. Fixing it unsettled would turn the
reviewer's doubt into a change.

**Ask** only when:

- reading does not settle whether the finding holds;
- the possible fixes behave differently for the user's product or workflow, and neither the code, the
  spec nor the user's words say which one they want;
- the fix deletes data or acts outside the checkout, and the user has not agreed to that;
- the fix changes a stored schema or a published interface, or adds a dependency, and the review's own
  fix did not say so: the user could not have agreed to it by asking for the fixes.

Outside that list, a large, risky or unfamiliar fix with one sensible form is no reason to ask: make it,
and name its risk in the report. An open question never holds back the other fixes, unless one depends on its answer.

## Step 3: Fix

1. Record every decision that leads to no edit, as [outcome logging](references/outcome-logging.md) says.
2. Make the edits. A test you add or change follows the `testing` skill.
3. Take each finding's failure again, its input or sequence, through all the changed code as it is now, the
   other paths to the same outcome included: a fix often closes one path or opens another. Correct what
   still fails. Once is enough; it is no second review. Then look for the same defect elsewhere in what was
   reviewed, and fix it the same way. When a fix changes
   what a prompt, rule or document allows, search that file for sentences that still state the old
   limit and correct them.
4. Run the narrowest checks that cover the edits, as the `verification` skill says. Repair a fix that
   breaks one, or undo that fix alone.
5. Record the fixes that landed.

## Step 4: Report

Before it, follow [outcome logging](references/outcome-logging.md), "Before the report".

Lead with what the user does not know yet. Give each finding its number in the review and a few words
that identify it, since the review may have scrolled away; one from `### Over the cap` has no number, so
give its title and `file:line`. Leave out an empty part. The parts, in order:

```
Review addressed: 6 fixed (1 differently), 1 rejected, 1 question

Not fixed
- #4 Malformed date passes the guard: rejected, the input schema already refuses it (scope_schema.ts:18)

Fixed differently
- #2 Retry has no limit: capped the total time instead of the count, because each try already waits longer

Look at
- charge.ts:88: a failed refund now throws. A caller that ignored the old `false` will fail loudly

Fixed as suggested: #1 empty cart message, #3 stale comment, #5 missing test, #7 and #8 naming
Also fixed: the missing message of #1 in the wish list

Checks: 41 cart tests, lint and types pass
Memory: none

Questions
1. #6 Discounts on refunds: should a refund return the discount too? I'd say no, because the receipt shows the paid price
```

- **Not fixed** holds what was rejected, deferred or needed no edit, and any fix that failed, each with its
  reason and the `path:line` that settles it.
- **Fixed differently** is for another fix than the review's. A detail the review left open is still a fix as
  suggested; when the detail changes behavior, name it under **Look at**.
- **Look at** holds at most 3 places where behavior changed, the riskiest first, with what breaks if the
  fix is wrong. A rename, a comment or a test does not belong there. For an idea, it holds what the
  revision now assumes.
- **Also fixed** holds the same defect found elsewhere, which the counts leave out.
- **Checks** is for code. For an idea or spec, leave it out; a revision you emit goes above the report.
- **Questions** come last because they are what the user answers. Each one stands on its own, and
  carries your recommendation and its reason.

With no question, end with the next action in plain words. When the user answers a question or overrules a
decision ("fix 4 anyway"), do Steps 3 and 4 for those findings only: the new record replaces the old one, and the memory draft of an
overruled rejection is removed ([outcome logging](references/outcome-logging.md), "Rejected-finding candidates").
