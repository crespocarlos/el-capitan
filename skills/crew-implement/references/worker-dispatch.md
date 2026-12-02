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

## The running worker

`crew_task_prepare` records the scope as `running` with its worker in `.task-id`; the guard hook
reads it, and a worker silent for 6 hours counts as dead, so a crashed builder never blocks the tree
and the next prepare resets its scope. While a worker runs, the orchestrator never changes the
branch of its tree.

## When the run pauses or stops

An autonomous run that pauses or stops (open question, scope change, stacked base, failed report)
records why, once, before the final message:
`crew_task_transition(move="block", task_dir=TASK_DIR, reason="<reason in one line>")`. `crew ls`
shows the line until the next stage writes its own transition.

## The worker prompt

`crew_task_prepare` writes it to `$TASK_DIR/artifacts/builder-<scope>.prompt.md` and returns in
`prompts` the dispatch to send: its header lines and the file's path, which the builder reads. The
file holds the unchecked tasks with their verify lines, `TASK_DIR`, `WORK_DIR`, `RECALLED_PATTERNS`,
the guidance for the files they name, ranked for a builder. With `tasks` (ids such as `T4.6`) it
holds only those and a `SCOPE:` line naming them. The `crew-builder` agent definition owns the
rules, the report shape and the checks, so the prompt carries none of them. Its first line is
`crew-task: <TASK_DIR>`: the subagent-stop hook appends the worker's `agent_end` METRIC to that task
and saves the builder's reply as that task's `REPORT.md`. With `fixes` (`crew review address`), the
prompt is `builder-fix-<n>.prompt.md`: the fixes in place of the tasks, no `crew-task:` line, no
scope recorded, no spec write; the reply returns to that skill.

## Large specs

A spec with many tasks is dispatched in runs: `tasks=[<ids>]` names one run's open ids, and `complete`
names the exact next call for what is still open. A run is one fresh builder; never resume one that
reported. Over commits already on the branch, a `tasks` call naming a subset of the unticked ids is
accepted, and a whole-scope call is refused.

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
