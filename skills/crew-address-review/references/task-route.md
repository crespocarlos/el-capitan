# Task route

Step 4, code mode, for a self or changes review inside a task, and a PR review of the owner's PR with
`root` its worktree ([PR loop](pr-loop.md)). The approved fixes run as one builder batch with one
reply, whatever the row count.

## When it applies

SKILL.md Step 2 decides it, before the Step 3 question, because that question tells the user when the
approved rows go to a builder. Call `crew_task_context(root, task_dir=TASK_DIR)`, or
`crew_task_context(root)` when Step 1 set no `TASK_DIR` (its `task_dir` then becomes `TASK_DIR`). The
route applies only when both hold:

- its `status` is `APPROVED`, `IMPLEMENTING`, or `DONE` with a PR recorded (a `PR: <url>` line in
  its `progress` artifact). That last is the usual owner's PR, shipped by `crew open pr`: `crew_task_prepare`
  reopens the task to `IMPLEMENTING` for the fixes, and `crew review close` moves it
  back to `DONE` once nothing in it is unchecked;
- its `branch` (the task's recorded branch) is the checked-out branch
  (`crew_repo_facts(root, field="branch")`).

Anything else edits inline, as SKILL.md Step 4 says, with the same scoped check: no task
(`state: none`), another branch, someone else's PR, `DRAFTING`, or a `DONE` task closed with no PR.

A small fix is the exception even when both hold: one or two lines in one file, with no behavior
change a test would not already cover. The main session applies it inline and runs the narrowest
check that covers it (the tests of the changed files, lint and format on them).

## Fixes

Edit no source file and write nothing to SPEC.md: a spec specifies an activity once, and a follow-up
neither writes to it nor depends on it. Call `crew_task_prepare(stage="implement", task_dir=TASK_DIR,
fixes=[{"id": "F1", "text": "<fix>"}, ...])`, one entry per approved row in table order. Each text
carries:

- the row's fingerprint, file and line;
- the approved fix (an Adapt row: the drafted fix);
- for a fix that widens or narrows a capability: "sweep <file> for sentences stating <old limit> and
  its paraphrases; fix each", with the file and the old limit filled in
  ([capability sweep](capability-sweep.md)).

Dispatch the one prompt it returns. The builder's reply returns here, to SKILL.md Step 4b, not to
`crew implement`.

## Step 4b: log each row

Read the builder's reply, run the narrowest check that covers the changed files (their tests, lint
and format) in the main session, and make the Step 3b call for each approved row:

- its id is in the reply's `completed` and the check passed: `outcome="fixed"`;
- otherwise: `outcome="skipped"`, a reason starting `edit-failed:` that names the id and the
  builder's error summary.

Call no `complete`, no `verified`, and tick nothing. A failed fix never changes another row's
outcome. Then continue to the Summary.
