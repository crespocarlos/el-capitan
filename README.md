# el-capitan

[![validate](https://github.com/crespocarlos/el-capitan/actions/workflows/validate.yml/badge.svg)](https://github.com/crespocarlos/el-capitan/actions/workflows/validate.yml) [![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Review, evidence, guards and memory for the coding agent you already use: Claude Code or Cursor
(Codex is supported too, with one extra step). It adds what a harness lacks and replaces nothing the
harness does: plans, task lists, edits, tests, commits and separate workers or worktrees stay the
harness's own.

- **Rules that must hold are hooks, not prose.** A shell guard blocks secrets in commits and
  destructive git, and each rule has an allow and a deny case run in CI.
- **Review is split and checked.** Several personas read the diff in parallel, each through its own
  lens, and a coverage gate refuses a review that skipped part of it.
- **Review threads are challenged.** Resolving a PR's comments checks each thread against the code before
  anything is applied or replied.
- **Memory carries over.** Lessons, preferences and failure shields are recalled at the start of a
  task and kept outside your repositories.

It is pre-1.0: the command surface is stable, the module layout is not.

## Quick start

You need macOS or Linux, Claude Code or Cursor, and `git`, [`gh`](https://cli.github.com) (signed
in), `jq` and [`uv`](https://docs.astral.sh/uv/). uv provides Python 3.12+. The installer checks for
the four tools first and writes nothing while one is missing.

On Codex the hooks, and so the guards, do not run until you review and trust them once with
`/hooks` in the Codex CLI ([Install](docs/install.md#codex-trust-the-hooks-once)).

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh --dry-run   # list each write, merge, backup and deletion
bash ~/el-capitan/install.sh
```

Then open any git repository in your agent. Plain requests are edited and verified by the agent
itself; use the specialized skills only when their evidence is useful. [Install](docs/install.md)
lists what the installer changes, how to undo it, and the one extra step Codex needs.

## How it works

| Capability | Use when | What it provides |
|---|---|---|
| Plain change | Every change | The harness edits and verifies; the shell guard stays on |
| Review ("review my branch") | A second look adds value | Parallel lenses with recorded findings and outcomes |
| Resolve ("resolve the comments on PR #456") | Review threads need challenge | Evidence-backed apply, reject, defer, or ask decisions |
| `plan-style` | A plan should have a consistent shape | Plan and bug-plan templates, design options and invariants, with no implementation prerequisite |

An agent may start its own separate worker or worktree for a change; nothing here depends on it.
[Architecture](docs/architecture.md) has the full diagram.

## Limits

- **One maintainer.** One person builds the project and reviews it, mostly with the tool itself.
- **Self-reported outcomes.** The agent records what happened to each review finding, and the
  probe-backed share is close to 0%.
- **Harness coverage.** Claude Code, Cursor and Codex are the verified harnesses; the Cursor CLI is
  partial. [The harness table](docs/hooks.md#harness-adapters) says what each one runs.
- **No comparison with a plain agent yet.** No run compares this pipeline with the same agent
  without it.

## Optional add-ons

The core works in any git repository. These parts are narrower. A default install loads no add-on
directory; `install.sh --addon <name>` enables one ([Add-ons](docs/install.md#add-ons)):

| Add-on | What it adds | Where it applies |
|---|---|---|
| `addons/owner` (`--addon owner`) | The maintainer's role, writing voice (replacing the neutral `voice` skill), Kibana conventions, and the `crew-evals`, `crew-e2e` and `crew-idp` skills | The maintainer's machines; evals and e2e need a Kibana repository |
| Your own `addons/<name>` | Your preferences, voice or skills, kept out of the core files a `git pull` updates | Any install |
| [Sourcerer](docs/architecture.md#optional-sourcerer) | Ranked code search for the explorer personas | Repositories you index |

## Commands

Ask the agent in plain words: each skill's description tells the harness when to load it, and
`docs/capabilities.md` lists every skill. One command runs in your terminal instead:
`~/.agent/bin/crew-doctor.py` checks the install.

## Documentation

- [Install](docs/install.md): requirements, what install changes, updating, uninstalling, moving machines
- [Architecture](docs/architecture.md): the review and resolve workflows, where state lives, extending it
- [Hooks](docs/hooks.md): every guard rule, the adapters, and the off switches
- [Memory](docs/memory.md): how memory is written, recalled and moved
- [Glossary](docs/glossary.md): spec, persona, hunk and the rest
- [Capabilities](docs/capabilities.md): what each agent and skill can reach, generated from their text
- [Dependencies](docs/dependencies.md): every pinned dependency and why it is there

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) ·
[MIT license](LICENSE).
