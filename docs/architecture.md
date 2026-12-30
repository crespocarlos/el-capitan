# Architecture

How el-capitan is put together: the workflows, the agents and skills, where files live, and how to extend it.
Terms are defined in the [glossary](glossary.md).

el-capitan is for people who already use a coding agent daily and want focused tools around it.
It registers hooks that protect secrets and destructive actions without requiring every change to
pass through a workflow. Implementation stays with the harness, including any separate worker or
worktree the agent starts.

## How it works

```mermaid
flowchart TB
    subgraph build["build"]
        direction LR
        issue["create-issue"] -.->|"build.issue.filed"| impl["edit + verify"]
        impl -->|"optional"| review["review"]
        review -->|"build.review.block"| address["address"]
        address -->|"build.address.self"| review
        review --> ship["commit, push, or open PR"]
    end

    subgraph respond["respond: elcap resolve PR"]
        direction LR
        resolver["pr-resolver plan"] --> apply["apply selected fixes + check"]
        apply -->|"respond.close.unreviewed"| rreview["review changes"]
        rreview -->|"respond.changes.block"| raddress["address"]
        raddress -->|"respond.address.any"| close
        raddress -->|"respond.address.any"| rreview
        rreview -->|"respond.changes.pass"| close["close: commit, push, reply + resolve"]
        close -->|"respond.push.pushed"| replied(["threads answered"])
    end

    memory[("memory")]
    review -.-|"recall"| memory
    resolver -.-|"recall"| memory
    reviewer["reviewer, standalone"] -.-|"recall"| memory
```

Each arrow names a current capability. Plain output states the next action from facts already
checked; no stage trailer or stage-command table is required.

| Layer | File | Job |
|---|---|---|
| Specialized skills | `skills/lens-review`, `skills/resolve-pr` | Independently callable review and resolve flows |
| Session start | `agents-refresh.sh` (`session_start` hook) | Re-renders an agent file that went stale |
| Workers and personas | `agents/*.md` | The PR resolver, the reviewer personas |
| Runtime | `hooks/`, `src/` | Guards, telemetry, and the tools the prompts call |
| Watch | `src/harness/sessions/`, `src/scripts/watch/` | One reader per harness's session logs, and the [`elcap watch`](watch.md) list and screen that join them by branch |

A plain code change is edited and verified directly. Review and resolve remain independently callable
specialized skills; small changes can use a light review, while `full_review:` paths receive the
selected lenses.

### Plain changes

Feature, bug fix, refactor or chore: the calling agent chooses whether a spec, review, or specialized
skill adds value. No wrapper is required for a plain change.

```text
edit the requested files
run verification
```

Plain output names only a dependency or decision that the checked facts actually establish.

## Agents and skills

Every agent and skill is a Markdown file you can read and edit.

- **lens-review** (a skill) reviews a branch, a PR, a spec, staged changes or an idea. It dispatches
  personas in parallel and merges their findings into one list labelled `[blocking]`, `[attention]`,
  `[needs more info]` or `[nit]`. Every blocking and attention finding is checked against the
  repository before it is shown, and each gets a recorded outcome. The personas: core (every code
  review), conventions (every code review but a light one), attack, impact, acceptance, prompts.
- **pr-resolver** (a read-only worker) challenges each review thread, and each failing CI check
  from an excerpt of its job log, against the code and proposes Apply, Adapt, Decide, Reject, Defer,
  Already Addressed or Ask. The main session applies only what you approve.
- **plan-style** is an independently callable skill: plan and bug-plan templates, design options and
  invariants. It shapes a plan and leaves approval and storage to the harness; it is not a
  predecessor to editing.

## File layout

```text
el-capitan/
├── AGENTS.md, CLAUDE.md     # Guides for agents editing el-capitan itself
├── README.md, docs/         # This documentation
├── VERSION, CHANGELOG.md    # Owned by release-please
├── rules/                   # Always-loaded rules (.mdc)
├── agents/                  # Workers and personas; references/
├── skills/                  # Skills: <name>/SKILL.md, plan-style/, prompt-authoring/
├── hooks/                   # Hook rules and contract.json (docs/hooks.md)
├── .claude/                 # Claude Code context and this checkout's settings (no hooks)
├── src/                # The tools; tools.json is the catalog, TOOLS.md its contracts
├── tests/                   # Hermetic test suites
├── evals/                   # The memory and reviewer evals, and the live harness matrix
└── install.sh               # Installer and uninstaller
```

## State outside the repository

```text
~/.agent/
├── bin/                     # One link per catalog command
├── install-manifest.json    # What install added to your settings files
├── memory/                  # Typed units, the search index, .inbox/, session telemetry
├── journal/                 # `journal-entry` skill entries
├── state/questions/         # Questions open now, for `elcap watch` (docs/watch.md)
└── config.json              # Optional settings (docs/install.md)
```

Review runs write their own directory under `~/.agent`. Nothing is deleted automatically but a saved question, once it is
closed.

## Context budget

The always-loaded set (`core.mdc`, `AGENTS.md`, `.claude/CLAUDE.md`) stays small; the engineering practices are skills, loaded when
used. Add-on rules load too when they are on, but the budget does not count them. `uv run elcap lint --budget` prints each file's estimated
tokens and fails when the total passes `MAX_ALWAYS_RULE_TOKENS` (`lint_prompts.py`) or a prompt
file passes 90% of its ceiling.

A dispatched agent gets the repository guidance ranked for its kind and capped
(`src/core/repo/guidance.py`); its prompt names every section the cap dropped.

Staggered dispatch was measured, not adopted (2026-11-28): each persona is its own agent type, so
the later personas' cache held only the shared system prefix (2,893 tokens), none of the 23k-token package.

## Harness differences

Advice such as "elevate the command" or "the write was blocked" holds only for the harness that
produced it.

- **Network.** Cursor's shell sandbox does not allow `api.github.com`, so every `gh` call fails with
  `Forbidden` and `gh auth status` reports an invalid token. The cause is the network, not your
  credentials: run `gh` with `required_permissions: ["full_network"]`, or add `api.github.com` in
  `~/.cursor/sandbox-policies/`. Claude Code does not sandbox the shell.
- **Workspace trust.** Claude Code ignores `permissions.allow` in `.claude/settings.json` until the
  workspace is trusted; untrusted, a `claude -p` run refuses calls that need approval.
- **Hook trust.** Codex runs a hook only after you trust it in the Codex CLI's `/hooks`
  ([Install](install.md#codex-trust-the-hooks-once)).
- **Write boundary.** Cursor's `Write` refuses paths outside the workspace, `/tmp` included.
- **Scheduling.** el-capitan has no scheduler. A periodic PR follow-up is the harness's own scheduler
  running "follow up on PR N" (`/loop` in Claude Code), which `resolve-pr` answers from one status
  read, dispatching a resolver only when a thread or a new failing check waits on the owner.
- **Shell aliases.** An `ls` aliased to `eza` prints a link as `path -> target`; use `command ls`
  when output becomes a filename.

## Configuration

`rules/core.mdc` is loaded in every session: the precedence, the hard constraints and the working
style. Put your own engineering preferences and the context that should always be in scope in a
[add-on](install.md#add-ons) rule of your own (`addon/rules/me.mdc`) instead of editing it, so a
`git pull` never conflicts there.

### Optional: Sourcerer

[Sourcerer](https://github.com/elastic/sourcerer) gives the main session and the reviewers ranked code search over
repositories indexed in Elasticsearch. Install it with
`uv tool install "git+https://github.com/elastic/sourcerer.git@v3.0.3"`. It is self-hosted: it needs
Elasticsearch and Kibana 9.5.0+, and its
[quickstart](https://github.com/elastic/sourcerer#quickstart) covers the setup. Without it they
use file reads and grep, and say so in their output.

## Extending el-capitan

- **A skill:** create `~/.cursor/skills/<name>/SKILL.md` with an independent trigger and contract.
- **An agent:** create `~/.cursor/agents/<name>.md` with `name` and a `description` that names its
  independent trigger.

Regular files (not links) under `~/.cursor/` are your add-ons: `install.sh` never overwrites them.
