---
type: '[feature | bugfix | refactor | chore | docs]'
branch: '[type/short-description, e.g. feat/sigevents-verdict-rename]'
base: '[optional: the parent branch this stacks on; delete the key otherwise]'
issue: '[the GitHub issue URL when the spec starts from one; delete the key otherwise]'
# keep only the layers that apply; each value is a runnable command or a list of them
tests:
  unit: '[command]'
  integration: '[command]'
  e2e: '[command; a frontend feature gets one golden-path e2e from the first group, so crew review can run it]'
  validation: '[lint, type-check, or other validation command]'
---

# Spec: [title]

## Summary
[1-2 paragraphs: what this changes and why. Problem, scope, and goal in prose. Link to issue/PR if
applicable.]

Out of scope: [adjacent work a reader might expect — one-phrase reason each]

## Open questions
- [NEEDS CLARIFICATION: question — what breaks if guessed wrong] [Delete this section when empty. A
  spec with open items cannot be approved.]

## Decisions
[Delete this section when Step 2's design step did not run; write `no fork: <why>` instead.]
- Chosen: [option, one-line reason]. Rejected: [option, one-line reason each]
- Invariant: [constraint] — confirmed | edited | added by the owner, [one-line reason]

## Acceptance criteria
- [ ] WHEN [trigger or input] THEN [observable outcome] — verify: `[command]`
- [ ] [Structural constraint: boundary, API surface, or pattern] — verify: inspect `[path]` for
  [what]
- [ ] Non-regression: [existing behavior X preserved] — verify: `[command]`

## Tasks
[A change that touches more than one module splits its tasks into two phases. A single-module change
keeps one list and drops the phase lines and the checkpoint.]

**Phase 1: skeleton.** Types, schema, interfaces and signatures only; bodies are `TODO` stubs. The run
ends after the last Phase 1 task: implement Phase 1 only, then stop and show the skeleton.

- [ ] 1) [Task name]
  - [What to change, which files. 1-3 sentences.]
  - Verify: `[command]` or "inspect: [what to check]"

checkpoint: pending [the owner changes this to `checkpoint: approved` after reading the skeleton]

**Phase 2: logic.** Start only when the line above reads `checkpoint: approved`; otherwise stop and
report that the checkpoint is pending.

- [ ] 2) [Task name]
  - [What to change, which files.]
  - Verify: `[command]`

## Hints
[Optional. File paths grouped by area. Canonical patterns (5-10 line excerpts) when the implementer
would otherwise guess wrong. Omit if all paths are obvious from the task descriptions.]
