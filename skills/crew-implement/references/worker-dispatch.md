# Worker dispatch

What the orchestrator does around the builder; Steps 3 and 5 link here. Background launch, the one
retry and messages that arrive mid-run are the `crew-dispatch` skill's. Inputs: `TASK_DIR` (the task
directory) and `WORK_DIR` (the tree the worker runs in, `work_dir` of `crew_task_prepare`).

## Where the worker runs

This tool is project-agnostic, so a worktree is opt-in. The default is a branch off the default
branch in the current checkout (no worktree); a worktree is created only when the user asks for one
or the repo's `AGENTS.md` sets `worktree: true`. `crew_task_prepare` reads that choice (`worktree`,
`here` or `ask`). On `ask` the repo never answered, and it refuses naming the question: ask once per
repo ("Use a worktree for this repo? Default: no") and call it again with `where` set, which records
the answer (a marker and one `WORKTREE:` line in PROGRESS.md) so it is never asked again.

The branch is SPEC.md's `branch:`; when absent derive type-prefix/slug (<=50 chars), confirm it,
and pass `branch`. Here, `crew_task_prepare` checks the checkout first:

- `ok`: it fetches the default branch and cuts the branch from it (or switches to it when it exists).
- `on-feature-branch`: the checkout is already on a non-default branch; it is used as-is. A `branch`
  naming another branch is refused naming both: ask whether to switch first, use a worktree, or drop
  `branch`. A task reopened from DONE for its open PR (`follow-up on <pr>`), on its recorded branch:
  its uncommitted changes are earlier rounds' fixes, which `crew review close` commits; never ask to
  commit them.
- `dirty` (refused, only off a feature branch): uncommitted changes besides the task's own files;
  nothing is switched. Ask once:
  commit them, stash them, use a worktree (`where="worktree"`), or stop. Then follow the answer.

With a worktree it reuses the one holding the branch, else creates `<repo>-<branch>` beside the
checkout from the default branch. A branch with unpublished work: stop and ask before switching.

Either way the orchestrator runs its own git as `git -C <tree> ...` and never changes the branch of a
tree a worker holds, because a checkout under a running worker discards the worker's edits.

## The worker lock

The orchestrator writes the lock at dispatch (Step 5), after the bootstrap, so a setup command never
runs in a locked tree and a failed prepare leaves none: `crew_task_lock(action="write", tree=WORK_DIR,
task=<the task id, TASK_DIR's last segment>)`. The builder removes it on exit, and the orchestrator
removes it (`action="remove"`) as soon as a worker returns or fails, so a crashed builder never leaves
the tree denied for 6 hours.

While the lock is fresh (younger than 6 hours) the guard hook's worker-tree rule denies `git
checkout`, `git switch`, `git restore` and `git reset --hard` in that tree, whether run from it, as
`git -C <path>` or after a leading `cd <path> &&`. A stale lock (a worker that died) allows them. The
denial gives the lock's age and says to ask the user before removing the lock. The guard is defence
in depth; on a harness without hooks it is advisory. The builder is exempt from its own lock through
`CREW_WORKER_TASK` (its agent definition says how).

## When the run pauses or stops

An autonomous run that pauses or stops (open question, scope change, stacked base, rejected report,
blocked gate) records why, once, before the final message:
`crew_task_transition(move="block", task_dir=TASK_DIR, reason="<reason in one line>")`. `crew ls`
shows the line until the next stage writes its own transition.

## The worker prompt

`crew_task_prepare` writes it to `$TASK_DIR/artifacts/builder-<range>.prompt.md` and returns in
`prompts` the dispatch to send: its header lines and the file's path, which the builder reads. The
file holds the unchecked tasks with their verify lines, `TASK_DIR`, `WORK_DIR`, `RECALLED_PATTERNS`,
`TASK_RANGE`, and the guidance for the files they name, ranked for a builder. With `tasks` (ids such
as `T4.6`, the tasks of one PR) it holds only those and a `SCOPE:` line naming them, as the run's one
batch, and no `TASK_RANGE`; a scope of more than three tasks (split it into runs) or holding part of
an atomic group is refused. The `crew-builder` agent
definition owns the rules, the report shape and the verification commands, so the prompt carries
none of them. Its first line is `crew-task: <TASK_DIR>`: the
subagent-stop hook appends the worker's `agent_end` METRIC to that task and saves the builder's reply
as that task's `REPORT.md`. A `TASK_RANGE: <first>-<last>` line (task ids, `T4.1-T4.6`) right under
it makes the reply a part report, and `TASK_RANGE: <first>-<last> final` both the part report and
`REPORT.md`.

## Batching for large specs

`crew_task_prepare` splits the unchecked tasks by task id, in spec order, into consecutive batches of
at most three (`BUILDER_MAX_TASKS`), never ending one inside a declared atomic group. An unlabelled task's id is its position (`T1`, `T2`, the next free number when a label holds
it). To declare a group, write a `>` note that lists the
task ids (`> T4.6, T4.7 and T4.8 are atomic`). Prepare reads every id and bare number outside
parentheses as a member (parenthesized text is prose), and its summary names each group it read
(`atomic: T5-T7`). It refuses, before it writes anything, a group of more than three tasks, and a
note that says atomic and names an unknown task, a single task, or a range between dotted ids: show the refusal to the user, fix the note with their
approval, and call prepare again. This is the one statement of the rule; other files point here.
One prompt and one new builder run per batch, in order: a saved report belongs to its builder's agent
id, and the save is refused for a second report from the same agent, so never resume a builder that
reported. Launch the next batch only after the
previous batch's part report is saved and reports no failed task: the first line of
`crew_task_context(root, artifacts="report")` is `(from <file>)`, and it must name the part report of
the batch just run (`REPORT.part-<first>-<last>.md`). A missing or older file means no saved report:
stop, as for a failure. On a failure, stop and go to Step 6 with that part report. The final batch runs the Completion Protocol and returns the merged report,
which is saved as its part report and as `REPORT.md`.

## Recording the branch

`crew_task_prepare` records the branch actually being implemented, and its checkout, in `.task-id`
(keeping the drafting branch in `spec_branch`). The spec is drafted on one branch and implemented on
another, and task resolution matches either: without this every later `crew` command in the worktree
resolves no task and silently skips its gates.

## The stage cost line

Under Claude Code the `agent_end` entries make the stage's cost line, so `tokens_reported=unknown` is
enough. Elsewhere tokens exist only in the harness, so record what it reported when the workers
finish: `crew_task_log(task_dir=TASK_DIR, metric=["stage_end", "stage=implement", "workers=<n>",
"tokens_reported=<n|unknown>"])`. It validates the keys and answers `implement: 3 workers, 410k
tokens`; show that line in the handoff. Use `unknown` when the harness gives nothing, never an
estimate. `crew ls` lists every task's cost lines; a review's are recorded by `crew_review_finish`.
