# Plan: [title]

## Summary
[1-2 paragraphs: what this changes and why. Problem, scope, and goal in prose. Link to the issue or
PR if there is one.]

Out of scope: [adjacent work a reader might expect — one-phrase reason each]

## Open questions
- [NEEDS CLARIFICATION: question — what breaks if guessed wrong] [Delete this section when empty. A
  plan with open items is a draft.]

## Decisions
[When the design step did not run, replace the lines below with `no fork: <why>`; add `; no recall
ran` when no memory tool was available.]
- Chosen: [option, one-line reason]. Rejected: [option, one-line reason each]
- Invariant: [constraint] — confirmed | edited | added | proposed, unconfirmed, [one-line reason]

## Acceptance criteria
- [ ] WHEN [trigger or input] THEN [observable outcome] — verify: `[command]`
- [ ] [Structural constraint: boundary, API surface, or pattern] — verify: inspect `[path]` for
  [what]
- [ ] Non-regression: [existing behavior X preserved] — verify: `[command]`

## Verification
[Keep only the layers that apply; each is a runnable command.]
- unit: `[command]`
- integration: `[command]`
- e2e: `[command; a frontend feature gets one golden-path e2e from the first group, so elcap review can run it]`
- validation: `[lint, type-check, or other validation command]`

## Tasks
[Step 3 of the skill says when to split. A single-module plan keeps one list and drops the three
phase lines and the checkpoint.]

**Phase 1: skeleton.** Types, schema, interfaces and signatures only; bodies are `TODO` stubs.
Implement Phase 1 only.

- [ ] 1) [Task name]
  - [What to change, which files. 1-3 sentences.]
  - Verify: `[command]` or "inspect: [what to check]"

checkpoint: stop here and show the skeleton. The go is a later message from the owner saying to
continue; approving this plan is not the go.

**Phase 2: logic.** Start only after that go; otherwise report that the checkpoint is pending.

- [ ] 2) [Task name]
  - [What to change, which files.]
  - Verify: `[command]`

## Briefing
[Delete this section when Decisions says `no fork`.]
After the last task, close your final message to the owner with `briefing:`, placed after the
verification report: the decisions made and the alternatives rejected, one line each; at most 3
`file:line` spots to inspect, the riskiest first; and at most 3 assumptions under which the design
breaks. The report at the Phase 1 checkpoint carries no briefing.

## After the PR
[Optional. A short label for each check that exists only once a PR is open, for example "Scout suite
passes on stateful classic". Delete when empty.]

## Hints
[Optional. File paths grouped by area. Canonical patterns (5-10 line excerpts) when the implementer
would otherwise guess wrong. Omit if all paths are obvious from the task descriptions.]
