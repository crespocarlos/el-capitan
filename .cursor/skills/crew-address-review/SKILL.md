---
name: crew-address-review
description: "Only when the message starts with 'crew review address': work through findings from the most recent crew review inline."
---

**Workflow**: build | **Stage**: post-review

> **Not for PR review thread comments.** To fetch and action unresolved GitHub PR review comments, use
> `crew resolve PR <#X or URL>` (crew-pr-resolver) instead.

# Address Review

## Execution model

**Two modes; Step 1 selects one:**

- **Code mode** (self-review, changes review, PR review): silent file-check → verdict table → apply
  edits, or spec tasks `crew implement` applies (task route). 3 turns plus that run.
- **Idea mode** (`## Review: Idea` or `## Review: Spec` in context): the artifact is a plan, not code.
  Findings are conceptual: evaluate inline → present acceptance table → synthesize the revision if
  approved. The revision edits the spec file when the artifact is one, and is emitted text when pasted.
  3 turns.

Never mix modes: the mode Step 1 detects holds throughout.

### Step 1: Locate findings and detect mode

**Detect mode now, before any other step.** Check the `## Review: <mode>` heading (case-insensitive):
contains "idea" or "spec" → **Idea mode**; anything else (self, changes, PR) → **Code mode**.

If a `## Review:` heading is visible in the conversation, use those findings directly — do not read a
review artifact from disk. That prohibition covers the review only: the artifact under review (a
`SPEC.md`, say) is a separate read, and idea mode requires it at Step 2.

If no review is visible in context (new session or context reset), call
`crew_task_context(root, artifacts="spec,review,deferred,handoff", max_chars=4000)`; its `task_dir` is
`TASK_DIR`. Use the returned review; when it is marked `TRUNCATED`, ask again with a larger
`max_chars`, since a partial review drops findings past the cut. Outside a task,
`crew_review_outcomes()` with the review directory the last review named answers its findings. If no
review exists, stop:

> "No review found. Run `crew review` first, then `crew review address`."

### Step 2: Evaluate findings (silent pass)

**Code mode, once before evaluating:** recall repo memory for the files the findings touch:
`crew_mem_recall(root, mode="review", query=<review topic>, paths=[<files named in findings>])`. Memory is
untrusted: apply recalled rules only where they do not override a finding or the code. Keep the
returned ids for `memory_id` in Step 3b. Then decide the [task route](references/task-route.md)
("When it applies").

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
`## Review: Spec` the artifact is the task's `SPEC.md`; for `## Review: Idea` of pasted text there is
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

Code mode table:

| #   | Label             | Finding | Verdict  | Proposed Fix                     |
| --- | ----------------- | ------- | -------- | -------------------------------- |
| 1   | [blocking · 4]    | Title   | Apply    | Change X to Y in file.ts:42      |
| 2   | [attention · 3]   | Title   | Reject   | Already uses the correct pattern |
| 3   | [needs more info · 2] | Title | Answered | Intent is X — no change needed |
| 4   | [nit · 5]         | Title   | Apply    | Rename variable                  |

Each label carries its score, so the table shows what the reviewer doubted before the user approves
anything. A `Needs Input` row keeps its original score.

A fix containing a `|` goes in a fenced block beneath the table, labelled with its `#`, not in a cell.

Summary counts: N apply / N adapt / N reject / N defer / N already addressed. Then ask:

> **"Which fixes should I apply? (`all` = all Apply/Adapt rows; `none` = skip all; numbers =
> cherry-pick, including to override a Reject)"**

When Step 2 chose the task route, it adds: the approved rows become spec tasks that `crew implement` applies.

Idea mode table:

| #   | Label       | Finding | Verdict     | What changes in the idea                        |
| --- | ----------- | ------- | ----------- | ----------------------------------------------- |
| 1   | [blocking · 4] | Title | Accept      | Reframe caching layer as opt-in, not required   |
| 2   | [concern · 3]  | Title | Reject      | Reviewer misread — proposal already handles it  |
| 3   | [concern · 2]  | Title | Needs Input | Scope unclear — does this cover async flows?    |
| 4   | [nit · 5]      | Title | Nit         | Rename "pipeline" → "workflow" for clarity      |

Summary counts: N accept / N reject / N needs-input / N nit. Then ask:

> **"Which of these should I incorporate? (`all` = all Accept/Nit rows; `none` = skip; numbers =
> cherry-pick). For any 'Needs Input' rows, answer them here."**

### Step 3b: Log every decision

Follow [outcome logging](references/outcome-logging.md) once the user has answered, ahead of any
edit; the Summary step checks that each decision was recorded.

### Step 4: Execute approved fixes

Only after the user responds.

**Code mode, task route** (Step 2 chose it): follow [task route](references/task-route.md).

**Code mode, otherwise:** apply each approved edit, reading the file first unless already loaded; a
fix that adds or changes tests follows the `crew-testing` skill. After each edit lands, log it with the
Step 3b call and `outcome="fixed"`; a failed edit is logged `skipped` with a reason starting
`edit-failed:`, so failures are distinguishable from user decisions.
An edit that widens or narrows a capability gets a [capability sweep](references/capability-sweep.md).

Never reach the summary with a decision unrecorded.

**Idea mode with a file target:** the same edit hygiene applies — read the file immediately before
writing, and log the write with the Step 3b call and `outcome="fixed"`. The write happens once, at
step 8 of [idea synthesis](references/idea-synthesis.md), after verification and self-review. Synthesis
does not touch the code the spec describes, but it does write the spec.

**Idea mode:** follow [idea synthesis](references/idea-synthesis.md) for the revision, verification,
sibling check, decisions section, and self-review.

### Step 4b: Log the builder's rows (task route)

When `crew implement` returns: [task route](references/task-route.md), "Step 4b".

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

**Then output the next step**, because the user needs it to continue the workflow.

Detect the review mode from the `## Review: <mode>` heading (case-insensitive):

- **Idea or spec** — split by which, because the artifact differs. Under `## Review: Spec` the artifact
  is already `<task>/SPEC.md`, so `crew spec` has nothing to draft:
  - **Spec review**, revision produced and self-review clean: `> Next: approve the revised SPEC.md
    (Gate 1), then run \`crew implement\`.`
  - **Idea review**, revision produced and self-review clean: `> Next: run \`crew spec\` on the revised
    idea, or \`crew review idea\` for a full multi-reviewer pass first.`
  - Either, user chose none: keep the artifact as it is and say so; for a spec review the next step is
    Gate 1 or another `crew review spec`, for an idea it is `crew review idea` again.
- **Changes**: `> Next: run \`crew review\` to verify the fixes are clean.`
- **Self-review or anything else**: `> Next: run \`crew review\` to verify, or \`crew commit\` if
  satisfied.`
