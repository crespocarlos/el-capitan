# Auto-apply

What an auto mode does after the consolidated report is shown: apply every fix without asking, or pause
when one needs the user. One procedure serves the three modes; the table holds what differs.

| | self | changes | idea |
| --- | --- | --- | --- |
| Under review | the branch and pending work | the staged diff | the idea text: pasted, or the latest `## Revised Idea` |
| Sibling check covers | the other changed files of the branch | the other staged files | the whole idea text |
| A fix lands as | an edited, staged file | an edited, staged file | the text under `## Revised Idea` |

## The gate

Pause when a lens requests changes without a `[blocking]` or `[attention]` finding of its own, when a
dispatched lens never answered, or when any emitted finding:

- has no fix (none of its `fix`, `suggestion` and `comment` says what to change), or is `[needs more info]`;
- in self and changes mode, has a fix that would expand or change the approved scope (the user's
  request when there is no spec), change a public contract or schema, touch a file outside the reviewed
  diff, or need a hard-to-reverse or external action;
- in changes mode, has a fix in a file that also has unstaged edits: staging the fix would stage them too.

To pause, apply nothing and say, naming a lens with its clause or reason where a lens is the cause:

> **Auto-apply paused.** N item(s) need input before applying: [list them]. Answer them, then
> ask to address the review to apply the rest.

## Apply

When the gate passes:

1. Apply each finding's fix, reading the file (or the idea text) first.
2. **Sibling check:** for a fix that addresses a pattern, look for structurally identical instances in
   the scope the table names and fix them the same way. In changes mode leave out, and name in the
   summary, a file with unstaged edits.
3. Self and changes mode: run the narrowest check that covers the edits, as the `verification` skill
   says. Repair a fix that breaks it, or undo that fix alone. Then stage the files you fixed, by path
   (`git add -- <file> …`). Never `git add -u` or `-A`: they would stage work the review did not touch.
4. Idea mode: reread the revision once through the attack and acceptance lenses, with no tool call. Fix
   inline any gap or broken flow it introduced. Then output it under `## Revised Idea`, ending with a
   `## Decisions` section: one line per finding not applied, with the reason.
5. Record the outcomes in one `review_record_outcome(review_dir, decisions)` call, one entry per finding,
   with the `fingerprint`, `persona` and `label` that `review_outcomes(review_dir)` lists. An applied fix
   is `fixed`; one not applied or undone is `skipped`, its `reason` starting `edit-failed:`. In self
   and changes mode a `fixed` reason starts `mechanical:` for a rename, formatting, dead code, lint,
   wording or a test of existing behavior, and `call:` for anything else.
6. Output the summary, then the check results and the next action in plain language, naming any check
   that still depends on external state:

   ```
   Auto-applied: N fixes (N blocking, N attention, N nit) across M file(s)
   Sibling fixes: N additional instances fixed
   ```

   Idea mode leaves out the file count and adds `Self-review: clean` or `Self-review: N fixed inline`.

## Loop

An iteration is one apply; the one above is iteration 1. When an apply records a `skipped` fix, stop after its
summary: `Loop paused at iteration N: N fix(es) could not be applied.` and their titles. The next review tells
its lenses not to raise a reported finding again, so it would look clean with the defect in place.

Otherwise, with auto-loop, review the result again (Steps 2 to 6 of `lens-review`, in the same mode) and take
the first row that fits the new report:

| The new report | Do |
| --- | --- |
| The gate pauses it | Stop: `Loop paused at iteration N: N item(s) need input.` and the questions |
| At most 2 findings, all `[nit]` | Stop: `Loop complete: converged after N iteration(s).` and any nit left |
| 3 iterations are done | Stop: `Loop stopped: 3 iterations reached without full convergence. N finding(s) remain.` |
| Anything else | Print `--- Iteration N ---` for the next one, apply, then review again |

Every stop also gives the last check results and the next action.
