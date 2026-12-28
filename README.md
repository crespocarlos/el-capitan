# el-capitan

[![validate](https://github.com/crespocarlos/el-capitan/actions/workflows/validate.yml/badge.svg)](https://github.com/crespocarlos/el-capitan/actions/workflows/validate.yml) [![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**A second pair of eyes, guard rails and a memory for the coding agent you already use.** It works
inside Claude Code, Cursor and Codex, and replaces nothing the agent does: plans, edits, tests,
commits and separate workers or worktrees stay the agent's own. It adds four things it lacks:

- you say `review my branch` and several reviewers read the diff, each looking for one kind of
  problem, and you get one report of what to fix;
- you say `resolve the comments on PR 12` and each review thread is checked against the code before
  anything is changed or answered;
- a shell guard stops secrets reaching a commit and destructive git, in every harness that runs hooks;
- you say `remember that we use pnpm` and the lesson comes back in later sessions, in any harness.

What sets it apart:

- **Rules that must hold are hooks, not prose.** Each guard has an allow and a deny case run in CI.
- **Review is split and checked.** The reviewers (called lenses) read the diff in parallel, and a
  coverage gate refuses a review that skipped part of it.
- **Memory stays outside your repositories** and is recalled at the start of a task.

It is pre-1.0: the command surface is stable, the module layout is not.

## Quick start

You need macOS or Linux, Claude Code or Cursor, and `git`, [`gh`](https://cli.github.com) (signed
in) and [`uv`](https://docs.astral.sh/uv/). uv provides Python 3.12+. The installer checks for
the three tools first and writes nothing while one is missing.

On Codex the hooks, and so the guards, do not run until you review and trust them once with
`/hooks` in the Codex CLI ([Install](docs/install.md#codex-trust-the-hooks-once)).

```bash
git clone https://github.com/crespocarlos/el-capitan.git ~/el-capitan
bash ~/el-capitan/install.sh --dry-run   # list each write, merge, backup and deletion
bash ~/el-capitan/install.sh
```

`bash install.sh --help` lists the options, and `~/.agent/bin/elcap doctor` checks the result.

To try only the skills in Claude Code, without the guards or the MCP tools:

```text
/plugin marketplace add crespocarlos/el-capitan
/plugin install el-capitan@el-capitan
```

`plugin.json` is the same skills-only manifest for Codex and Cursor ([what I tested](docs/install.md#codex-and-cursor-plugin-manifest)).

Then open any git repository in your agent and try one of these in its chat (not in a terminal):

```text
review my branch
resolve the comments on PR 12
remember that we use pnpm for this repository
```

Plain requests are edited and verified by the agent itself; the specialized skills load only when
their evidence is useful. [Install](docs/install.md) lists what the installer changes, how to undo it,
and the one extra step Codex needs.

## What install changes in your agent

Install is opinionated, so read this before running it:

- It turns off Claude Code's own auto-memory (`autoMemoryEnabled: false`) so one memory store serves
  every harness. [Memory](docs/memory.md) says where it lives and how to export it.
- The guards deny a commit that holds a secret, destructive git, a non-draft PR, and a source edit made
  by a shell rewrite instead of the edit tool; one skill gate asks the agent to load a skill before
  its first edit. [Hooks](docs/hooks.md) lists every rule, and each has an off switch.
- `bash install.sh --uninstall` removes what install created; `--dry-run` shows it first.

## What runs where

| | Claude Code | Cursor | Codex |
|---|---|---|---|
| Skills and review agents | yes | yes | yes |
| `elcap` MCP tools | yes | yes | yes |
| Always-on rules and the load rule | `CLAUDE.md` imports | session-start answer | `AGENTS.md` block |
| Guards (hooks) | yes | yes | after you trust them once in `/hooks` |
| Install without `install.sh` | skills-only plugin | no | no |
| Last live check | verified | verified | verified, hooks trusted |

The Cursor CLI is partial and unverified. [The harness table](docs/hooks.md#harness-adapters) lists the
files each one reads, and `elcap doctor` checks an install against them.

## How it works

| Capability | Use when | What it provides |
|---|---|---|
| Plain change | Every change | The harness edits and verifies; the shell guard stays on |
| Review ("review my branch") | A second look adds value | Parallel lenses with recorded findings and outcomes |
| Resolve ("resolve the comments on PR #456") | Review threads need challenge | Evidence-backed apply, reject, defer, or ask decisions |
| `plan-style` | A plan should have a consistent shape | Plan and bug-plan templates, design options and invariants, with no implementation prerequisite |

An agent may start its own separate worker or worktree for a change; nothing here depends on it.
[Architecture](docs/architecture.md) has the full diagram.

### What a review looks like

Two findings from a review of this project's own change to its resolve workflow, copied from the saved
report. I picked them because they are short: the review emitted 7 findings from 11 candidates, and
each finding is a score, a title, an anchor and a fix.

```
3. [nit · 4] — checks-<pr>.json is never deleted
   Anchor: src/core/review/review_plan.py:88
   Evidence: src/core/review/review_close.py:201
   One file per PR builds up under the repository's reviews directory forever, and a deferred plan
   keeps its failing checks marked planned at that head. The cost is small (a few bytes per PR), but
   the plan's lifecycle has nothing that owns this file.
   Fix: Unlink checks_file wherever plan_file is unlinked, or when the status read returns `closed`.

4. [nit · 3] — The close's open list calls awaiting-reviewer threads 'unanswered'
   Anchor: agents/pr-resolver.md:49
   Evidence: src/core/review/review_close.py:195
   After a close, every thread the resolver routed to Awaiting Reviewer is reported as 'unanswered'.
   The owner is told they owe replies that the status read and the resolver both say they do not.
   Fix: Have unanswered() skip threads the owner spoke last on (waiting_ids), or label them
   'awaiting reviewer'.
```

## Limits

- **One maintainer.** One person builds the project and reviews it, mostly with the tool itself.
- **Self-reported outcomes.** The agent records what happened to each review finding, and the
  probe-backed share is close to 0%.
- **Harness coverage.** Claude Code, Cursor and Codex are the verified harnesses; the Cursor CLI is
  partial. [The harness table](docs/hooks.md#harness-adapters) says what each one runs. A fourth
  harness's hooks need a `<id>.json` manifest and a `<id>.py` adapter (`normalize` and `encode`) in
  `src/harness/targets/`; its skill and agent links are separate work in `install.sh`.
- **No comparison with a plain agent yet.** No run compares this pipeline with the same agent
  without it.

## Optional add-ons

The core works in any git repository. These parts are narrower. When `addon/` holds
anything, `install.sh` asks whether to install it, and the default is no ([Add-ons](docs/install.md#add-ons)):

| Add-on | What it adds | Where it applies |
|---|---|---|
| `addon/` | The maintainer's role, writing voice (replacing the neutral `voice` skill), Kibana conventions, and the `evals`, `e2e` and `idp` skills | The maintainer's machines; evals and e2e need a Kibana repository |
| Your own files in `addon/` | Your preferences, voice or skills, in place of the maintainer's | Your fork |
| [Sourcerer](docs/architecture.md#optional-sourcerer) | Ranked code search for the main session and the reviewers | Repositories you index |

## Commands

Ask the agent in plain words: each skill's description tells the harness when to load it
([Codex goes by the name](docs/install.md#codex-skills-are-picked-by-name)), and `docs/capabilities.md` lists every skill. Two commands run in your terminal instead:

- `~/.agent/bin/elcap doctor` checks the install.
- `~/.agent/bin/elcap watch` shows the work of all three harnesses on one screen: what needs you, then the
  ongoing branches by whose move it is, with their pull request and cost ([Watch](docs/watch.md)).

![elcap watch with made-up data: two questions on top, then six branches in the groups Your move, Running and Open, with their state, pull request and cost](docs/watch.svg)

`elcap` fronts the other commands too (`elcap mem`, `elcap lint`, `elcap tool`).

## Documentation

**Set up and use**

- [Install](docs/install.md): requirements, what install changes, updating, uninstalling, moving machines
- [Hooks](docs/hooks.md): every guard rule, the adapters, and the off switches
- [Memory](docs/memory.md): how memory is written, recalled and moved
- [Watch](docs/watch.md): one screen for the sessions of every harness, what each can report, how tokens are counted

**Understand how it works**

- [Architecture](docs/architecture.md): the review and resolve workflows, where state lives, extending it
- [Glossary](docs/glossary.md): spec, persona, hunk and the rest

**Look something up**

- [Capabilities](docs/capabilities.md): what each agent and skill can reach, generated from their text
- [Dependencies](docs/dependencies.md): every pinned dependency and why it is there

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) ·
[Changelog](CHANGELOG.md) · [MIT license](LICENSE).
