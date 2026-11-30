# El Capitan

A spec-driven engineering pipeline for Cursor and Claude Code: a written spec, a multi-lens review and a commit gate around the AI agent you already use.
You approve the spec before any code is written (Gate 1) and the pull request before anything is pushed (Gate 2); the steps between run on their own.
It works in any git repository, keeps its state in `~/.agent` outside your repositories, and syncs nothing to a cloud service.

## Quick start

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh
```

Or let the installer clone for you:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/crespocarlos/el-capitan/main/install.sh)"
```

Run this way, it clones to `${EL_CAPITAN_HOME:-~/el-capitan}` and re-runs from there; an existing
checkout there is reused as it is. Before writing anything it checks for `git`, `gh`, `jq` and
[`uv`](https://docs.astral.sh/uv/), and refuses with one line when one is missing; uv then builds
`~/.agent/venv` on a uv-managed CPython 3.12+ from `pyproject.toml` and `uv.lock`.

Then open any repository in Cursor or Claude Code and type, in the AI chat (not the terminal):

```
crew spec <issue URL or description>
```

## Everyday commands

Every command is typed into the AI chat, except `crew doctor` and `crew gc`, which run in your terminal
(`~/.agent/bin/crew-doctor.py`, `~/.agent/bin/crew-task.py gc`): the doctor checks the crew servers an agent would
use, and gc deletes task state. `~/.agent/bin/crew-task.py amend-tests` is terminal-only too: it rewrites a
spec's `tests:` block after Gate 1 froze it. `crew help` prints these tables.

<!-- generated:commands (crew-lint.py --write-readme) -->
| Command | What it does |
|---|---|
| `crew spec` issue/URL/description | Draft a SPEC.md, then stop at Gate 1 for approval. |
| `crew implement` | Orchestrate implementation of an approved SPEC.md. |
| `crew commit` | Generate a semantic commit message and commit. |
| `crew open pr` | Write the PR description, then after approval ship the task (commit, push, draft PR, DONE) with the crew_task_ship tool. |
| `crew review address` | Work through the last crew review's findings; close answers the owner's PR. |
| `crew review close` | Commit, push and answer the owner's PR: the review loop's fixes, the thread replies and one summary of the findings. |
| `crew review` [PR #X \| spec \| idea \| changes \| (self)] | Multi-lens review of code, a PR, a spec or an idea. |
| `crew pr` view\|diff\|repo\|issue | Read a PR, its diff, the repository or an issue through one read-only tool; writes stay `gh`. |
| `crew resolve PR` #X or URL | Resolve a PR's unresolved review comments: a read-only analysis proposes verdicts, edits and replies, the owner approves, then the edits are applied, pushed and replied to. |
| `crew log` | Log an agentic engineering session to the journal. |
| `crew memory` add text\|seed\|consolidate | Add a durable lesson to memory, draft candidates from the journal, or consolidate the inbox. |
| `crew create issue` description | Structure a rough idea into a well-formed GitHub issue and file it. |
| `crew evals` | Inspect, compare and explain evaluation experiments and scores (Kibana repositories only). |
| `crew e2e` [PR\|status\|setup] | Start and read a nightshift e2e run for a PR on demand: real browser/API tests of a deployed Kibana PR. |
| `crew handoff` [resume] | Save or resume working state across a context reset or a new session. |
| `crew ls` [all] [repo R] [status S] | Task table for the current repo, or the `ls.repo` scope of `~/.agent/config.json` (`repo` all for every one, here for the current one), newest activity first; DONE tasks with `all`. |
| `crew report` [since 30d] [repo R] | Tasks opened and closed, review verdicts, findings by label and fixed rate, stage costs and durations, tool failures, and the review in numbers per repository. |
| `crew doctor` | One screen of install health: links, hook registrations, managed blocks, tool versions, each harness's installed and tested version, `gh` sign-in, state sizes; exit 1 on a problem. |
| `crew gc` [--apply] | Retention from `~/.agent/config.json`: artifacts of DONE tasks after 14 days, DONE tasks archived after 90, session files after 30, the legacy telemetry; a dry run unless `--apply`. |
| `crew help` | List every crew command and what it does, generated from the router and tools.json. |
<!-- /generated:commands -->

The build workflow is `crew spec`, `crew implement`, `crew review`, `crew commit`, `crew open pr`;
the respond workflow is `crew resolve PR #456`. [Architecture](docs/architecture.md) walks through
both.

### Standalone

Not a pipeline stage; run it when you need it.

<!-- generated:standalone (crew-lint.py --write-readme) -->
| Command | What it does |
|---|---|
| `crew idp` | Quarterly: draft concise, evidence-based Impact Connection / IDP responses from time-bounded GitHub and Slack activity. |
<!-- /generated:standalone -->

<!-- generated:counts (crew-lint.py --write-readme) -->
2 crew agents (orchestrators and workers), 11 personas, 26 skills, 21 `crew` commands and 13 installed commands.
<!-- /generated:counts -->

### Dashboard (optional)

A terminal dashboard in three tabs. `1 Ongoing` lists every open task, BLOCKED and TAMPERED ones first (`! `);
`enter` or `→` expands a task into one row per phase of its spec or per PR, and `o` opens the selected row's PR. A
phase is a `### Phase N` heading under `## Acceptance criteria` and its `**Phase N**` task group under `## Tasks`;
either names the phase's branches in backticks, one or several (``(PRs `fix/a`, then `feat/b`)``). Its row shows
those branches, their PRs and a bar over the phase's tasks plus criteria (`███░░ 3/5`); an `other` row holds the
items outside every phase, so the rows sum to the task row's bar (`████░░░░░░ 40%  4/10`), and the task row's PR
cell reads `phase 2/4`, the first phase not yet merged or checked.
`2 Tasks · PRs · Issues` is a read-only summary (`PgUp`/`PgDn` scroll a screen at a time) of every task, DONE included, with its
issue and one cell per PR (`#52 ✓merged landed`, `#56 ●open CI✗`). `3 Runs` shows open stages, worker locks,
live agents and the present standalone `crew review PR` and `crew resolve PR` runs of `~/.agent/state/runs.jsonl`:
every running or quiet one, and per kind and target the newest done one plus a newer stopped one, each settled within a day.
A run shows its progress, listed in the detail pane: `lenses 3/4` counts saved persona replies (a task's review on its
review stage row), `threads 1/3` the threads replied to or resolved, and an implement stage's `tasks 2/12` the SPEC.md ticks
of the tasks it covers (`spec tasks` when no start recorded them); `h` lists every run, and `c`
shows the cost report. GitHub is read in one `gh api graphql` call every 6 minutes and on `R`, cached in
`~/.agent/state/tui-github.json`; LANDED is computed for every merged PR in that repository's own clone (a task's worktree or the current
directory; `landed? (repo not local)` without one), and the header says how fresh the facts are and the last read's
error (offline or a partial read keeps the last ones). Each task shows its progress (checked over total checkboxes, as the bar above for a spec with phases) and its activity
(`running <stage>` while an agent, a worker lock or a start within 15 minutes shows it, `quiet <stage>` up to 6 hours,
then days idle such as `idle 3d`); a standalone run is `running` while one of its agents runs or its directory moved within 15 minutes,
then `stopped (no finish)` at once when the TUI has seen its agents (a Claude Code review), else (a resolve, a review in Cursor)
`quiet 20m` up to 6 hours first; its end line makes it `done`. TOKENS is
what the task's agents used: **new** tokens (input, output and cache writes, summed over every call), such as `259k`,
or `~259k` when only the orchestrator's reported figure exists; a line under the table totals new tokens and cache
reads over the tasks shown. While agents run, LIVE shows what they have used so far (`92k`, `2 · 180k`), and the
header the total of the tasks' agents as `tasks live` (a standalone review's personas show in Runs only), read every 1.5 s from the new lines of their transcripts under `~/.claude` or
`$CLAUDE_CONFIG_DIR`; the orchestrator's own session counts too, from the `stage_start` that recorded it. A task is DONE once a PR
for it is open: `crew open pr` records the PR and marks it, and the merge comes later. `1` `2` `3` switch tabs
and `]` `[` cycle them, `r` refreshes, `/` filters (`esc` clears), `o` `O` open the PR and issue, `y` `Y` copy the PR
URL and task path; a click on an underlined cell opens its PR or issue (the newest of several PRs) or copies its
branches (all of them) or lock path,
`p` toggles the detail pane (100 columns and wider), `?` shows the key panel and `ctrl+p` opens the palette; the footer
shows the keys the selected row takes, and the cursor stays on its row across refreshes. On an Ongoing task row, `s` lists the `crew-task.py`
moves the selected task's state allows (`DRAFTING → APPROVED [a] Approve`), and why an unavailable one is:
approve (`mark-approved`), start (`mark-implementing`), mark done (`mark-done` with the newest recorded
PR), close as done (`mark-done --force` with a note, by default `none (committed to main)` for
IMPLEMENTING and `closed: stale` otherwise, on a DRAFTING, APPROVED, IMPLEMENTING or ON-HOLD task with no
PR to mark done with; never on ABANDONED; LANDED then reads `closed`) and `blocked`
with a reason. The dialog takes a move's text inline and shows the exact command; `enter` is your approval for a
gate, `esc` cancels. The move runs in the background, its row marked `⋯`, and `L` shows each command's output
and exit code; a refusal shows the reason. The dashboard writes only its GitHub cache
and never calls a model. It needs Textual, the `tui` dependency group of `pyproject.toml`, never
installed: from the repository root, run `uv run --group tui python -m crew.tui.crew_tui`.
`uv run python -m crew.tui.crew_tui --once` prints the same views without Textual, and `crew ls --watch` is
the view with no dependency at all.

The TUI, `crew ls` and `crew report` list the same repositories. Without `--repo` they read the
`ls.repo` scope of `~/.agent/config.json`: `here` (the default: the repository around the current
directory, or every one outside a repository), `all`, one `owner/name`, or a comma list of them. `--repo`
overrides it for one run, also as a comma list of names (`--repo el-capitan,kibana`), and `--repo here` forces the
current repository. For example, `{"ls": {"repo": "all"}}` lists every repository from anywhere. An invalid value,
such as an empty list or `here` inside one, stops the command with exit 2 and names the file.

### Review in numbers

What the coordinating agent recorded: the outcomes it wrote with `crew review address`, which the owner did not
review one by one, and the review-run and usage METRIC lines in each task's PROGRESS. Almost no outcome is
probe-backed, so the fixed rate is self-reported: it counts what the agent marked fixed, not fixes a probe confirmed.
One dataset per repository, never pooled: the el-capitan rows are every el-capitan task in the window, the kibana
rows every Kibana task. Review rounds per PR and tokens per DONE task count only the DONE tasks with recorded review
runs or usage. A figure over fewer than 10 cases is null in `crew report --json` (under `numbers`) and `—` here, with
its n still listed; `c` in the dashboard shows the same table.

The block is a dated snapshot, as of 2026-11-29, regenerated by hand with
`~/.agent/bin/crew-ls.py --report --repo el-capitan,kibana --write-readme .`.

<!-- generated:review-numbers (crew-ls.py --report --write-readme) -->
| Dataset | Number | Value | Definition | n | Window | Source |
|---|---|---|---|---|---|---|
| crespocarlos/el-capitan | fixed rate | 90% | share of decided review findings recorded as fixed | 578 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/el-capitan | rejected with a reason | 2% | share of decided review findings rejected with a recorded reason | 578 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/el-capitan | probe-backed | 0% | share of decided review findings whose recorded outcome carries a probe outcome | 578 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/el-capitan | review rounds per PR | 1.1 | review runs per PR of the tasks with recorded review runs that reached DONE in the window | 33 | 2026-10-30 to 2026-11-29 | review run METRIC lines in PROGRESS |
| crespocarlos/el-capitan | tokens per DONE task | 2.1M | new tokens over the whole life of each task with recorded usage that reached DONE in the window | 10 | 2026-10-30 to 2026-11-29 | usage METRIC lines in PROGRESS |
| crespocarlos/kibana | fixed rate | 89% | share of decided review findings recorded as fixed | 326 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/kibana | rejected with a reason | 3% | share of decided review findings rejected with a recorded reason | 326 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/kibana | probe-backed | 0% | share of decided review findings whose recorded outcome carries a probe outcome | 326 | 2026-10-30 to 2026-11-29 | outcomes recorded by the coordinator agent |
| crespocarlos/kibana | review rounds per PR | — | review runs per PR of the tasks with recorded review runs that reached DONE in the window | 3 | 2026-10-30 to 2026-11-29 | review run METRIC lines in PROGRESS |
| crespocarlos/kibana | tokens per DONE task | — | new tokens over the whole life of each task with recorded usage that reached DONE in the window | 1 | 2026-10-30 to 2026-11-29 | usage METRIC lines in PROGRESS |
<!-- /generated:review-numbers -->

## What install changes

`install.sh` writes outside this repository. Knowing this before running it matters more than any
feature list.

| Path | What lands there |
|---|---|
| `~/.agent/skills/`, `~/.agent/references` | One symlink per skill, and the review contracts, into this repository: the one place every harness's skills link to |
| `~/.cursor/agents/`, `~/.cursor/skills/` | Symlinks, except the read-only agents, written as files rendered with your `mcp` servers; each skill file links into `~/.agent/skills`; `~/.cursor/hooks.json` is merged, not replaced |
| `~/.claude/CLAUDE.md`, `~/.claude/agents/`, `~/.claude/skills/` | Symlinks (each skill into `~/.agent/skills`) and a managed block, plus hook registrations and permission rules merged into `~/.claude/settings.json` (backed up first; of its own timestamped backups, install keeps each file's oldest and newest two and prints what it removes; it never touches other `.bak` files) |
| Every other Claude config dir: `$CLAUDE_CONFIG_DIR`, each `--claude-config-dir DIR` | The same settings merge (the hooks stay in `~/.claude/hooks`); no CLAUDE.md block, because Claude Code reads the user CLAUDE.md from `~/.claude` whatever the config dir. `agents` and `skills` are linked into `~/.cursor`, or, when one is a real directory, each crew entry is linked inside it beside your own; your own links and files there are kept and named, never replaced. The dirs are recorded, so a later install, uninstall and `crew doctor` cover them; a recorded dir you deleted is dropped, not recreated. The hooks come only from this merge (the checkout's own `.claude/settings.json` registers none), so a config dir created after your last install has no guards, even inside this checkout, until you re-run `install.sh` with it set |
| Each config dir's `settings.json`: the task directory | Your `~/.agent/tasks`, written as an absolute path, in `permissions.additionalDirectories`, and an `Edit(~/.agent/tasks/**)` allow rule (it covers Write and MultiEdit too), so crew agents, background builders included, write task files without a prompt; an edit of a task's `SPEC.md` asks (an `ask` rule: a `status:` value moves through `crew-task.py mark-approved`, `mark-implementing` or `mark-done`), and `rm` under `~/.agent/tasks` is denied. The `check-task-spec-owner.sh` guard refuses another task's spec. The gates also stamp each status move in PROGRESS.md, and a `status:` that differs from the stamped one shows as `TAMPERED` in `crew ls` and blocks every gate until you run `crew-task.py restore-status <TASK_DIR>`, or, in your own terminal, `--accept <note>` to keep the spec's value (refused from an agent shell). These catch accidental and literal writes and make a deliberate bypass visible; they are not a lock. An agent with a shell running as you can still forge local files (a path in a variable, `eval`, a script written now and run later), so the real gate is the harness's permission prompt on the gate commands plus your review of the PR ([docs/hooks.md](docs/hooks.md), "Status integrity"). A broader `ask` rule on the task directory is narrowed to that `SPEC.md` rule; an `ask` rule you added elsewhere stays. Uninstall removes only the entries install added; your own directories stay |
| Each config dir's `settings.json`: `autoMemoryEnabled` | `false`, so crew memory is the one memory store; written only once that dir's Claude auto-memory entries are imported ([Memory](docs/memory.md#claude-code-auto-memory)). A value you set is kept |
| `~/.codex/AGENTS.md` | A managed instruction block, the same content as the Claude Code one |
| `~/.agent/bin/` | One symlink per command in `src/crew/tools.json` |
| `~/.agent/install-manifest.json` | What install added to your settings files and the read-only agents it rendered, so uninstall removes exactly that |
| `~/.agent/config.json` `mcp` | The MCP role map: which of the servers your harnesses register serve docs and code search (`{"docs": [...], "code_search": [...]}`), written by `crew-doctor.py --mcp docs=a,b code_search=c`; install adds them to the rendered agents' tool allowlists, and a repo's `AGENTS.md` `mcp:` line narrows the ones its prompts name |
| `~/.agent/memory/`, `~/.agent/tasks/`, `~/.agent/journal/` | Your data: memory units, task state, journal. Created once, never overwritten |

Almost everything is a link into your clone, so `git pull` updates it. The read-only agents are the
exception: they are copies rendered with your `mcp` servers, and the next Claude Code session
re-renders any copy a pull or a config change made stale. Run `bash install.sh` again after a pull
so new commands, skill reference files and agent `references/` directories are linked and removed
ones unlinked; a prompt that moved text into a new reference finds it only after that run. A running
session keeps the `crew_*` tools its MCP servers listed at start, so a verb the pull added (or a
changed signature) reaches it only after a reconnect: `/mcp` in Claude Code, or a new session.

**It registers hooks that can block your commands**: a shell guard (secret scanning with gitleaks,
the worker tree, the owner-only override, destructive git) and a file guard for task specs, plus a
narrow allowlist with deny and ask rules in Claude Code. [Hooks](docs/hooks.md) describes each rule
and its off switch (`EL_CAPITAN_GUARDS=off` for all of them); each guard is one small file you can
read first. On macOS an idle session also shows a banner, at
most one per session every 10 minutes and none in a background job; `EL_CAPITAN_NOTIFY=off` turns it
off.

**To reverse an install**, run `bash ~/el-capitan/install.sh --uninstall` (add `--dry-run` to print
each step and change nothing; `install.sh --dry-run` lists every write, merge, backup and deletion an install would
make, by path, writing nothing in HOME and needing no network; before the first install it prints one line per step,
so run it again after that install for the per-path list). It removes the
managed blocks, the hook registrations and permission rules the manifest records (an entry you had
before install stays), then the links into the checkout and the directories install created. For an
install from before the manifest, the oldest settings backup decides what was yours; with no backup
it lists the entries to review by hand. It exits 1 and names each link it left. Your `~/.agent` data
and the settings backups stay; delete them yourself if you want them gone.

`crew doctor` checks an install on one screen, and `crew gc` prunes old task state.

## Platform and requirements

| Requirement | Version |
|---|---|
| Platform | macOS and Linux, both tested in CI; Windows is not supported |
| Cursor or Claude Code | The current release of either |
| [`uv`](https://docs.astral.sh/uv/) | Any recent version: it provides CPython 3.12+ and the pinned dependencies |
| Git, [`gh`](https://cli.github.com) (signed in), `jq` | Any recent version |
| [`gitleaks`](https://github.com/gitleaks/gitleaks) | Installed by `install.sh` (a pinned, checksum-verified release) unless on PATH: the secret scan |
| [`shfmt`](https://github.com/mvdan/sh) | Installed into `~/.agent/venv` (the pinned `shfmt-py` wheel): the guards' bash parser |
| [`uv`](https://docs.astral.sh/uv/) | Optional: runs the pinned test and lint tools when you work on el-capitan itself |

## Moving to a new machine

On the old machine, export your memory units (task state stays local):

```bash
~/.agent/bin/crew-mem.py export ~/el-capitan-memory.tar.gz
```

On the new one, install, then import:

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh
~/.agent/bin/crew-mem.py import ~/el-capitan-memory.tar.gz
```

The import adds every unit and rebuilds the index; it never overwrites a unit already there.
[Memory](docs/memory.md) has the details.

Two things the export does not carry. Your personal preferences live in your clone
(`rules/personal.mdc`): push them to a fork and clone that, or copy the file. Your add-ons are the
regular files under `~/.cursor/agents` and `~/.cursor/skills`; list them with
`find ~/.cursor/agents ~/.cursor/skills -maxdepth 2 -name '*.md' ! -type l` and copy them too.

## Versions

`VERSION` holds the current version and [CHANGELOG.md](CHANGELOG.md) what changed in each release.
Both are written by [release-please](https://github.com/googleapis/release-please) from the
conventional commits merged to `main`; it opens a release pull request, and merging it tags the
release. The project is pre-1.0: the command surface is stable, the internal module layout is not.

## Documentation

- [Architecture](docs/architecture.md): the pipeline, the crew, file and state layout, the context
  budget, configuration, and extending el-capitan
- [Hooks](docs/hooks.md): every hook, the guard contract, and the off switches
- [Memory](docs/memory.md): how memory is written, recalled, and moved between machines
- [Glossary](docs/glossary.md): spec, gate, persona, hunk, and the rest
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
