---
name: repo-memory
description: "Use when the user asks to remember something for future sessions, record a lesson or preference, draft memory candidates from the journal, or review and clean up stored memory; also at a stopping point after the user states a durable preference or corrects an instruction, a root cause or measured outcome is found, or the same failure repeats."
---

# Memory

Follow the [memory contract](references/contract.md). Every step is an `elcap` MCP tool call.

## Capture

At a stopping point that meets the contract's "What qualifies", draft up to three candidates with
`mem_write(draft=true)` without asking, and write none when nothing qualifies. Promotion needs
the user's approval.

## Add

Asked to remember something: validate the candidate against the write gate. For an approved candidate,
call `mem_write(type, scope, title, body, root, draft=false)`, the claim as `body`. The scope is `global` or a repository's name; a placeholder such as `repo` is refused with the
names it accepts. A `refused` duplicate names the duplicate ids: ask whether to supersede or skip. A
`memory` error: print `warning: memory unavailable`.

## Read, retire

`mem_read(root)` lists the stored units and `mem_read(root, id=...)` prints one. After the
owner approves, `mem_retire(root, id, reason)` retires one; `replaced_by` supersedes it.

## Seed, consolidate

Asked to draft candidates from the journal (seed): follow the seed procedure in the contract. Asked
to review or clean up stored memory (consolidate): call
`mem_consolidate`, which proposes archives and promotions and classifies each inbox draft as
`ADD`, `UPDATE`, `SUPERSEDE`, or `NOOP`; present them and wait for explicit approval before changing
memory: `mem_consolidate(root, apply=true)` archives each proposed unit in its own scope and
lists any it could not under `failed`, with why; `mem_inbox(root, action="import", files=[...])`
imports the approved drafts. A unit filed under the wrong scope moves with `mem_rescope(id,
scope, root)` (`root` the target repository's checkout; `from_scope` when the id is in several),
after the owner approves the move. New journal entries are the `journal-entry` skill's.
