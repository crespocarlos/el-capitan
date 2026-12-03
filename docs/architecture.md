# Architecture

How el-capitan is put together: the workflows, the crew, where files live, and how to extend it.
Terms are defined in the [glossary](glossary.md).

el-capitan is for people who already use a coding agent daily and want a reproducible process around
it. It registers hooks that block some shell commands and expects you to work in its vocabulary
(`spec`, `gate`, `review`, `handoff`); it is not an autocomplete assistant.

## How it works

```mermaid
flowchart TB
    subgraph build["build"]
        direction LR
        issue["create-issue"] -.->|"build.issue.filed"| spec["specwriter"]
        spec -->|"Gate 1"| impl["builder + verify"]
        impl -->|"build.implement.all_passed"| review["review"]
        review -->|"build.review.block"| address["address"]
        address -->|"build.address.self"| review
        review -->|"build.review.pass"| openpr
        subgraph openpr["open-pr (ship)"]
            direction LR
            describe["title, body, base"] -->|"Gate 2"| ship["commit, push, draft PR"]
        end
        ship -->|"build.open-pr.opened"| done(["PR opened"])
    end

    subgraph respond["respond: crew resolve PR"]
        direction LR
        resolver["pr-resolver plan"] -->|"approval gate"| apply["apply + check, staged"]
        apply -->|"respond.close.unreviewed"| rreview["review changes"]
        rreview -->|"respond.changes.block"| raddress["address"]
        raddress -->|"respond.address.any"| close
        raddress -->|"respond.address.any"| rreview
        rreview -->|"respond.changes.pass"| close["close: commit, push, reply + resolve"]
        close -->|"respond.push.pushed"| replied(["threads answered"])
    end

    memory[("memory")]
    spec -.-|"recall"| memory
    review -.-|"recall"| memory
    resolver -.-|"recall"| memory
    reviewer["reviewer, standalone"] -.-|"recall"| memory
```

Each arrow names a current capability. Plain output states the next action from facts already
checked; no stage trailer or stage-command table is required.

| Layer | File | Job |
|---|---|---|
| Trigger | `rules/crew-router.mdc` | Always on: plain requests edit and verify |
| Specialized skills | `skills/crew-review`, `skills/crew-resolve` | Independently callable review and resolve flows |
| Session start | `spec-status-reconcile.sh` (`session_start` hook) | Names the active task, its state and its next command |
| Workers and personas | `agents/*.md` | The builder, the PR resolver, the reviewer and spec personas |
| Runtime | `hooks/`, `src/crew/` | Guards, telemetry, and the tools the prompts call |

A plain code change is edited and verified directly. Review and resolve remain independently callable
specialized skills; small changes can use a light review, while `full_review:` paths receive the
selected lenses.

### Plain changes

Feature, bug fix, refactor or chore: the calling agent chooses whether a spec, review, or specialized
skill adds value.

```text
edit the requested files
run verification
```

The next action is stated in plain language when it depends on external state. Read-only checks that
are cheap run immediately.

## The crew

Every agent and skill is a Markdown file you can read and edit.

- **crew-spec** (a skill) sends the explorer research questions, asks up to three multiple-choice
  questions, drafts `WHEN … THEN` acceptance criteria, then runs the scope and adversarial critics.
  A spec with an open `[NEEDS CLARIFICATION]` marker cannot be approved. The drafting rules are the
  `spec-writing` skill, which also works outside crew.
- **crew-builder** (a worker) implements the tasks in order, checks each against the spec, runs the
  spec's tests, lint and type-check, and writes `REPORT.md`. A spec runs in small batches, with a
  fresh worker per batch from the implementation dispatch contract.
- **crew-review** (a skill) reviews a branch, a PR, a spec, staged changes or an idea. It dispatches
  personas in parallel and merges their findings into one list labelled `[blocking]`, `[attention]`,
  `[needs more info]` or `[nit]`. Every blocking and attention finding is checked against the
  repository before it is shown, and each gets a recorded outcome. The personas: code quality
  (always), adversarial, architecture, product flow, prompt quality.
- **crew-pr-resolver** (a read-only worker) challenges each review thread against the code and
  proposes Apply, Adapt, Decide, Reject, Defer, Already Addressed or Ask. The main session applies
  only what you approve.

## File layout

```text
el-capitan/
├── AGENTS.md, CLAUDE.md     # Guides for agents editing el-capitan itself
├── README.md, docs/         # This documentation; the README's tables are generated
├── VERSION, CHANGELOG.md    # Owned by release-please
├── rules/                   # Always-loaded rules (.mdc)
├── agents/                  # Workers and personas; references/
├── skills/                  # Skills: crew-<name>/SKILL.md, spec-writing/, prompt-authoring/
├── hooks/                   # Hook rules and contract.json (docs/hooks.md)
├── .claude/                 # Claude Code context and this checkout's settings (no hooks)
├── src/crew/                # The tools; tools.json is the catalog, TOOLS.md its contracts
├── evals/                   # Hermetic test suites and the memory evaluation
└── install.sh               # Installer and uninstaller
```

## State outside the repository

```text
~/.agent/
├── bin/                     # One link per catalog command
├── install-manifest.json    # What install added to your settings files
├── memory/                  # Typed units, the search index, .inbox/, session telemetry
├── archive/                 # DONE tasks that crew gc --apply archived
├── config.json              # Optional settings (docs/install.md)
└── tasks/<uuid>/            # SPEC.md, PROGRESS.md, REPORT.md, REVIEW.md, DEFERRED.md, HANDOFF.md
    └── .task-id             # uuid, repo_remote_url, branch, slug, created_at
```

A task is found through `.task-id` against the current remote and branch, so several specs can
share a branch. Nothing is deleted automatically: `crew gc` lists what the retention policy selects
and `crew gc --apply` removes it.

## Context budget

The always-loaded set (`personal.mdc`, the `crew` trigger, `agent-output.mdc`, `memory-capture.mdc`,
`AGENTS.md`, `.claude/CLAUDE.md`) stays small; routing, the state machine and the engineering
practices are skills, loaded per command. `uv run crew-lint.py --budget` prints each file's estimated
tokens and fails when the total passes `MAX_ALWAYS_RULE_TOKENS` (`lint_prompts.py`) or a prompt
file passes 90% of its ceiling.

A dispatched agent gets the repository guidance ranked for its kind and capped
(`src/crew/core/task/task_guidance.py`); its prompt names every section the cap dropped.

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
- **Shell aliases.** An `ls` aliased to `eza` prints a link as `path -> target`; use `command ls`
  when output becomes a filename.

## Configuration

`rules/personal.mdc` is loaded in every session: the precedence, the hard constraints and the working
style. Put your own engineering preferences and the context that should always be in scope in a
local [add-on](install.md#add-ons) rule instead of editing it, so a `git pull` never conflicts.

### Optional: Sourcerer

[Sourcerer](https://github.com/elastic/sourcerer) gives the explorer personas ranked code search over
repositories indexed in Elasticsearch. Install it with
`uv tool install "git+https://github.com/elastic/sourcerer.git@v3.0.3"`. It is self-hosted: it needs
Elasticsearch and Kibana 9.5.0+, and its
[quickstart](https://github.com/elastic/sourcerer#quickstart) covers the setup. Without it the
explorers use file reads and grep, and say so in their report.

## Extending el-capitan

- **A skill:** create `~/.cursor/skills/<name>/SKILL.md` with an independent trigger and contract.
- **An agent:** create `~/.cursor/agents/<name>.md` with `name` and a `description` that names its
  independent trigger.

Regular files (not links) under `~/.cursor/` are your add-ons: `install.sh` never overwrites them.
