# Acceptance criteria and decisions

How a plan words a criterion and a decision. An issue filed from a plan words the same two things in
the `crew-create-issue` skill's own forms; invoke that skill by name, and keep its meaning the same.

## Criteria

A criterion is an outcome a reader can check, not a step to take. Good: "an export of one row reports
one row". Bad: "change the export to count rows".

- Write behavior as `WHEN <trigger> THEN <observable outcome>` and name the check: a command, or a
  file plus what to inspect.
- Structural constraints (boundaries, API surface, pattern reuse) and non-regression items are
  criteria too.
- A check that exists only after a PR opens is not a criterion: list it under `## After the PR`, as
  a short label.

## Decisions

Word a decision under `## Decisions` as what was chosen, what was rejected, and a one-line reason.
Record each invariant as `confirmed`, `edited`, `added` or `proposed, unconfirmed`, with its reason.
