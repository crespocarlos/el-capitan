---
name: verification
description: "Use when asked to verify, check or prove a change works, and before reporting an edit, implementation, review fix or PR-thread fix as done: picks and runs the smallest applicable checks and reports pass, fail or unverified."
---

# Verification

Run the checks that prove the current change, without requiring a task record or workflow stage.
Use the repository's declared command when one exists, then the tests covering changed files, lint
and formatting, and a no-emit type check when the project has one.

## Inputs

- changed paths and the public behavior changed;
- the repository guidance nearest to those paths;
- an optional task `verify:` command or acceptance criterion.

## Method

1. Inspect the changed paths and identify the lowest-layer test for each changed behavior.
2. Run the named verification command, or the applicable repository check when none is named.
3. Run focused tests, lint and formatting for the changed paths.
4. Report each command as pass, fail, or skipped with the reason and the relevant failure output.

Do not invent a result for an owner-run, network, credential, or live-harness check. Record it as
`unverified` with the exact input needed to run it.

## Output

`status` is `failed` when any check failed, `unverified` when none failed but a changed behavior has no
check that ran, and `passed` otherwise. Return:

```text
status: passed | failed | unverified
checks:
- <command> — pass | fail | skipped — <reason>
unverified:
- <owner-run input and how to run it>
next:
- <plain-language action derived from the checked facts, when one remains>
```

The skill is independently callable for a plain edit, an implementation task, a review fix, and a
PR-thread fix. It does not invoke a stage command or require a handoff trailer.
