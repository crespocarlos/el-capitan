# Install

## Requirements

| Requirement | Notes |
|---|---|
| macOS or Linux | Both tested in CI. Windows is not supported. |
| Claude Code or Cursor | The current release. Codex and the Cursor CLI are installed too; what each runs is in the [harness table](hooks.md#harness-adapters). |
| `git`, [`gh`](https://cli.github.com) (signed in), `jq` | Any recent version. |
| [`uv`](https://docs.astral.sh/uv/) | Builds `~/.agent/venv` on a uv-managed CPython 3.12+ from `pyproject.toml` and `uv.lock`. |
| [`gitleaks`](https://github.com/gitleaks/gitleaks) | Installed for you (a pinned, checksum-verified release) unless it is on `PATH`. The secret scan. |
| [`shfmt`](https://github.com/mvdan/sh) | Installed into `~/.agent/venv` (the pinned `shfmt-py` wheel). The guards' bash parser. |

`install.sh` checks for `git`, `gh`, `jq` and `uv` first and writes nothing while one is missing.

## Install

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh --dry-run
bash ~/el-capitan/install.sh
```

`--dry-run` writes nothing in HOME and needs no network. It lists every write, merge, backup and
deletion by path. Before the first install it prints one line per step instead; run it again after
that install for the per-path list.

To let the installer clone for you (into `${EL_CAPITAN_HOME:-~/el-capitan}`, reusing a checkout
already there):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/crespocarlos/el-capitan/main/install.sh)"
```

Options: `--sandbox` turns on Claude Code's sandbox for Bash, and `--claude-config-dir DIR`
(repeatable) adds a Claude config directory besides `~/.claude`.

### Codex: trust the hooks once

Codex runs a hook only after you review and trust it. After the install, start the Codex CLI
(`codex` in a terminal), run `/hooks`, and review el-capitan's hooks there. Until then Codex runs
without the guards. The Codex desktop app does not show this review, so use the CLI.

Observed in codex-cli 0.172.0 on 2026-11-30: `/hooks` listed el-capitan's hooks, and once they were
reviewed, the session-start hook ran, the shell guard denied a `crew-task.py` call, and a review's subagent stops
fired.

## What install changes

| Path | What lands there |
|---|---|
| `~/.agent/skills/`, `~/.agent/references` | One link per skill, and the review contracts, into your clone. Every harness's skills link here. |
| `~/.agent/bin/` | One link per command in `src/crew/tools.json`. |
| `~/.agent/hooks/` | A copy of the hook rules and `contract.json`, so a `git pull` does not change the guards until you re-run install. |
| `~/.claude/CLAUDE.md`, `~/.claude/agents/`, `~/.claude/skills/` | A managed block and links. |
| `~/.claude/settings.json` | Hook registrations and permission rules, merged after a backup. Install keeps each file's oldest and newest two backups and prints what it removes. |
| Other Claude config dirs (`$CLAUDE_CONFIG_DIR`, `--claude-config-dir`) | The same settings merge. Your own links and files there are kept and named, never replaced. The dirs are recorded, so a later install, uninstall and `crew doctor` cover them. |
| Each config dir's `settings.json` | Your `~/.agent/tasks` in `additionalDirectories` with an edit allow rule, an `ask` rule on task `SPEC.md` files, a deny rule on `rm` under `~/.agent/tasks`, and `autoMemoryEnabled: false` once that dir's auto-memory is imported ([Memory](memory.md#claude-code-auto-memory)). A value you set is kept. |
| `~/.cursor/agents/`, `~/.cursor/skills/`, `~/.cursor/hooks.json` | Links, read-only agents rendered with your MCP servers, and hook entries merged beside yours. |
| `~/.codex/AGENTS.md`, `~/.codex/hooks.json`, `~/.codex/config.toml`, `~/.codex/agents/`, `~/.codex/rules/`, `~/.agents/skills/` | A managed block, hooks, the crew MCP servers (only their own tables), agents, prefix rules and skill links. |
| `~/.agent/install-manifest.json` | What install added to your settings files, so uninstall removes exactly that. |
| `~/.agent/memory/`, `~/.agent/tasks/`, `~/.agent/journal/` | Your data. Created once, never overwritten. |

The hooks can block commands. [Hooks](hooks.md) describes each rule and its off switch
(`EL_CAPITAN_GUARDS=off` turns them all off). On macOS an idle Claude Code session shows a banner,
at most one every 10 minutes per session; `EL_CAPITAN_NOTIFY=off` turns it off.

`~/.agent/config.json` is optional. Its keys:

| Key | Sets | Written by |
|---|---|---|
| `mcp` | Which MCP servers serve docs and code search (`{"docs": [...], "code_search": [...]}`); install adds them to the read-only agents' allowlists | `crew-doctor.py --mcp docs=a,b code_search=c` |
| `gc` | Retention in days: `artifacts_days` (14), `archive_days` (90), `sessions_days` (30) | you |
| `doctor` | Size warnings in MB: `tasks_mb` (500), `sessions_mb` (100) | you |
| `ls` | The repositories `crew ls`, `crew report` and the dashboard list ([Dashboard](dashboard.md#which-repositories)) | you |

A repository's own settings (CI checks, worktrees, MCP servers) are lines in its root `AGENTS.md`:
see [the settings table](../src/crew/AGENTS.md#settings-a-repository-declares-in-its-agentsmd).

## Update

```bash
git -C ~/el-capitan pull
bash ~/el-capitan/install.sh
```

Most installed files are links into your clone, so the pull updates them. Re-running install links
new commands and skill files, removes retired ones, and re-copies the hooks. A running session keeps
the `crew_*` tools it started with: reconnect (`/mcp` in Claude Code) or start a new session.

`crew doctor` checks an install on one screen. `crew gc` lists old task state to prune, and
`crew gc --apply` prunes it.

## Uninstall

```bash
bash ~/el-capitan/install.sh --uninstall --dry-run   # print each step, change nothing
bash ~/el-capitan/install.sh --uninstall
```

Uninstall removes the managed blocks, the hook registrations and permission rules the manifest
records, the links into the checkout, and the directories install created. An entry you had before
install stays. It exits 1 and names each link it left. Your `~/.agent` data and the settings backups
stay; delete them yourself if you want them gone.

## Move to a new machine

On the old machine, export your memory (task state stays local):

```bash
~/.agent/bin/crew-mem.py export ~/el-capitan-memory.tar.gz
```

On the new one, install, then import:

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh
~/.agent/bin/crew-mem.py import ~/el-capitan-memory.tar.gz
```

The import never overwrites a unit already there. Two things the export does not carry: your
preferences in `rules/personal.mdc` (push them to a fork, or copy the file), and your add-ons, the
regular files under `~/.cursor/agents` and `~/.cursor/skills`:

```bash
find ~/.cursor/agents ~/.cursor/skills -maxdepth 2 -name '*.md' ! -type l
```
