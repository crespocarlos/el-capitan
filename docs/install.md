# Install

## Requirements

| Requirement | Notes |
|---|---|
| macOS or Linux | Both tested in CI. Windows is not supported. |
| Claude Code or Cursor | The current release. Codex and the Cursor CLI are installed too; what each runs is in the [harness table](hooks.md#harness-adapters). |
| `git`, [`gh`](https://cli.github.com) (signed in) | Any recent version. |
| [`uv`](https://docs.astral.sh/uv/) | Builds `~/.agent/venv` on a uv-managed CPython 3.12+ from `pyproject.toml` and `uv.lock`. |
| [`gitleaks`](https://github.com/gitleaks/gitleaks) | Installed for you (a pinned, checksum-verified release) unless it is on `PATH`. The secret scan. |
| [`shfmt`](https://github.com/mvdan/sh) | Installed into `~/.agent/venv` (the pinned `shfmt-py` wheel). The guards' bash parser. |

`install.sh` checks for `git`, `gh` and `uv` first and writes nothing while one is missing.

## Install

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh --dry-run
bash ~/el-capitan/install.sh
```

`--dry-run` writes nothing in HOME and needs no network. It lists every write, merge, backup and
deletion by path. Before the first install it prints one line per step instead; run it again after
that install for the per-path list.

The `elcap` command is `~/.agent/bin/elcap`, and install edits no shell startup file. When that
directory isn't on your `PATH`, install ends by printing the line to add for your shell.

To let the installer clone for you (into `${EL_CAPITAN_HOME:-~/el-capitan}`, reusing a checkout
already there):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/crespocarlos/el-capitan/main/install.sh)"
```

Options: `--sandbox` turns on Claude Code's sandbox for Bash, `--claude-config-dir DIR`
(repeatable) adds a Claude config directory besides `~/.claude`, and `--addon NAME` (repeatable)
enables an [add-on](#add-ons).

### Add-ons

An add-on is a directory `addons/<name>/` in the clone with the core layout: `rules/*.mdc`,
`skills/<skill>/SKILL.md` (with its `references/`) and `agents/*.md`. A default install loads none
of them. Enable one with:

```bash
bash ~/el-capitan/install.sh --addon owner
```

Install renders the add-on's rules, skills and agents beside the core ones, so every harness loads
them, and records the name under `addons` in `~/.agent/install-manifest.json`. A later plain
`install.sh`, the session-start refresh, `elcap doctor` and `--uninstall` read that record and treat
the add-on's files like core ones. An add-on rule with `alwaysApply: true` is imported into
`~/.claude/CLAUDE.md` like a core rule. A skill routes by its description, so an add-on's `elcap`
command needs no row in the routing table.

**Same name replaces core.** An add-on file with the same name as a core one replaces it: the
owner add-on's `skills/voice/SKILL.md` installs instead of the neutral core `voice` skill, and each
name is installed once.

**The owner add-on** (`addons/owner`) holds the maintainer's role (`addons/owner/rules/owner.mdc`), his writing
voice, the Kibana conventions skill, and the `evals`, `e2e` and `idp` skills.

**Keep personal edits in a local add-on.** Rather than editing `rules/personal.mdc` or a core skill,
which a `git pull` can conflict with, put your own files in `addons/<your-name>/`: a rule such as
`addons/<your-name>/rules/me.mdc` (with `alwaysApply: true`) for your preferences, or
`addons/<your-name>/skills/voice/SKILL.md` to replace the neutral voice. Then run `install.sh --addon <your-name>`. Git does not track the folder unless you
add it; list it in `.git/info/exclude` to keep `git status` clean, or keep it in a fork.

To drop an add-on, delete its name from `addons` in `~/.agent/install-manifest.json` and re-run
`install.sh`, which removes its entries. If an enabled add-on's folder is missing from the clone,
install, the session-start refresh and `elcap doctor` warn, naming the folder, and install keeps the
entries until the folder is back or its name leaves `addons`.

**Upgrading from before add-ons.** The install manifest of an earlier install records the owner
add-on's skills as plain entries. `elcap doctor` and the session-start refresh warn once, naming the
add-on and `./install.sh --addon <name>`, and remove nothing. A plain `install.sh` prints the same
warning, then removes each of those entries with a line naming the add-on: run
`./install.sh --addon owner` instead only if you use it. If you edited `rules/personal.mdc` in a
fork, move your lines into `addons/<you>/rules/me.mdc` with `alwaysApply: true`, take upstream's
file (`git checkout --theirs rules/personal.mdc` while merging), and run
`./install.sh --addon <you>`.

### Codex: trust the hooks once

Codex runs a hook only after you review and trust it. After the install, start the Codex CLI
(`codex` in a terminal), run `/hooks`, and review el-capitan's hooks there. Until then Codex runs
without the guards. The Codex desktop app does not show this review, so use the CLI.

Observed in codex-cli 0.172.0 on 2026-11-30: `/hooks` listed el-capitan's hooks, and once they were
reviewed, the session-start hook ran, the shell guard denied an `elcap doctor --mcp` call, and a review's subagent stops
fired.

### Codex and Cursor plugin manifest

`plugin.json` at the root follows the [Agent Plugins](https://agent-plugins.org) format, which Codex and Cursor
both document. It names no skills path, because the format finds `skills/` by itself. Claude Code keeps its own
manifest in `.claude-plugin/`. In codex-cli 0.180.0 the plugin installs from it with every skill; I have not run a
Codex session with it or tested it in Cursor, so `install.sh` stays the supported path.

## What install changes

| Path | What lands there |
|---|---|
| `~/.agent/skills/`, `~/.agent/references` | One link per skill, and the review contracts, into your clone. Every harness's skills link here. |
| `~/.agent/bin/` | One `elcap` link fronts every command. |
| `~/.agent/hooks/` | A copy of the hook rules and `contract.json`, so a `git pull` does not change the guards until you re-run install. |
| `~/.claude/CLAUDE.md`, `~/.claude/agents/`, `~/.claude/skills/` | A managed block and links. |
| `~/.claude/settings.json` | Hook registrations and permission rules, merged after a backup. Install keeps each file's oldest and newest two backups and prints what it removes. |
| Other Claude config dirs (`$CLAUDE_CONFIG_DIR`, `--claude-config-dir`) | The same settings merge. Your own links and files there are kept and named, never replaced. The dirs are recorded, so a later install, uninstall and `elcap doctor` cover them. |
| Each config dir's `settings.json` | `autoMemoryEnabled: false` once that dir's auto-memory is imported ([Memory](memory.md#claude-code-auto-memory)). A value you set is kept. |
| `~/.cursor/agents/`, `~/.cursor/skills/`, `~/.cursor/hooks.json` | Links, read-only agents rendered with your MCP servers, and hook entries merged beside yours. |
| `~/.codex/AGENTS.md`, `~/.codex/hooks.json`, `~/.codex/config.toml`, `~/.codex/agents/`, `~/.codex/rules/`, `~/.agents/skills/` | A managed block, hooks, the el-capitan MCP servers (only their own tables), agents, prefix rules and skill links. |
| `~/.agent/install-manifest.json` | What install added to your settings files, so uninstall removes exactly that, and the add-ons enabled (`addons`). |
| `~/.agent/memory/`, `~/.agent/journal/` | Your data. Created once, never overwritten. |

The hooks can block commands. [Hooks](hooks.md) describes each rule and its off switch
(`EL_CAPITAN_GUARDS=off` turns them all off).

`~/.agent/config.json` is optional. Its keys:

| Key | Sets | Written by |
|---|---|---|
| `mcp` | Which MCP servers serve docs and code search (`{"docs": [...], "code_search": [...]}`); install adds them to the read-only agents' allowlists | `elcap doctor --mcp docs=a,b code_search=c` |
### Move the `~/.agent` root

`ELCAP_AGENT_HOME` names the directory that holds everything above under `~/.agent`. Unset or empty, it is
`~/.agent`, so nothing changes unless you set it. When set, the `elcap` tools, `elcap doctor` and install put
the venv, `bin/`, the manifest, `config.json`, state, reviews, memory and journal there. The hooks and the
commands install renders into your harness files still call `$HOME/.agent/bin/elcap`, so set it for the
tools and tests you run by hand, not as a way to relocate a working install.

A repository's own settings (CI checks, MCP servers) are lines in its root `AGENTS.md`:
see [the settings table](../src/AGENTS.md#settings-a-repository-declares-in-its-agentsmd).

## Update

```bash
git -C ~/el-capitan pull
bash ~/el-capitan/install.sh
```

Most installed files are links into your clone, so the pull updates them. Re-running install links
new commands and skill files, removes retired ones, and re-copies the hooks. A running session keeps
the `elcap` MCP tools it started with: reconnect (`/mcp` in Claude Code) or start a new session.

`elcap doctor` checks an install on one screen. It lists what needs you first (`FAIL` is broken, `WARN`
is a step left to do), then information, and its last line counts the first group.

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

On the old machine, export your memory:

```bash
~/.agent/bin/elcap mem export ~/el-capitan-memory.tar.gz
```

On the new one, install, then import:

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh
~/.agent/bin/elcap mem import ~/el-capitan-memory.tar.gz
```

The import never overwrites a unit already there. Two things the export does not carry: your local
[add-ons](#add-ons) under `addons/` (push them to a fork, or copy the folder, then install with
`--addon <name>`), and your own agents and skills, the regular files under `~/.cursor/agents` and
`~/.cursor/skills`:

```bash
find ~/.cursor/agents ~/.cursor/skills -maxdepth 2 -name '*.md' ! -type l
```
