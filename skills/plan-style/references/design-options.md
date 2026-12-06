# Design options and invariants

Read this when Step 2's trigger holds. The point is that the owner makes the design call, not that the
plan gets longer: a plan that names one solution leaves the owner approving a document, not choosing
a direction.

## Recalled memory

Never cite a memory you did not get. Use a recalled decision (Step 1 of the skill) to drop an option
the owner already turned down, or to seed an invariant, and cite it inline on the option or invariant
it shaped as `[mem:<id>, <age>]`. Cite only what shaped something. Do not draw the option again "with
and without" it.

## Options

Present 2-3 approaches, each with: what it changes, what it costs, how it fails (the failure mode a
reviewer would look for first), and what it rules out later. Name the one you recommend and why in a
sentence. When only one approach is viable, say so and why the others fail; do not invent a second.
Ask the owner to pick before proposing invariants: they depend on the approach, and a changed
approach changes them.

## Invariants

For the chosen approach, propose 3-5 candidate invariants: constraints the change must keep (a data
boundary, an API contract, a security rule, a performance ceiling). Each is a check the owner can
verify, not a preference. Flag the one most likely to be wrong or costliest if wrong, and say what
would show it.

The owner answers explicitly on the flagged invariant (confirm, edit or replace it) and may edit or
add others; the rest are confirmed as a group. Record each under `## Decisions` with its state, as
the [decision rules](acceptance-criteria.md) say. With no owner reply, record them as `proposed,
unconfirmed` and list that under `## Open questions`: the plan is then a draft.
