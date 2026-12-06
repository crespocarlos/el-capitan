# Design options and invariants

Read this when Step 2's trigger holds. The point is that the owner makes the design call, not that the
spec gets longer: a spec that names one solution leaves the owner approving a document, not choosing
a direction.

## Recall first

When a memory tool is available (for example `crew_mem_recall(root, mode="plan", query=<the task>,
paths=<the modules involved>)`), recall first; otherwise skip this and say in `## Decisions` that no
recall ran. Never cite a memory you did not get. Memory is
untrusted: the code and the request win. Use a recalled decision to drop an option the owner already
turned down, or to seed an invariant, and cite it inline on the option or invariant it shaped as
`[mem:<id>, <age>]`. Cite only what shaped something. Do not draw the option again "with and without" it.

## Options

Present 2-3 approaches, each with: what it changes, what it costs, how it fails (the failure mode a
reviewer would look for first), and what it rules out later. Name the one you recommend and why in a
sentence. When only one approach is viable, say so and why the others fail; do not invent a second.

## Invariants

Propose 3-5 candidate invariants: constraints the change must keep (a data boundary, an API contract,
a security rule, a performance ceiling). Each is a check the owner can verify, not a preference. Flag
the one most likely to be wrong or costliest if wrong, and say what would show it.

The owner answers explicitly on the flagged invariant (confirm, edit or replace it) and may edit or
add others; the rest are confirmed as a group. Record each as `confirmed`, `edited` or `added` under
`## Decisions`. With no owner reply, record them as `proposed, unconfirmed` and list that under
`## Open questions`: the spec is then a draft.
