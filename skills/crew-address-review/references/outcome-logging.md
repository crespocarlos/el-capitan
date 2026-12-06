# Outcome logging and memory candidates

Step 3b. Applies to both modes whenever a finished review exists: `crew_review_outcomes(review_dir=<the run>)`
answers the review directory, every finding's `fingerprint`, `persona`, `label` and `confidence`, and
the outcomes recorded so far. A `review` error means there is no finished review: skip outcome
logging and say so; never invent a fingerprint.

Run it after the user responds. Every finding this run decides on gets one record: applied, adapted,
and rejected alike. All but `fixed` are recorded before any edit; `fixed` is recorded in Step 4, after the
edits land. A finding it leaves alone gets none. Recording is part
of making the decision, not a report on it, because the answer is only known at that moment: a later
pass that reconstructs it either guesses or skips. A lens requesting changes is listed as
`assessment:<lens>` and decided like a finding.

**Record a raised score with the decision that raised it.** Step 2 may raise a 1-2 finding's
`confidence` when the read settles what it doubted, and the raise is only evidence while it stays
attached to the read: put the final score in that finding's own entry (its `fixed` entry in the Step 4 call, else its
rejected, deferred or skipped entry) as `confidence`, `confidence_from` and `validation`, the read, so the record keeps the score the finding was
acted on under, not the score it arrived with. The raise is refused without that sentence, and an
unchanged pair is refused outright. Pass these fields only for a raise, and then all three: a finding
whose score did not move passes none of them, and `confidence` alone, the finding's own score, is refused. A `Needs Input` row keeps the score it arrived with. Raise by at
most 2; no gate enforces it.

For each finding the user did not approve (a Needs Input row left unanswered counts as `deferred`):
`crew_review_record_outcome(review_dir, decisions=[{fingerprint, persona, label,
outcome: "rejected"|"deferred"|"skipped", reason, memory_id}, ...])`, one call for all of them. It appends an
immutable record each. A rejection's `reason` names the code that settles it (`path:line`), so a later review checks
it in one read. Record `fixed` only in Step 4, after the edits land, in one call for every fix. In code
mode, each `fixed` reason begins `call:` or `mechanical:`: `call` when the table's Verdict mark is
`call`, `mechanical:` for any other mark. A rejection the owner overrode by number takes the class of
the fix applied. Other outcomes and idea mode carry no prefix.

## Before the summary

Prove the record is complete: call `crew_review_outcomes(review_dir, acted=[<every fingerprint this
run applied, adapted, or rejected>])`. It refuses naming any acted fingerprint with no outcome, and a
refusal fails the summary: a summary that omits a decision reads as a clean pass over a corpus
missing the evidence. Findings left alone need no record and are not passed in `acted`. The result lists
`candidates_due`: each rejected finding no memory draft cites yet.

Draft up to three durable, evidence-backed memory candidates with `crew_mem_write(draft=true)`: the
`candidates_due` ones first, then any from the accepted outcomes; nothing derivable from the changed files or the
review record. Put any `candidates_due` beyond three on the summary's `not drafted:` line. Show the titles (or
`none`) on its `memory:` line and ask nothing: they wait for approval, per the memory contract's "Drafting".

## Rejected-finding candidates

For each rejected finding, draft a repo-scoped `feedback` candidate titled `reviewer false positive:
<finding>`, `scope` the bare upstream repository name (for example `el-capitan`), not the checkout
directory, and `evidence` `["<review-dir> finding <fingerprint>: <rejection reason>"]` (with no
review directory, the `## Review:` heading and the finding title). Keep the rejection reason to one
clause. The body is a retrieval-ready claim and a `**Don't apply when:**` condition. These candidates
count toward the three above. For cited memory ids, `crew_mem_cite(root, ids=[...], outcome="misled")`; a
`memory` error prints `warning: memory unavailable`.
