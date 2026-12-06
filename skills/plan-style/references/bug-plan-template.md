# Plan: [title]

## Summary
[What's broken and the minimal fix boundary. Link to the issue.]

Reproduction: [steps or failing command] Current behavior: [what happens] Expected behavior: [what
should happen] Unchanged behavior: [adjacent behavior the fix must not alter] Out of scope:
[adjacent work — one-phrase reason each]

## Open questions
- [NEEDS CLARIFICATION: question — what breaks if guessed wrong] [Delete this section when empty.]

## Acceptance criteria
- [ ] WHEN [reproduction] THEN [expected behavior] — verify: `[regression test command]`
- [ ] Non-regression: [unchanged behavior preserved] — verify: `[command]`

## Verification
[Keep only the layers that apply; each is a runnable command.]
- unit: `[command]`
- validation: `[lint, type-check, or other validation command]`

## Tasks
- [ ] 1) Add a failing regression test
  - [Test file and the reproduction it encodes.]
  - Verify: `[command]` fails before the fix
- [ ] 2) [Fix]
  - [What to change, which files. Stay within the reproduction path.]
  - Verify: `[command]` passes

## After the PR
[Optional. A short label for each check that exists only once a PR is open. Delete when empty.]

## Hints
[Optional. File paths, stack traces, canonical patterns.]
