# Outcome logging and memory candidates

Applies in every mode when a finished review exists: `review_outcomes(review_dir=<the run>)`
answers the review directory, every finding's `fingerprint`, `persona`, `label` and `confidence`, and
the outcomes recorded so far. A `review` error means there is no saved review: make no
record, never invent a fingerprint, and add `Outcomes: not recorded, the review was not saved` to the report.
The memory candidates below still apply. A lens requesting changes is listed as
`assessment:<lens>` and decided like a finding.

## The records

`review_record_outcome(review_dir, decisions=[{fingerprint, persona, label, outcome, reason,
memory_id}, ...])` appends one immutable record per finding; the newest one counts. Make two calls: the
decisions without an edit before the first edit, and the fixes once they have landed. Recording belongs to
the decision, because a later pass that reconstructs it either guesses or skips.

| Decision | `outcome` | `reason` |
| --- | --- | --- |
| Fix, or fix differently | `fixed` | What changed |
| No edit needed | `unchanged` | Where the code already has it, or the answer |
| Reject | `rejected` | What settles it, with `path:line`, so a later review checks it in one read |
| Defer | `deferred` | What it goes beyond |
| The fix failed or was undone | `skipped` | Starts with `edit-failed:` |
| The user said to leave it out | `skipped` | Why, in words fit for the PR |
| Ask, or not among the findings the user named | no record | |

A finding without a record stays open on purpose: `elcap watch` and the close list it as open until the user
decides on it.

**Record a raised score with the decision that raised it.** When a read settles what a 1-2 finding
doubted, its record carries the final score as `confidence`, the old one as `confidence_from`, and the
read as `validation`, so the record keeps the score the finding was acted on under. Pass all three or
none: a raise without the read, an unchanged pair, and `confidence` alone are refused. Raise by at most
2; no gate enforces it.

## Before the report

Prove the record is complete: call `review_outcomes(review_dir, acted=[<every fingerprint this run
decided, except open questions>])`. It refuses naming any of them with no outcome. Record that one and
call again: a report that omits a decision reads as a clean pass. The result lists `candidates_due`: each
rejected finding no memory draft cites yet.

Draft up to three durable, evidence-backed memory candidates with `mem_write(draft=true)`: the
`candidates_due` ones first, then any from the fixes; nothing derivable from the changed files or the
review record. The report's `Memory:` line shows the drafted titles or `none`, and the fingerprints of any
`candidates_due` beyond three as not drafted. Ask nothing about them: they wait for approval, per the
memory contract's "Drafting".

## Rejected-finding candidates

For each rejected finding, draft a repo-scoped `feedback` candidate titled `reviewer false positive:
<finding>`, `scope` the bare upstream repository name (for example `el-capitan`), not the checkout
directory, and `evidence` `["<review-dir> finding <fingerprint>: <rejection reason>"]` (with no
review directory, the `## Review:` heading and the finding title). Keep the rejection reason to one
clause. The body is a retrieval-ready claim and a `**Don't apply when:**` condition. These candidates
count toward the three above. When the user overrules the rejection, the claim is wrong: remove its draft with
`mem_inbox(root, action="discard", files=[<the draft's file>])`. For cited memory ids, `mem_cite(root, ids=[...], outcome="misled")`; a
`memory` error prints `warning: memory unavailable`.
