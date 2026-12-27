---
name: probing
description: "Use when a claim about behavior (a review finding, spec claim or PR thread) cannot be settled by reading code and needs a throwaway experiment: when to probe, the probe's five steps, scoring on the measurement, and who runs it."
---

# Probing an unsettled claim

The lifecycle of a probe, held once. A consumer adds only what its mode changes and names this skill
for the rest.

## Why probe

A claim you cannot settle is not one you should hand to a human as a question. It is a suspicion: it
points at something real and you cannot see whether it is. Guessing in either direction is the
failure: a wrong fix costs a round trip, and a doubted finding resolved as "handled" tells the
author work was done that nobody stood behind. Run the code the claim is about, look at what it
actually produces, and let the measurement set the score.

## The trigger

Probe a claim scored below 3, the floor a `[blocking]` or `[attention]` needs, or one you are
genuinely torn between. What the uncertainty is about decides the probe, not whether you run one:

- **what the code does at runtime** (a rendered expression, a value after a skipped step, a query's
  rows, a branch taken): write a throwaway test that exercises the entry point the claim names.
- **what a fixture or test actually asserts**: run that one test file and read the failure or pass.
- **what a helper or schema accepts**: call it from a throwaway test with the input the claim
  describes, and observe the result or the error.
- **what a caller does with the value**: a repro through the public entry point, not an inspection
  of the implementation.

Skip the probe only when it is infeasible, not when it is inconvenient: a missing dependency tree, a
harness needing a live cluster, a package that cannot build. Say which, keep the claim open, and name
what would have to change to settle it.

## The probe

The smallest throwaway artifact that answers the one question, in the package that owns the
behavior, through the interface the claim names, not a copy of its internals.

1. Record `git status --porcelain`, then write the artifact beside the package's existing tests, named
   so it cannot be mistaken for a real one.
2. Reproduce the claim's conditions exactly: the skipped step, the absent field, the empty result,
   the unusual input. One question per probe; a probe answering three settles none of them clearly.
3. Run it with the package's own command under whatever elevation the harness needs. A sandbox
   refusal is a probe failure, not a result. Stop after three attempts.
4. Record the command, the expression or call, and the observed output verbatim.
5. **Delete it, whatever happened**: a probe that could not run, was interrupted or ran out of attempts
   is deleted too. Then compare `git status --porcelain` with the first reading. Identical output is
   the rule, not empty output, because the tree you probe in may already hold the edits under review;
   a path-scoped diff would miss a snapshot or cache directory the run wrote.

The probe is the only write evaluation makes, and it is gone before the report in every outcome. A
probe worth keeping is proposed as a test in the edit it supports, through the approval gate.

## Scoring on the measurement

The observed value is the evidence, so it sets the score in either direction: a measurement that
confirms the claim outranks a reading that merely suggests it, and one that refutes it settles the
claim the other way.

- **Confirmed**: keep the claim, with the measurement supporting the edit.
- **Refuted**: drop the claim or relabel it, citing the observed value instead of reasoning about what
  the code would do. Only a refuting probe may lower a score.
- **Not run, or not settled**: the claim keeps its score and states what stopped the probe, as a
  question. Narrow the probe when it ran and answered something else. "Cannot verify here" with its
  reason is an answer; a run that did not execute is never reported as though it had.

Quote the expression or call, the observed output and the command, then the conclusion. State the
limit in the same breath: a probe covers the case it built, not the whole workflow, the stored record,
or the call path around it.

## Who probes

- **A review's findings:** a persona cannot run code, so `review_finish` collects every unsettled
  finding and returns one prompt for one `reviewer-probe` run carrying them all. Send it verbatim; the
  hook saves the reply, and the next `review_finish` applies each outcome to its finding's score. When
  the probe cannot run here, finish with
  `probe_skipped="<no-runtime|no-network|external-service>: <detail>"`, and each of those findings stays
  `[needs more info]`. Tell the user when the worker's reply says the tree `did not restore`: no tool
  reports it.
- **A PR review** probes only the owner's own branch, in a throwaway worktree at the PR head; the
  conditions are in `lens-review`'s PR review mode.
- **Anything else** (a PR thread, a claim in your own work): the main session runs the probe itself.
