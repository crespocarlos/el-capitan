# Evidence, comments, and records

Step-level detail `crew-review` needs only in PR mode or at persistence time. Each section names the
gap it closes, so the rule that produced it stays visible instead of becoming an unexplained
requirement. Input: `REVIEW_ROOT`, the review directory.

## A PR-head finding stores its excerpt

A finding verified at the PR head carries `path:line@headSHA7`, and that label alone cannot be read
back: the head is not in the local checkout, and the review directory outlives both the session and
the network access that produced it. Re-checking four recorded findings cost five `gh api` reads and
three file reads, so the record could not prove itself offline.

A `[blocking]` or `[attention]` finding whose `evidence` uses the `@sha` form carries `excerpt`: the two or
three lines actually read. A finding without one keeps its label (`src/crew/TOOLS.md` → Findings).

## One base read per regression claim

A claim that behavior regressed is about a tree nobody read, and asserting it from the head alone is
a guess. A regression claim allows exactly one additional `gh api` read at `baseRefOid`, with
the evidence labeled `path:line@<base7>`, and `validation` names the two reads the comparison rests on.
The allowance is per claim, not per review, and it opens no local checkout: a base read is a network
read at a different SHA. Without it the honest outcome is `[needs more info]` naming the base excerpt
that could not be read.

## Paste-ready comments

A PR review's findings are read by someone else, so the report is not the only output. **Every posted
finding carries a `comment` field**: each finding `reviewer-verifier` confirmed, `blocking`,
`attention` and `nit` alike, or every emitted finding when the verify step was skipped. It is the body
as it will appear on the PR, in the `voice` skill's review-comment voice. First person, usually one or
two sentences, phrased as a question or suggestion rather than an order, `nit:` for something small.
A dropped, merged or unresolved finding gets no body: `comments.md` lists it under `# Not posted`
with why. A comment that findings were merged into says their points too; each merged finding's
text is listed there, so check the body against it.

**The verifier's fix is the fix.** `comments.md` renders its `fix`, tradeoffs, the fixes it depends
on and whether it ran beside the body, so the body asks for the change rather than restating it.
**A concrete fix is a `suggestion` field, not prose**: exactly the lines that replace the anchored
range, no fence and no prose around them, and the fence stays out of `comment`. GitHub turns a bare
```` ```suggestion ```` block into a one-click commit of the anchored range, so the renderer builds
that block from `suggestion` and places it last in the body: a language tag, a stray word in the
fence, or prose inside it demotes the block to an ordinary code block and the author retypes the
change by hand. Keeping the code in its own field is what makes the fence impossible to get wrong.
When the fix is a decision rather than an edit — which way a test's expected value should move,
whether a design is right — there is no `suggestion`, and the comment asks the question instead.

A body that hand-writes its own suggestion fence renders two blocks, because the renderer adds one for
every `suggestion` it finds. Write the code once, in `suggestion`.

A nit is included because it is still a finding the author should see. Excluding nits once produced a
PR review whose every finding was a nit: `comments.md` was never written, the warning said nothing,
and the user got a report with nothing to paste — the file is the deliverable, and the nits were the
whole review.

**Write the body yourself.** It is the orchestrator's text, composed from the finding and the
verifier's result, and it replaces any `comment` the lens wrote. Omitting it costs the comment, never
the review.

`crew_review_finish` writes one section per anchor to `comments.md`, blocking first, and returns the path. A review with
no drafted body says so and returns no `comments`: the report stays valid, but the review is
incomplete without the file and the run must not read as finished. **A clean review — zero emitted
findings — still writes the file**, saying no comments were drafted, because the report links its
path. Pass the bodies with `crew_review_comments(review_dir, bodies={<fingerprint>: <body>},
head=<headSHA>)`; it refuses naming each finding still missing a body, so a partial file never reads
as the whole set. Nothing in this path posts. Posting is external state the user asks for separately; the draft is
what they paste.

## Dropped findings are recorded

`MAX_NITS` against a dozen candidates forces real drops, and a dropped finding with no artifact is
invisible to the reviewer who raised it. Every finding consolidated as `dropped` carries a `reason` and
lands in `DROPPED.md` beside the task's deferred list, so "not now" and "no" stay distinguishable.

The cut is `review-finish`'s, not the orchestrator's; `src/crew/TOOLS.md` → Findings owns its
algorithm and the report's listing of each cut finding.
