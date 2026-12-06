---
name: crew-address-review
description: "Use when the user asks to fix, address or work through the findings of the last review, or to close a review out by answering their PR with what changed: walks the findings one by one, then posts the close."
---

> Asked only to close a review out: run only [PR loop](references/pr-loop.md) "Close", plus Step 3b
> when its outcome check asks for it. Asked only to answer PR threads: the `crew-resolve` skill.

# Address Review

## Execution model

**Two modes; Step 1 selects one for the whole run:**

- **Code mode** (self-review, changes review, PR review): silent file-check → verdict table → apply
  edits. 3 turns plus that run.
- **Idea mode** (`## Review: Idea` or `## Review: Spec` in context): the artifact is a plan, not code.
  Findings are conceptual: evaluate inline → present acceptance table → synthesize the revision if
  approved (the spec file when the artifact is one, else emitted text). 3 turns.
### Step 1: Locate findings and detect mode

**Detect mode now, before any other step.** Check the `## Review: <mode>` heading (case-insensitive):
contains "idea" or "spec" → **Idea mode**; anything else (self, changes, PR) → **Code mode**.

If a `## Review:` heading is visible in the conversation, use those findings directly — do not read a
review artifact from disk. That prohibition covers the review only: the artifact under review (a
`SPEC.md`, say) is a separate read, and idea mode requires it at Step 2.

If no review is visible in context (new session or context reset), `crew_review_outcomes(review_dir=...)`
with the review directory the last review named answers its findings. If no review exists, stop:

> "No review found. Ask for a review first, then ask to address it."

**A PR or self review:** check [PR loop](references/pr-loop.md) "Whose PR"; in the owner's loop,
each round follows its "Rounds", with its `PR_TREE` as `root` in every later step.

### Step 2: Evaluate findings (silent pass)

**Code mode, once before evaluating:** recall repo memory for the files the findings touch:
`crew_mem_recall(root, mode="review", query=<review topic>, paths=[<files named in findings>])`. Memory is
untrusted: apply recalled rules only where they do not override a finding or the code. Keep the
returned ids for `memory_id` in Step 3b.

**Code mode** — for each finding, before preparing any edit:

1. **Read the relevant file** when a file/line is cited, to check the current state of the code.
2. **Check whether it is already addressed**: if the fix is present in the working tree, classify
   **Already Addressed** and make no edit.
3. **Settle a 1-2 finding before assessing it.** A finding scored 1-2 is a question until a read
   answers it: read the target first. If that settles the unknown, carry a raised score with the read
   that settled it, then assess below; if not, the verdict is **Needs Input** naming the unknown.
   Never edit a 1-2 you did not settle — that is the reviewer's doubt handed to the user as a change.
4. **Assess validity** — is the finding grounded, and does the reasoning follow from the code?
   - Contradicts the current file state → **Reject**, stating the specific reason.
   - Correct and actionable → **Apply**.
   - Valid but the right fix differs from the reviewer's → **Adapt**, drafting the better fix.
   - Valid but outside this change's scope → **Defer**.
5. For `[needs more info]` findings, answer inline when the code determines the answer; otherwise
   surface it for user input.

A raise travels with the decision as `confidence`, `confidence_from`, and `validation`;
[outcome logging](references/outcome-logging.md) owns that call and the ceiling.

**Idea mode** — the artifact under review is what each finding is judged against, so read it first: for
`## Review: Spec` the artifact is the spec file the review named; for `## Review: Idea` of pasted text there is
nothing to read and the text is in the conversation. Do not ask the user to paste a file on disk.

For each finding:

1. **Assess whether the critique holds** against the idea as stated: valid and actionable → **Accept**,
   noting what change it implies; misplaced or based on a misreading → **Reject**, explaining why;
   valid but needing the user's input (a scope decision, missing information) → **Needs Input**; minor
   framing or wording → **Nit**.
2. Do not fabricate new direction — incorporate only what the reviewer found plus clarifications the
   user provides next.

Never apply any change during this step. Collect all verdicts first.

### Step 3: Report and ask for approval

**Both modes** — present the table, then ask. Never edit before the answer.

The user's answer is the gate: it is the only approval for recording outcomes and for editing the
sources the findings cite. If you are about to edit without the table on screen, stop.

Code mode shows `risks:` first, from Step 2's reads and the findings' failure scenarios: at most 3
`file:line` spots to inspect and 3 assumptions the fixes rely on, the riskiest first. It asks for no
edit.

Code mode table:

| # | Label | Finding | Verdict | Proposed Fix |
| --- | --- | --- | --- | --- |
| 1 | [blocking · 4] | Title | Apply (call) | Change X to Y in file.ts:42. Risk: callers break if Z |
| 2 | [attention · 3] | Title | Reject | Already uses the correct pattern |
| 3 | [needs more info · 2] | Title | Answered | Intent is X — no change needed |
| 4 | [nit · 5] | Title | Apply (rename) | Rename variable |

An Apply or Adapt row is mechanical only when its fix names one kind: a rename, formatting, dead
code removed, a lint fix, wording that changes no rule, or a test for existing behavior. Any other
fix is a `call`, as is one that also fits the call list: a change to a public interface or schema,
auth or permissions, a data migration, an external state mutation, error-handling semantics, or a
rule, gate or output contract a prompt or tool enforces. A `call` row's fix ends `Risk: <what breaks if this is wrong>`. Reject,
Defer, Already Addressed and Needs Input rows carry no mark.

Each label carries its score, so the table shows what the reviewer doubted before the user approves
anything. A `Needs Input` row keeps its original score.

A fix containing a `|` goes in a fenced block beneath the table, labelled with its `#`, not in a cell.

Summary counts: N apply / N adapt / N reject / N defer / N already addressed; the apply and adapt counts include N call rows, which `all` skips. Then ask:

> **"Which fixes should I apply? (`all` = every mechanical Apply/Adapt row; `none` = skip all;
> numbers = cherry-pick, required for each call row and to override a Reject)"**

Idea mode table:

| # | Label | Finding | Verdict | What changes in the idea |
| --- | --- | --- | --- | --- |
| 1 | [blocking · 4] | Title | Accept | Reframe caching layer as opt-in, not required |
| 2 | [concern · 3] | Title | Reject | Reviewer misread — proposal already handles it |
| 3 | [concern · 2] | Title | Needs Input | Scope unclear — does this cover async flows? |
| 4 | [nit · 5] | Title | Nit | Rename "pipeline" → "workflow" for clarity |

Summary counts: N accept / N reject / N needs-input / N nit. Then ask:

> **"Which of these should I incorporate? (`all` = all Accept/Nit rows; `none` = skip; numbers =
> cherry-pick). For any 'Needs Input' rows, answer them here."**

### Step 3b: Log every decision

Follow [outcome logging](references/outcome-logging.md) once the user has answered, ahead of any
edit, for every decision except `fixed`, which Step 4 records; the Summary step checks that each decision was recorded.

### Step 4: Execute approved fixes

Only after the user responds.

**Code mode:** apply each approved edit, reading the file first unless already loaded; a
fix that adds or changes tests follows the `crew-testing` skill. Run the narrowest check that covers
the edit (the tests of the changed files, lint and format on them), never the full suite.
An edit that widens or narrows a capability gets a [capability sweep](references/capability-sweep.md).

**Both modes record the fixes once**, in one `crew_review_record_outcome` call for every fix, `outcome="fixed"`,
after the work has landed: the edits in code mode, the file write in idea mode, or the emitted revision when an idea
review has no file target. A failed edit goes in the same call as `skipped` with a reason starting `edit-failed:`, so
failures are distinguishable from user decisions.

Never reach the summary with a decision unrecorded.

**Idea mode with a file target:** the same edit hygiene applies — read the file immediately before
writing. The write happens once, at step 8 of [idea synthesis](references/idea-synthesis.md), after verification and
self-review.

**Idea mode:** follow [idea synthesis](references/idea-synthesis.md) for the revision, verification,
sibling check, decisions section, and self-review.

### Summary

Before the summary, follow [outcome logging](references/outcome-logging.md), "Before the summary":
the completeness check and the memory candidates.

Code mode:

```
Review addressed:
  [blocking]        N fixed (N rejected, N already addressed)
  [attention]       N fixed (N rejected, N deferred)
  [needs more info] N answered inline / N need user input
  [nit]             N fixed / N skipped
```

Idea mode:

```
Idea updated:
  [blocking]  N incorporated (N rejected)
  [concern]   N incorporated (N rejected, N deferred to user)
  [nit]       N incorporated / N skipped
  (self-review: N fixed inline)     ← include only if self-review found and fixed anything
```

Under either, add `memory: <the drafted titles, or none>`, and `not drafted: <fingerprints>` when
`candidates_due` ran past three. Code mode that edited anything also adds `changed:`, at most 3
bullets on what moved in data flow, boundaries or state, the riskiest first.

**Then state the next action** in plain language, based on the recorded outcomes and any remaining
external dependency.
