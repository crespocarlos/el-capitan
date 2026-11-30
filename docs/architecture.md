# Architecture

How el-capitan is put together: the pipeline, the crew, where files live, and how to extend it.
Terms are defined in the [glossary](glossary.md).

## Who this is for

You will get value from it if you already use an AI coding agent daily and want the pipeline around
it to be reproducible: a written spec, a review with several lenses, a commit gate. It assumes you
are comfortable with git branches, worktrees, and reading shell.

It is not a plugin you install and forget. It registers hooks in your editor, blocks some shell
commands, and expects you to work in its vocabulary (`spec`, `gate`, `review`, `handoff`). If you
want an autocomplete-style assistant, this is the wrong tool.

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

Two workflows, and two explicit gates in `build`. Each arrow names its gate or its rule key in
`src/crew/core/task/next-steps.json`, the table every `next:` line prints from; `crew-lint` fails an
arrow that names neither. `build` ends at the draft PR: `crew open pr` is fire and forget, and
`respond` is a separate lane you enter with `crew resolve PR`. Once the builder and verify pass,
`crew implement` always hands straight to `crew review`, which stops at its verdict: `crew review
address`, or `crew open pr` and its Gate 2. An address round's fix goes back to review; in
`respond`, a fix made in address is reviewed again before the close pushes it.

| Layer | File | Job |
|---|---|---|
| Trigger | `rules/crew-router.mdc` | Always-on: a `crew` message loads the `crew` skill; the plain-request route to `crew implement` |
| Router and state machine | `skills/crew/SKILL.md` | Maps `crew <command>` to its handler (the README command table is generated from it), the workflows, states and gates |
| Session start | `spec-status-reconcile.sh` (`session_start` hook) | Names the active task, its state and its next command |
| Crew agents | `agents/crew-*.md` | Orchestrate multi-persona workflows (spec, review, build) |
| Runtime | `hooks/`, `src/crew/` | Guards, telemetry, and the commands the prompts call |

### `build`: build anything

Feature, bug fix, refactor, chore: the pipeline is the same. `crew-spec` picks the standard or
bug template from the content of your request.

```
crew spec https://github.com/org/repo/issues/123  # spec from an issue
crew spec <plain description>                      # or from a description
```

Stages: spec, implement, review, open-pr (Gate 2, then the commit, push and draft PR). Terminal: a
draft PR, and `crew open pr` moves the spec to `DONE`.

Gate 1 is recorded on approval: `crew-spec` stops until you approve, then runs
`crew-tool.py task-transition --move approve --task-dir "$TASK_DIR"` to move the spec to `APPROVED`. Gate 2 is the push and PR
creation in `crew-open-pr`, which shows the title, description, base, and target repository first.
Autopilot chains between gates, never through them.

A task is done once a PR for it is open; the review cycle and the merge come after and do not change
its state. The done move (`crew-tool.py task-transition done`) adds the PR to the task's PR list (a task can hold several) and
refuses an unchecked criterion and a review of a commit that does not cover `HEAD`; the review
verdict and the branch the PR came from do not decide it. It reads the review from the task
directory when `REVIEW.md` is there, and otherwise from the review directory the run recorded in the
task's `run.json`; with no review, that check is skipped. `--force` skips those checks, accepts a
free-text note instead of a PR URL, and is your decision. At session start, reconcile records the PR
it finds for each IMPLEMENTING task's branch and lists the tasks ready to mark done.

A spec's status is one of `DRAFTING`, `APPROVED`, `IMPLEMENTING`, `ON-HOLD`, or `DONE`; the reader
normalizes a legacy lowercase `done` to `DONE`.

### `respond`: answer review comments

`crew resolve PR #456` fetches every unresolved review thread on an open PR, evaluates each one,
proposes edits and replies, and resolves threads after your approval, in one batch. Stages:
address-pr, apply and check, `crew review changes` of exactly the approved, staged files, then the close
(commit, push, reply). Findings stop the run for `crew review address`; the approved plan is kept with
the PR's closes, so the same close resumes after it or in a new session. A `--no-review` answer skips
the review for that run.

Worktrees come from the tools: `crew implement` creates the implementation worktree and `crew resolve
PR` the PR's (`task-worktree`); each run first prunes the worktrees whose remote branch is gone. A
finished worktree is removed with `git worktree remove`.

## The crew

Orchestrators dispatch personas in parallel for multi-lens analysis; skills run inline for
interactive pipeline steps. Every agent is a Markdown file you can read and edit.

**crew-spec** drafts a `SPEC.md` from a GitHub issue or a description. It sends the explorer
research questions instead of the ticket so the spec describes the code as it is, asks up to three
multiple-choice questions, drafts `WHEN … THEN` acceptance criteria, then runs a silent critique
(scope and adversarial personas). Unresolved assumptions stay as `[NEEDS CLARIFICATION]` markers, and
a spec with open markers cannot be approved. The drafting rules live in the portable `spec-writing`
skill, which also works outside crew (default output `docs/specs/<slug>.md`). Personas:
`specwriter-scope`, `specwriter-adversarial`, `specwriter-explorer`.

**crew-builder** is the implementation worker. Launched by `crew implement`, which handles the branch
(or opt-in worktree), spec selection, and pattern recall, it works through each task in order, runs
per-task acceptance and spec-compliance checks, runs the spec's `tests` commands plus lint and
type-check, and writes a `REPORT.md`. Specs with more than 8 tasks run in batches of up to 6, with a
fresh worker per batch.

**crew-review** reviews a branch diff, a PR, a `SPEC.md`, staged changes, or an idea. It dispatches
reviewer personas in parallel and consolidates their findings into one numbered list, each labeled
`[blocking]`, `[attention]`, `[needs more info]`, or `[nit]`; idea and spec reviews give a verdict
(`proceed / revisit / blocked`) with `[blocking]` and `[concern]` findings. Every `[blocking]` and
`[attention]` finding is verified against the repository before it is shown; pre-existing,
linter-catchable, and previously rejected issues go to `DEFERRED.md`. Each review is persisted to
the task's `REVIEW.md`. Personas: code quality (always), adversarial, architecture, product flow,
prompt quality.

**crew-pr-resolver** processes every unresolved review thread on a PR in one batch: it loads the
project guidance for the touched paths once, challenges each thread against the code and the intent,
scores it, and proposes edits and reply text; the main session applies only what you approve. Its
verdicts are Apply, Adapt, Decide, Reject, Defer, Already Addressed, and Ask. It never touches
resolved or outdated threads.

## File layout

```
el-capitan/
├── AGENTS.md, CLAUDE.md     # Guides for agents editing el-capitan itself
├── README.md, docs/         # This documentation; README blocks are generated (crew-lint.py --write-readme)
├── VERSION, CHANGELOG.md    # Owned by release-please (release-please-config.json)
├── SECURITY.md, CONTRIBUTING.md
├── rules/                   # Canonical rules (.mdc), linked into ~/.claude/el-capitan/
├── agents/                  # Agent protocols: crew-*.md workers, reviewer-*.md and specwriter-*.md personas; references/
├── skills/                  # Skill protocols: crew-<name>/SKILL.md, spec-writing/ (with the spec templates), prompt-authoring/ (~/.agent/skills)
├── hooks/                   # Hook rules and contract.json, copied to ~/.agent/hooks (docs/hooks.md)
├── .claude/
│   ├── CLAUDE.md            # Claude Code project context
│   ├── skills               # Link to ../skills, for a Claude Code session in this checkout
│   └── settings.json        # This checkout's project settings: permissions, no hooks
├── src/crew/                # Commands grouped by responsibility; tools.json, TOOLS.md, AGENTS.md: the catalog and its guide
├── evals/                   # Hermetic test suites and the memory evaluation
└── install.sh               # Installer and uninstaller
```

## State outside the repository

```
~/.agent/
├── bin/                     # One link per catalog command
├── install-manifest.json    # What install added to your settings files, read by --uninstall
├── journal/                 # Legacy monthly journal files (import-only)
├── memory/                  # Typed units, observations/, SQLite FTS5 index, .inbox/; .sessions/ holds hook telemetry
├── archive/                 # tasks-<stamp>.tar.gz: DONE tasks `crew gc --apply` archived
├── config.json              # Optional: {"gc": {"artifacts_days": 14, "archive_days": 90, "sessions_days": 30}, "doctor": {"tasks_mb": 500, "sessions_mb": 100}, "ls": {"repo": "here"}}
└── tasks/<uuid>/            # Per-task state: SPEC.md, PROGRESS.md, REPORT.md, REVIEW.md, DEFERRED.md, HANDOFF.md
    └── .task-id             # JSON: uuid, repo_remote_url, branch, slug, created_at
```

Task state is keyed by UUID and resolved through `.task-id` against the current `git remote +
branch`, so several specs can coexist per branch. Nothing is deleted automatically: `crew gc` lists
what the retention policy selects and `crew gc --apply` removes it. An older install may hold
`~/.agent/telemetry/`, which logged raw shell commands; `crew-task.py gc --only telemetry --apply`
removes only it.

## Context budget

The always-loaded set (`personal.mdc`'s constraints and working style, the one-paragraph `crew`
trigger, `agent-output.mdc`, `memory-capture.mdc`'s criteria, `AGENTS.md`, `.claude/CLAUDE.md`) is
kept small on purpose; routing, the state machine and the engineering practices are skills.
`uv run crew-lint.py --budget` prints its estimated tokens (chars / 4) per
file and fails when the total exceeds `MAX_ALWAYS_RULE_TOKENS` in `lint_prompts.py`. For Claude Code,
`typescript.mdc` and the `prompt-authoring` skill each get a one-line `Read ... before ...` pointer in
the managed block of `~/.claude/CLAUDE.md`, so neither is charged to every request. Orchestrator
agents and skill files load per command, and memory is retrieved on demand.

Dispatched agents get repository guidance ranked for their kind and capped
(`src/crew/core/task/task_guidance.py`). The prompt names every section the cap dropped, with its file.
`scripts/dev/dispatch_stats.py dispatch-bytes <dir>` prints the bytes each prepared dispatch carries, and
`cache-report --task-dir <task>` one review run's cache counts per persona (a dev script, not installed).

**Staggered dispatch: measured, not adopted.** Dispatching the first persona, waiting, and then the rest was
measured on a Claude Code self review (2026-11-28): 92,719 shared package bytes, about 23k tokens. After a 30 s
wait, the later personas' first calls read 2,893 tokens from cache: the tools and system prefix every agent type
shares, and none of the package. Each persona is its own agent type, so its system prompt differs and the cache
diverges before the package, and Cursor has one agent definition per persona as well. Reviews dispatch every
persona in parallel. Sharing would need one agent type for every persona, with the package ahead of the
lens-specific text: a different design.

## Harness differences

The harnesses differ in ways that produce false conclusions when generalized from one; scope any "elevate the
command" or "the write was blocked" advice to the harness that produced the failure.

- **Network.** Cursor sandboxes the shell against an allowlist without `api.github.com` (`github.com`,
  `codeload.github.com` and `*.githubusercontent.com` are on it), so every `gh` call fails with
  `Get "https://api.github.com/…": Forbidden`, and `gh auth status` reports an invalid keyring token. Both are the
  network gap, not credentials: run `gh` with `required_permissions: ["full_network"]` from the start, never
  suggest `gh auth refresh`, and fix it for good by adding `api.github.com` in `~/.cursor/sandbox-policies/`.
  `curl -s -o /dev/null -w "%{http_code}" https://api.github.com` prints `000` when blocked. Claude Code does not
  sandbox the shell.
- **Workspace trust.** Claude Code ignores `permissions.allow` in `.claude/settings.json` until the workspace is
  trusted (`projects["<path>"].hasTrustDialogAccepted` in `~/.claude.json`); untrusted, a `claude -p` run refuses
  the calls that need approval. Cursor has no such gate.
- **Write boundary.** Cursor's `Write` refuses paths outside the workspace, `/tmp` included; Claude Code writes
  wherever the OS allows (`install.sh --sandbox` limits Bash).
- **Shell aliases.** An `ls` aliased to `eza` prints a symlink as `path -> target`, so `$(ls … | head -1)` captures
  the arrow; use `command ls`, or `printf '%s\n'` a known path, whenever output becomes a filename.

## Configuration

`rules/personal.mdc` is installed as an always-loaded preferences file, read in every Cursor and
Claude Code session. Edit it to set engineering philosophy, agent expectations, or any context that
should always be in scope.

### Optional: Sourcerer

[Sourcerer](https://github.com/elastic/sourcerer) gives the explorer agents ranked code search and file
reads over git repositories indexed in Elasticsearch (lexical bm25, not embeddings), as
`mcp__sourcerer__*` tools. Install it with `uv tool install
"git+https://github.com/elastic/sourcerer.git@v3.0.3"`. It is self-hosted: it needs Elasticsearch and
Kibana v9.5.0+, a `.env` with `ELASTICSEARCH_URL`, `KIBANA_URL`, and `ELASTICSEARCH_API_KEY`, and a
`sourcerer.yml` naming the sources to index; setup is in the
[project's README](https://github.com/elastic/sourcerer#quickstart). Without it the explorer agents
fall back to file reads and grep, and say so in their report. The index is lexical and holds
snapshots of refs, so a review of a branch should pass `git_ref` and confirm that ref's `status` is
`complete` through `sourcerer_refs_list`.

## Extending el-capitan

**A custom skill**: create `~/.cursor/skills/<name>/SKILL.md` with a `## Protocol` section and add a
routing row to the `crew` skill (`skills/crew/SKILL.md`). **A custom agent**: create `~/.cursor/agents/<name>.md` with
YAML frontmatter (`name`, and a `description` that names the trigger), then add a routing row.
Regular files (not symlinks) under `~/.cursor/` are add-ons: `install.sh` never overwrites them, and
the router matches a trigger to an add-on's `description`. To list your add-ons:

```bash
find ~/.cursor/agents ~/.cursor/skills -maxdepth 2 -name '*.md' ! -type l
```

The `crew` skill holds the one routing table. After changing a
routing row, run `uv run crew-lint.py --write-readme` so the README command
table follows; `crew-lint` fails while it is stale.
