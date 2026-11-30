# Dashboard

A terminal view of your tasks, their PRs and the agents running for them. It reads the same data as
`crew ls` and `crew report`, writes only its GitHub cache, and never calls a model.

## Run it

From the repository root:

```bash
uv run --group tui python -m crew.tui.crew_tui           # the dashboard (needs Textual, the tui group)
uv run python -m crew.tui.crew_tui --once                # the same views as text, without Textual
~/.agent/bin/crew-ls.py --watch                          # the task table, no dependency at all
```

Textual is never installed into `~/.agent/venv`.

## The tabs

| Tab | Shows |
|---|---|
| `1 Ongoing` | Every open task, BLOCKED and TAMPERED first. `enter` expands a task into one row per spec phase or PR, with a progress bar. |
| `2 Tasks · PRs · Issues` | Every task, DONE included, with its issue and one cell per PR (`#52 ✓merged landed`, `#56 ●open CI✗`). |
| `3 Runs` | Open stages, worker locks, live agents, and standalone `crew review PR` and `crew resolve PR` runs with their progress (`lenses 3/4`, `threads 1/3`, `tasks 2/12`). |

A spec phase is a `### Phase N` heading under `## Acceptance criteria` with its `**Phase N**` task
group under `## Tasks`; either names the phase's branches in backticks.

Columns worth knowing:

- **Activity:** `running <stage>` while an agent, a worker lock or a recent start shows it,
  `quiet <stage>` for up to 6 hours, then `idle 3d`.
- **TOKENS:** new tokens (input, output and cache writes) the task's agents used, or `~259k` when
  only the orchestrator's reported figure exists.
- **LIVE:** what running agents have used so far, read every 1.5 s from their transcripts.
- **LANDED:** whether each merged PR reached the default branch, computed in the repository's local
  clone.

GitHub is read in one GraphQL call every 6 minutes and on `R`, cached in
`~/.agent/state/tui-github.json`. The header says how fresh the facts are.

## Keys

`?` shows every key, and the footer shows the keys the selected row takes. The common ones: `1` `2`
`3` switch tabs, `r` refreshes, `/` filters, `o` `O` open the PR and the issue, `y` `Y` copy the PR
URL and the task path, `p` toggles the detail pane, `c` shows the cost report, `ctrl+p` opens the
palette.

`s` on an Ongoing task lists the state moves the task allows (approve, start, mark done, close as
done, blocked) and shows the exact `crew-task.py` command. `enter` approves it, `esc` cancels, and
`L` shows each command's output. This is the only way the dashboard changes task state.

## Which repositories

The dashboard, `crew ls` and `crew report` list the same repositories. Without `--repo` they read
`ls.repo` in `~/.agent/config.json`:

| Value | Lists |
|---|---|
| `here` (default) | The repository around the current directory, or every one outside a repository |
| `all` | Every repository |
| `owner/name`, or a comma list | Those repositories |

`--repo` overrides it for one run (`--repo el-capitan,kibana`). An invalid value stops the command
with exit 2 and names the file. For example, `{"ls": {"repo": "all"}}` lists every repository from
anywhere.
