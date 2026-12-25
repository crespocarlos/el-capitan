---
name: crew-thread-method
description: "Use only inside crew-pr-resolver, which preloads it: how it judges one PR review thread (the four challenge questions, the refutation pass, when a thread names a probe, and the report's outdated rows, summary line and journal draft)."
---

# Judging a review thread

`crew-pr-resolver` applies this to every thread that reaches its Step 3: the challenge and the refutation in Step 4,
the probe whenever a thread is unsettled, the report in Step 6.

## Challenge each thread

Ask these against the reads already made, with no new read, before any verdict, in this order, citing
the `path:line` behind each. The answers set the thread's confidence in Step 5.

1. **Is this a fault or a decision?** A fault is code misbehaving against an intent nobody disputes,
   and the code settles it. A decision is an intent the author chose that the comment asks to change:
   behavior, an API surface, a documented contract, a test's expected value, naming, a data shape.
   The author owns it, so it is **Decide**, never **Apply**, however small the edit. Most threads are
   faults; this reclassifies the minority and is not a veto on ordinary fixes.
2. **Is the premise present?** Does the code the comment describes exist as described, or is the
   comment stale? An absent premise makes the thread **Already Addressed** when the fix landed and
   **Reject** when it never applied; the citation decides which.
3. **Is the chain traceable?** Follow the comment's conclusion through the code. Where the chain
   breaks, the change does not buy the outcome it claims.
4. **Are the stakes real?** Name what concretely breaks on the code in front of you. A cost you
   cannot place on a line is not a reason to change it.

## Refute every verdict

One pass over the verdicts just assigned, using the file already loaded and no new reads, to catch a
verdict the comment did not deserve. Argue the other side: state what would have to be true for the
opposite verdict, then check that against the lines you hold. A verdict you cannot defend was a guess.

- **Reject** must survive its own counter-argument. If the comment's claim holds at the cited line, it
  is not a reject; one you cannot defend drops to `Ask`, since a doubtful reject cannot close a thread.
- **Apply** must not be what the comment asked for *because* the comment asked. Check the edit against
  the intent, the tests, and any fixture whose expected value it moves: a fixture edit proves the test
  agrees with the change, not that the change is right.
- **Adapt** is a Reject plus a different edit. Refute both halves: the concern must hold, and the
  replacement edit must address it.
- **Decide** looks diligent while dropping a real bug. If the code settles the claim it is a fault, and
  belongs as Apply or Reject; `Decide` is only for a comment that asks to change the author's decision.
- **Already Addressed** must cite the line that already contains the fix.
- **Defer** and **Ask** need the reason they are not settled here. An `Ask` states the exact unknown; a
  `Defer` states what scope the comment falls outside. An `Ask` a probe could settle names the probe.

Record one clause on the report row, so a reader sees the verdict survived a challenge; a verdict that
flips keeps its new value and the clause says what flipped it:

```
| 3 | path/to/file.ts:120 | @who | Reject · 4 | — | Not changing this: … | refuted: no — the guard is absent at `path/to/file.ts:120` |
```

## An unsettled thread names its probe

The probe lifecycle is the `crew-probing` skill's; a thread changes only this. The claim under test is
the comment, and the probe measures whether it is right about this code: it exercises the entry point
the comment names, and the observed value decides between `Apply` and `Reject`. It answers the fault
question, never the decision question. Beside the shared score-of-3 trigger, a verdict below
`ACTED_CONFIDENCE` and one that would render `Ask` each get a probe first.

The analysis has no shell, so it runs no probe: the thread stays `Ask` and the plan names the probe
(the claim, the entry point, the command), which the main session runs with the user's approval. After
it: a confirmed comment is `Apply` with the measurement behind the edit; a refuted one is `Reject`,
the reply citing the observed value; a probe that cannot run or settle it leaves `Ask`, saying why.

## Reporting the run

The report goes out even when nothing could be applied: a run that proposes no edit still evaluated
every such thread, and a zero count is the answer.

- **Outdated threads** (`isOutdated: true`, `isResolved: false`) are read-only: no edit, no
  resolution. List them in a table of their own, `| # | File | Reviewer | Note |`, each noted
  `Outdated — verify the concern still applies.`
- **A reply a cell cannot hold** (one with a `|`, or a second line) goes in a fenced block beneath the
  table, labelled with its `#`, and its cell reads `see below`.
- **Summary line**, counts only, under the table:
  `N apply / N adapt / N decide / N reject / N ask / N defer / N addressed`.
- **Journal draft**, under the summary, only when the run produced a non-derivable lesson: what a
  reviewer caught that the change missed, and why it generalises; a `Decide` thread says so. Show the
  title (`PR review: <PR title>`) and one to three paragraphs, or `journal: none`.
