# Outcome logging and memory candidates

Step 3b. Input: `TASK_DIR` from Step 1 (empty for none). Applies to both modes whenever a finished
review exists: `crew_review_outcomes(task_dir=TASK_DIR)` (or `review_dir=<the run>` outside a task)
answers the review directory, every finding's `fingerprint`, `persona`, `label` and `confidence`, and
the outcomes recorded so far. A `review` error means there is no finished review: skip outcome
logging and say so; never invent a fingerprint.

Run it after the user responds and before any edit. Every finding this run decides on gets one
record: applied, adapted, and rejected alike. A finding it leaves alone gets none. Recording is part
of making the decision, not a report on it, because the answer is only known at that moment: a later
pass that reconstructs it either guesses or skips. A lens requesting changes is listed as
`assessment:<lens>` and decided like a finding.

**Record a raised score with the decision that raised it.** Step 2 may raise a 1-2 finding's
`confidence` when the read settles what it doubted, and the raise is only evidence while it stays
attached to the read: pass the final score with the outcome (`confidence=<n>`,
`confidence_from=<old>`, `validation="<the read>"`) so the record keeps the score the finding was
acted on under, not the score it arrived with. The raise is refused without that sentence, and an
unchanged pair is refused outright. A `Needs Input` row keeps the score it arrived with. Raise by at
most 2; no gate enforces it.

For each finding the user did not approve (a Needs Input row left unanswered counts as `deferred`):
`crew_review_record_outcome(review_dir, fingerprint, persona, label, outcome=<"rejected"|"deferred"|"skipped">,
reason, memory_id=[...])`. It appends an immutable record to the review's outcomes. Record `fixed`
only in Step 4, after the edit lands (on the task route, in Step 4b, from the ticked tasks).

## Before the summary

Prove the record is complete: call `crew_review_outcomes(review_dir, acted=[<every fingerprint this
run applied, adapted, or rejected>])`. It refuses naming any acted fingerprint with no outcome, and a
refusal fails the summary: a summary that omits a decision reads as a clean pass over a corpus
missing the evidence. Findings left alone need no record and are not passed in `acted`.

Draft zero to three durable, evidence-backed memory candidates with `crew_mem_write(draft=true)` from
the accepted outcomes, including the rejected-finding candidates below; nothing derivable from the
changed files or the review record. Show their titles (or `none`) with the summary and ask nothing:
they wait for the approval point `memory-capture.mdc` names.

## Rejected-finding candidates

For each rejected finding, draft a repo-scoped `feedback` candidate titled `reviewer false positive:
<finding>`, `scope` the bare upstream repository name (for example `el-capitan`), not the checkout
directory, and `evidence` `["<review-dir> finding <fingerprint>: <rejection reason>"]` (with no
review directory, the `## Review:` heading and the finding title). Keep the rejection reason to one
clause. The body is a retrieval-ready claim and a `**Don't apply when:**` condition. These candidates
count toward Step 4's limit. For cited memory ids, `crew_mem_cite(root, ids=[...], outcome="misled")`; a
`memory` error prints `warning: memory unavailable`.
