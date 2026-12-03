---
name: crew-memory
description: "Use when the user asks to add a durable lesson to memory, draft candidates from the journal, or consolidate the inbox, or says 'crew memory add <text>' or 'crew memory seed|consolidate'; also at a stopping point after the user states a durable preference or corrects an instruction, a root cause or measured outcome is found, or the same failure repeats."
---

# Memory

Follow the [memory contract](references/contract.md). Every step is a `crew_*` tool call.

## Capture

At a stopping point that meets the contract's "What qualifies", draft up to three candidates with
`crew_mem_write(draft=true)` without asking, and write none when nothing qualifies. Promotion needs
the user's approval.

## Add

`crew memory add <text>`: validate the candidate against the write gate. For an approved candidate,
call `crew_mem_write(type, scope, title, body, root, draft=false)`, the claim as `body`. The scope is `global` or a repository's name; a placeholder such as `repo` is refused with the
names it accepts. A `refused` duplicate names the duplicate ids: ask whether to supersede or skip. A
`memory` error: print `warning: memory unavailable`.

## Seed, consolidate

`crew memory seed` follows the seed procedure in the contract. `crew memory consolidate` calls
`crew_mem_consolidate`, which proposes archives and promotions and classifies each inbox draft as
`ADD`, `UPDATE`, `SUPERSEDE`, or `NOOP`; present them and wait for explicit approval before changing
memory: `crew_mem_consolidate(root, apply=true)` archives each proposed unit in its own scope and
lists any it could not under `failed`, with why; `crew_mem_inbox(root, action="import", files=[...])`
imports the approved drafts. A unit filed under the wrong scope moves with `crew_mem_rescope(id,
scope, root)` (`root` the target repository's checkout; `from_scope` when the id is in several),
after the owner approves the move. New journal entries are `crew log`'s.
