---
name: crew-implement
description: "Only when the message starts with 'crew implement', or crew-router's plain-request exception routes a request here: orchestrate implementation of an approved SPEC.md."
---

**Workflow**: build | **Stage**: implement

# crew-implement

Orchestrate implementation of an approved SPEC.md. Handles setup, gates, and user interaction — then
launches the implementation worker for the heavy lifting.

## Workflow

### Step 1: Resolve task state

When the user's message names a file ending in `SPEC.md` or `spec.md`, pass its directory as
`task_dir`; otherwise call `crew_task_context(root,
artifacts="task_id,spec,progress,report,handoff", max_chars=4000)`. Its `task_dir` is `TASK_DIR`. With `state: ok`, use the returned artifacts to
resume; do not assume a spec, progress log, report, or handoff exists. An error means the repo state
is unreadable (detached HEAD, no `origin` remote), so every gate below would silently skip: report it
and stop.

### Step 2: Gate check

With `state: none`, call `crew_task_list(root, status=["APPROVED", "IMPLEMENTING"])` and present the tasks,
newest first, as a table of #, repo, slug, status and progress:

> "Found these specs: [table] — Which one? (or run `crew spec` to draft a new one)"

When the user picks one, its directory is `TASK_DIR`. With none, stop: "No specs found. Run `crew
spec` first to draft one."

If the status is `DRAFTING`, stop: "The spec hasn't been approved yet. Get approval before
implementing." If it is `ON-HOLD (… was <status>)`, say to set Status back to the `was` value to
resume. If it is already `IMPLEMENTING` with completed tasks, you're resuming: say which tasks are
done and which remain.

### Step 3: Prepare

One call, from the checkout the spec was drafted in, does the setup:
`crew_task_prepare(root, stage="implement", task_dir=TASK_DIR, where=<"worktree"|"here", when known>,
branch=<name, when not the spec's>, tasks=<this PR's task ids for a program spec, or the one task a
routed plain request implements>)`. In order it settles where the worker runs, cuts or keeps the
branch (default: the spec's `branch:`) or creates the worktree, marks the task `IMPLEMENTING`, logs
`implement_start` and `stage_start`, writes `BASELINE.diff` once (`crew commit` reads it for
out-of-scope edits), recalls memory, and returns `work_dir` (`WORK_DIR`), a `summary`, the builder
`prompts`, and `steps`, one per open task the prompts cover, keyed by its id; it writes no lock. A `refused` error is a decision for the user (the worktree question, a
dirty tree, another branch than the checked-out one, an atomic note it cannot read, an unapproved spec):
ask it the way [worker dispatch](references/worker-dispatch.md) says, then call again. A `failed`
error is a failed step: report it and stop.

### Step 4: Bootstrap dependencies

Read the repo's `AGENTS.md` (or `CONTRIBUTING.md`) for a setup command and run it in `WORK_DIR`.

### Step 5: Launch worker

Launch the `crew-builder` agent type as a background subagent, per the `crew-dispatch` skill, with a
prompt from `prompts`, unchanged; paste none of crew-builder's rules into it. The dispatch result's
harness-provided agent or session identity is required before it may edit: write the worker lock and
task-owned worker session with `crew_task_lock(action="write", tree=WORK_DIR, task=TASK_DIR,
task_dir=TASK_DIR, harness=<harness>, agent_id=<id>, session=<session>)`. Several prompts are
batches, dispatched in order ("Batching for large specs").

### Step 6: Handle results

A run that `crew review address` started ends by returning to its Step 4b, in place of the handoff,
the `next:` line and the trailer below: once the tasks pass and verify hands off, or once the user
has answered a failed task or a verify that did not pass.

Read the worker's `## Verification Request` first. It is not a builder report and has no checklist
or reconciliation evidence. Start task-owned final verification in the background with
`crew_task_verify(repo=WORK_DIR, task_dir=TASK_DIR, action="start")`. Poll
`crew_task_verify(repo=WORK_DIR, task_dir=TASK_DIR, action="wait", wait_timeout=<bounded seconds>)`;
repeat bounded waits while the result is `running`. Its worker still owns the result, including after
a timed-out wait: do not check a report, reconcile, hand off, resume the builder, or branch on a
verdict until a wait returns a final result.

When the result is final, inspect it before resuming the builder. A failed or not-verified result
blocks and is shown to the user. If it identifies missing named gates, run only those with
`crew_task_verify(..., only=<names>)`, then start and consume full verification again so
`gates.json` is complete and final. Resume the same builder with the finalized `gates.json` digest,
HEAD SHA, content-tree digest, and gate lines; it returns the structured evidence report.

The resumed worker's final reply is the report itself, from `## Implementation Report` on, and the
subagent-stop hook saves it as `REPORT.md` (a batch: its part report). Only when
`crew_task_context(root, artifacts="report")` has no report after the worker stops is the save
yours: `crew_task_report(task_dir=TASK_DIR, action="save", reply=<the reply, unchanged>,
agent_id=<the worker's agent id>)`, a batch adding `task_range="<first>-<last>"` and the final one
`final=true`. Preserve this fallback; a report whose gates differ from the run's is still saved with
a WARN line in PROGRESS.md.

After capture, call `crew_task_report(task_dir=TASK_DIR, action="reconcile", repo=WORK_DIR)`.
Its per-claim decisions are the completion authority: mark only task steps whose decisions are
accepted, name rejected decisions, and stop on any unresolved item. A batch's part report records
completed and remaining task IDs in its provenance; launch the next batch only after its claims are
accepted. With neither a saved report nor a reply with that heading, tell the user the worker
finished without a report; never infer completed work from an incomplete reply.

**All tasks passed:**

0. Confirm reconciliation accepted every task in this run. A rejected or unresolved decision blocks
   the handoff; do not treat a report, a gate pass, or a worker claim as completion on its own.
1. Run every gate once, after the last batch, with no tier (a pass on an unchanged tree is reused):
   `crew_task_verify(repo=WORK_DIR, task_dir=TASK_DIR)`, and act on its `verdict`: `pass` hands off;
   `failed` blocks (show the gate lines, do not hand off, ask); `not_verified` is neither a failure
   nor a pass (show its first line and ask once whether to hand off; a partial mirror is not verified
   even when every gate passed); `running` means wait and call again; `error` means verify itself
   failed (show its lines, do not hand off, ask).
2. Log the completion: `crew_task_log(task_dir=TASK_DIR, metric=["implement_complete", "result=ok"])`.
3. **Draft memory candidates** per [completion handoff](references/completion-handoff.md): zero to
   three, each with `crew_mem_write(draft=true)`, without asking. Nothing is stored here; `crew open
   pr` asks the one closing question.
4. **Tell the user**, because the next stages need the tree and the status:
   > "All tasks done. Status stays `IMPLEMENTING` until the PR is opened."
   > "Working directory: `<WORK_DIR>` — run tests from there."

   After a `tasks` run, replace "All tasks done" with the tasks this run finished and the open tasks
   left in `## Tasks`. The PR is ready only when none is left, or the spec is a program and this scope
   was the rest of this PR's tasks. Otherwise opening the PR now would ship part of it: end with a
   `next:` line naming the scoped command (`crew implement` with `tasks=` the open ids this PR still
   needs), then the trailer at the end of this file.
5. **Chain.** When the trailer's `crew_next_step` answer has `chain: true`, invoke that command's
   skill at once instead of printing the trailer; the chained skill ends with its own trailer.

**Some tasks failed:**

1. Show the user which tasks failed and the error summaries from the report.
2. Ask: "Want to retry the failed tasks, skip them, or stop here?"
   - **Retry** → re-launch the worker with only the failed tasks
   - **Skip** → proceed to diff-check with partial implementation
   - **Stop** → leave the task IMPLEMENTING for later resumption

## Rules

- Never start the worker without an approved SPEC.md.
- The skill handles every user interaction; the worker is non-interactive.
- Surface worker failures to the user with options.
- Tests the run adds follow the `crew-testing` skill.
- **Stop after all tasks pass.** Never commit, push, or create a PR; output the Step 6 handoff
  (or its chain) before stopping (a run `crew review address` started returns to it instead). Committing and opening the PR belong to `crew open pr` (`crew_task_ship`), after
  the owner approves the PR.
- **Code changes follow crew-builder's protocol**, through the subagent, never ad hoc. The
  orchestrator handles setup and verification.

## Plain-language gates

Use plain language, without compressed summaries, at each gate checkpoint:

- Before surfacing worker failures — state what failed and what the user's options are plainly; do not compress error messages or file paths
- When a task's verify command fails three times — report the failure in full detail without compression (three-failure stop rule)

Continue once the user provides direction.

> Next: <the `next` of `crew_next_step(root=WORK_DIR, task_dir=TASK_DIR, stage="implement")`; with failed tasks, `stage="implement-failed"`>
