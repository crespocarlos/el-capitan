---
type: bugfix
branch: '[bugfix/short-description]'
issue: '[the GitHub issue URL when the spec starts from one; delete the key otherwise]'
status: DRAFTING
# keep only the layers that apply; each value is a runnable command or a list of them
tests:
  unit: '[command]'
  validation: '[lint, type-check, or other validation command]'
# Delete when empty. Labels for checks that exist only after a PR opens are informational:
# they store no result or evidence and do not block DONE.
# post_pr: ["Scout suite passes on stateful classic"]
---

# Spec: [title]

## Summary
[What's broken and the minimal fix boundary. Link to issue.]

Reproduction: [steps or failing command] Current behavior: [what happens] Expected behavior: [what
should happen] Unchanged behavior: [adjacent behavior the fix must not alter] Out of scope:
[adjacent work — one-phrase reason each]

## Open questions
- [NEEDS CLARIFICATION: question — what breaks if guessed wrong] [Delete this section when empty.]

## Acceptance criteria
- [ ] WHEN [reproduction] THEN [expected behavior] — verify: `[regression test command]`
- [ ] Non-regression: [unchanged behavior preserved] — verify: `[command]`
<!-- Put PR-only checks in `post_pr`, not as acceptance-criteria checkboxes. -->

## Tasks
- [ ] 1) Add a failing regression test
  - [Test file and the reproduction it encodes.]
  - Verify: `[command]` fails before the fix
- [ ] 2) [Fix]
  - [What to change, which files. Stay within the reproduction path.]
  - Verify: `[command]` passes

## Hints
[Optional. File paths, stack traces, canonical patterns.]
