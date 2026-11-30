---
type: '[feature | bugfix | refactor | chore | docs]'
branch: '[type/short-description, e.g. feat/example-project-verdict-rename]'
base: '[optional: the parent branch this stacks on, read by crew open pr; delete the key otherwise]'
issue: '[the GitHub issue URL when the spec starts from one, read by crew ls and the TUI; delete the key otherwise]'
status: DRAFTING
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

## Acceptance criteria
- [ ] WHEN [trigger or input] THEN [observable outcome] — verify: `[command]`
- [ ] [Structural constraint: boundary, API surface, or pattern] — verify: inspect `[path]` for
  [what]
- [ ] Non-regression: [existing behavior X preserved] — verify: `[command]`

## Tasks
- [ ] 1) [Task name]
  - [What to change, which files. 1-3 sentences.]
  - Verify: `[command]` or "inspect: [what to check]"

- [ ] 2) [Task name]
  - [What to change, which files.]
  - Verify: `[command]`

## Hints
[Optional. File paths grouped by area. Canonical patterns (5-10 line excerpts) when the implementer
would otherwise guess wrong. Omit if all paths are obvious from the task descriptions.]
