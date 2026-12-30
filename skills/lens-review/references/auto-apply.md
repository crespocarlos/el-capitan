# Auto-apply

What an auto mode does after the consolidated report is shown: address that report in the same
turn, as the `address-review` skill says from its Step 1. This file holds only what auto adds.

## Before the fixes

- When a dispatched lens never answered, or one requests changes with no `[blocking]` or `[attention]`
  finding of its own, apply nothing: the report does not say what is wrong. Say
  `Auto-apply paused:` with the lens and its reason, and the next action.
- The user asked for the fixes before seeing the findings. So also ask about, instead of making, a fix
  that touches a file outside the reviewed diff, and any schema, interface or dependency change its Step 2
  names, also when the review spells it out.
- In changes mode, ask about a fix in a file that also has unstaged edits: staging it would stage them too.

## After the fixes

In self and changes mode, stage the files you fixed, by path (`git add -- <file> …`). Never
`git add -u` or `-A`: they would stage work the review did not touch.

## Loop

Only with auto-loop; plain auto ends with the report of its one run.

An iteration is one run of the above. One that paused, has a question, had a fix fail, or rejected or
deferred a `[blocking]` finding stops the loop: `Loop paused at iteration N:` and the reasons. The next
review tells its lenses not to raise a reported finding again, so it would look clean with the defect in place.

When the report just addressed held only nits, stop: `Loop complete: converged after N iteration(s).`
Their fixes need no second review, and each new one would find a few more. After any other iteration,
review the result again (Steps 2 to 6 of `lens-review`, in the same mode) and
take the first row that fits the new report:

| The new report | Do |
| --- | --- |
| No findings | Stop: `Loop complete: converged after N iteration(s).` |
| 3 iterations are done | Stop: `Loop stopped: 3 iterations reached without full convergence. N finding(s) remain.` |
| Anything else | Print `--- Iteration N ---` for the next one and address the report |

Every stop also gives the last check results, each finding any iteration rejected or deferred with its reason,
and the next action.
