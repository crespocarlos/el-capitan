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

Options: `--sandbox` turns on Claude Code's sandbox for Bash, and `--claude-config-dir DIR`
(repeatable) adds a Claude config directory besides `~/.claude`.

### Add-ons

`addon/` in the clone holds optional rules, skills and agents in the core layout: `rules/*.mdc`,
`skills/<skill>/SKILL.md` (with its `references/`) and `agents/*.md`. When it holds any, `install.sh`
lists them and asks whether to install them. The first time, Enter means no. After that, Enter keeps
your last answer, and answering no removes them.

Install records the answer as `addon` in `~/.agent/install-manifest.json`. A run with no terminal, such
as one an agent starts, can't ask, so it uses the recorded answer. The session-start refresh,
`elcap doctor` and `--uninstall` read it too and treat the add-ons like core files. An add-on rule with
`alwaysApply: true` is imported into `~/.claude/CLAUDE.md` like a core rule.

**Same name replaces core.** An add-on file with the same name as a core one replaces it: with the
add-ons on, `addon/skills/voice/SKILL.md` installs instead of the neutral core `voice` skill.

**What is there now** is mine: my role (`addon/rules/owner.mdc`), how I want agents to
reply, short and without "I" (`addon/rules/agent-output.mdc`), my writing voice, the Kibana
conventions skill, and the `evals`, `e2e` and `idp` skills. To use your own, replace those files in a
fork: a rule such as `addon/rules/me.mdc` (with `alwaysApply: true`) for your preferences, or your own
`addon/skills/voice/SKILL.md`. That keeps your edits out of `rules/core.mdc` and the core skills.

If the add-ons are on and the folder is empty, install, the session-start refresh and `elcap doctor`
warn, and install keeps the installed entries until the files are back or `addon` is `false`.

**Upgrading from `--addon <name>`.** The flag is gone. If you installed with `--addon owner`, that counts
as a yes. If you kept your own `addons/<name>/`, move its files into `addon/`, run `install.sh` and answer
yes; until then install removes its entries, and your files stay where they are.

### Codex: trust the hooks once

Codex runs a hook only after you review and trust it. After the install, start the Codex CLI
(`codex` in a terminal), run `/hooks`, and review el-capitan's hooks there. Until then Codex runs
without the guards. The Codex desktop app does not show this review, so use the CLI.

Observed in codex-cli 0.172.0 on 2026-11-30: `/hooks` listed el-capitan's hooks, and once they were
reviewed, the session-start hook ran, the shell guard denied an `elcap doctor --mcp` call, and a review's subagent stops
fired.

### Codex: skills are picked by name

Since version 0.176, Codex shows the model each skill's name without its description
([OpenAI's docs](https://learn.chatgpt.com/docs/build-skills.md)). The block install writes to
`~/.codex/AGENTS.md` therefore names the skills for reviews, for fixing what they found, and for PR comments.
`/review` still runs Codex's own review.

To have Codex pick every skill by its description again, set this in `~/.codex/config.toml` and restart it. If the
file already has a `[features]` table, add only the second line to it, because a table may appear once:

```toml
[features]
omit_skill_descriptions = false
```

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
| `~/.agent/install-manifest.json` | What install added to your settings files, so uninstall removes exactly that, and whether the add-ons are on (`addon`). |
| `~/.agent/memory/`, `~/.agent/journal/` | Your data. Created once, never overwritten. |

The hooks can block commands. [Hooks](hooks.md) describes each rule and its off switch
(`EL_CAPITAN_GUARDS=off` turns them all off).

`~/.agent/config.json` is optional. Its keys:

| Key | Sets | Written by |
|---|---|---|
| `mcp` | Which MCP servers serve docs and code search (`{"docs": [...], "code_search": [...]}`); install adds them to the read-only agents' allowlists | `elcap doctor --mcp docs=a,b code_search=c` |
| `alerts` | [Phone alerts](hooks.md#phone-alerts): where they go and whose sessions may alert. Off when unset | `install.sh`, which asks once when a channel is set up |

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

Run install right after the pull. Most installed files are links into your clone, so the pull updates
them, but a renamed file leaves a broken link until install runs. If that file is a rule, new Claude
Code sessions start without it. Re-running install links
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
[add-ons](#add-ons) in `addon/` (push them to a fork, or copy the folder, then answer yes when
install asks), and your own agents and skills, the regular files under `~/.cursor/agents` and
`~/.cursor/skills`:

```bash
find ~/.cursor/agents ~/.cursor/skills -maxdepth 2 -name '*.md' ! -type l
```
