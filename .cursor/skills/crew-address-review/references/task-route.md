# Task route

Step 4, code mode, for a self or changes review inside a task. The builder applies the approved fixes
with its own verification and report, which an inline edit does not give.

## When it applies

SKILL.md Step 2 decides it, before the Step 3 question, because that question tells the user when the
approved rows become spec tasks. Call `crew_task_context(root, task_dir=TASK_DIR)`, or
`crew_task_context(root)` when Step 1 set no `TASK_DIR` (its `task_dir` then becomes `TASK_DIR`). The
route applies only when both hold:

- its `status` is `APPROVED` or `IMPLEMENTING`;
- its `branch` (the task's recorded branch) is the checked-out branch
  (`crew_repo_facts(root, field="branch")`).

Anything else edits directly, as SKILL.md Step 4 says: no task (`state: none`), another branch, a PR
review, `DRAFTING` or `DONE`. A `DONE` task already has its PR open, and `crew implement` refuses a
`DRAFTING` one, so a task line added there would never run.

## Task lines

Edit no source file. Under `## Tasks` in `TASK_DIR`'s `SPEC.md`, add one unchecked task per approved
row, labelled `T<n>:` with `n` above the highest `T<n>` id in the file, numbering the rows in table
order. `crew implement` selects tasks by these labels, so an unlabelled line would get a positional
id that `tasks=` may not match. Each line carries:

- the row's fingerprint, file and line;
- the approved fix (an Adapt row: the drafted fix);
- for a fix that widens or narrows a capability: "sweep <file> for sentences stating <old limit> and
  its paraphrases; fix each", with the file and the old limit filled in
  ([capability sweep](capability-sweep.md)).

Then proceed immediately to `crew implement` with `tasks=<the new ids, space-separated>`. Its Step 6
returns here, to SKILL.md Step 4b, instead of ending on its trailer.

## Step 4b: log each row

Read the ticks straight from SPEC.md, not from the report check, which refuses after a failed build:
`crew_task_context(root, task_dir=TASK_DIR, artifacts="ticked")` returns the task ids SPEC.md ticks.
For each approved row, make the Step 3b call:

- its `T<n>` is ticked: `outcome="fixed"`;
- otherwise: `outcome="skipped"`, a reason starting `edit-failed:` that names the task and the
  builder's error summary.

When the read itself fails, log every row not yet logged `skipped`, with an `edit-failed:` reason
naming that error. Each row is logged from its own task, so one failed fix never changes another
row's outcome. Then continue to the Summary.
