# Working with the Python tools

For any agent editing `src/crew/`: the root `AGENTS.md` covers the pipeline, this file the code it runs.

## Run it, do not guess

```bash
uv run crew-lint.py --budget    # catalog, references, module cap, imports, budget
bash evals/ruff.sh check . && bash evals/ruff.sh format --check .   # Ruff, pinned in ruff.toml
uv run basedpyright             # types, against the baseline in .basedpyright
bash evals/test.sh -n auto      # every test: the dev group of pyproject.toml
```

The first two are fast and cover structure. codespell and Vale, run with the exact commands of the
`validate.yml` steps that name them, check prompt spelling and generic prose rules (`.vale/styles/Crew`:
emphasis capitals, emoji, off-glossary terms); crew-lint's `style` rules the repo-specific standard, and
`crew-lint.py --list-rules` prints every rule. Ruff (`ruff.toml`) owns generic Python style. `ruff.toml`'s `per-file-ignores` is a baseline of existing violations, as
`.basedpyright/baseline.json` is for types: delete an entry when its file is clean, never add one for
new code. Behavioral changes also need the area's suite: `uv run python evals/memory/run.py`
for memory, `bash evals/test.sh evals/tools/test_<name>.py` for one suite (a test takes `tmp`, its own
temporary directory, from `evals/conftest.py`). Suites that create temporary git repositories
(`test_harness_parity.py`, `evals/memory/run.py`) fail in the Cursor sandbox with `Operation not
permitted`: run them with full permissions and check exit codes directly, not through `tail`.

## Hooks

Hook scripts under `hooks/` are shell, exempt from the module ceiling, and obey one contract, pinned by
`evals/tools/test_harness_parity.py`. A rule reads the normalised event `crew-hook.py` gives it and
answers in no harness's format: a deny is `{"deny": MESSAGE}`, no objection is exit `0` with no output,
an unreadable input is one stderr line and exit `0`; the adapter in `src/crew/harness/` encodes it.

- **One guard per event, a function per rule.** A new shell rule is a `rule_<name>` function in
  `guard/shell.sh`, called through `rule` (its own subshell, off switch and failure handling); a file
  rule is a verdict in `lib/spec_guard.py`. A rule a harness's deny rules hold goes in `DEMOTED`.
- **Register a new hook in both configs;** `crew-lint.py` fails an unregistered one, which guards nothing.
- **Pin both directions in `evals/tools/hook_cases.py`,** the verdict contract: a new rule adds its allow
  and deny cases there, and a new hook file is classified in it.

## Interpreter and dependencies

The tools run on a uv-managed CPython 3.12+ in `~/.agent/venv`, which `install.sh` builds from
`pyproject.toml` and `uv.lock` (`uv sync --frozen`); in the checkout, `uv run` uses `.venv`. A new
dependency is pinned in both files, gets one line in `docs/dependencies.md`, and is never imported on
a hook or hot command path (PyYAML loads inside the functions that read YAML).

## The catalog decides what exists

`src/crew/tools.json` lists the commands, and only they are installed: `install.sh` links the catalog,
not directories, so a module cannot leak into the command surface. Modules and data files are found on
disk and carry no entry. Fields, naming and the steps to add a command: `TOOLS.md`.

## Features that live inside existing commands

A feature that fits an existing command is a subcommand or flag plus modules, never a new top-level
command (it costs always-on router budget). Added this way:

- `crew-verify.py` (`task_verify*.py`): the base branch's CI, run by the mirror of its `run:` steps
  (else the `AGENTS.md` `gates` block), and an optional `gates.json` (TOOLS.md "Gates and cost"). The
  mirror never runs a release workflow, a job with `if:` or a publish command (`task_verify_sources.py`);
  the `task-report` verb (`task_builder_report.py`) checks a builder report against the result.
- `crew-task.py` writes task state (`task_gates.py`, `task_worktrees.py`, `task_gc.py`; subcommands in
  `--help`). `lock write|remove` handles the `.crew-worker.lock` the worker-tree rule reads, and the
  builder is exempt through `CREW_WORKER_TASK`; `worktree check <tree>` answers `ok`,
  `on-feature-branch` exit 4 or `dirty` exit 5; `gc` applies the retention policy of
  `~/.agent/config.json`.
- `crew-ls.py` only reads, but for `--report --write-readme DIR`, which rewrites the README's
  review-numbers block (`ls_report.py`); its flags are in `--help`, and all its views run over
  `ls_data.py`, which the TUI imports too. `crew-tool.py task-log --metric` validates `stage_start`,
  `stage_end` and `tokens_reported` (`task_progress.py`).
- `crew-doctor.py` (`doctor_checks.py`): install health; `--mcp` (owner only) writes the MCP role map.
- `crew-review-findings.py capture` and `crew-tool.py review-finish` (`review_render.py`,
  `review_consolidate.py`, `review_findings.py`); `crew-tool.py review-dispatch` records skips and
  optional slices (`assemble_inputs.py` decides, `assemble_build.py` writes).
- Prose for these stages lives in linked `references/` files (`stage-rules.md`, `worker-dispatch.md`).

## Settings a repository declares in its AGENTS.md

el-capitan is project-agnostic: nothing about a target repo is guessed from its job or branch names.
A repo opts in with a line in its root `AGENTS.md`, read by `lib.files.agents_setting` (a line in a
code fence is not a setting). Each setting is optional, with one default.

| Setting | Format | Default when absent |
|---|---|---|
| `gates` | a fenced block, one `<name>: <command>` per line, `env: NAME=value` for shared variables | CI workflow steps first; with neither, `verify` says NOT VERIFIED |
| `landing_bases` | `landing_bases: ^\d+\.\d+$ ^\d+\.x$` (space separated), or a fenced block, one pattern per line | the default branch is the only normal base |
| `worktree` | `worktree: true` | the worker branches off the default branch in the current checkout |
| `e2e` | `e2e: npm run e2e` (the script `crew-e2e` runs) | no e2e run; job names are never guessed |
| `mcp` | `mcp: docs=a,b code_search=c`: every role's servers (`mcp_roles.py`); a role left out has none | the home role map |
| `architecture` | `architecture: <label>=<regex>; …` (`TOOLS.md` → Lens selection) | its key in `~/.agent/config.json` |
| `full_review` | `full_review: ^hooks/ \.sql$` (space-separated regular expressions searched in each changed path): a match rules out the light review | size and the lens rules decide |

- A `landing_bases` pattern must match the whole branch name (`^\d+\.x$` matches `9.x`, not
  `feat/9.x-fix`). A merged PR into a matching base is `landed: yes (backport to <base>)` in `crew ls`,
  and `crew open pr` opens against it without the stack message; any other non-default base is `no`.
- `verify`'s Node pin, unreadable CI and prose checks: `TOOLS.md` "Gates and cost".
- The worktree question is asked once per repo (`worker-dispatch.md`); the choice lives in
  `<git dir>/crew-worktree` and in a `WORKTREE:` line of the task's PROGRESS.md.

## Naming

`TOOLS.md` "Naming" covers commands, modules, audiences and renames. `hooks/`, `rules/`, `agents/` and
`skills/` are the caller surface: `rg -n "agent/bin/" hooks rules agents skills install.sh` lists it.

## Module layout

```
src/crew/
  tools.json  TOOLS.md   the command catalog and its contracts
  tools/          the agent tools: crew-tool.py and the agent commands
  scripts/        the owner's commands: doctor, lint, ls, inbox, evals, nightshift e2e
  lib/            shared helpers (each module's docstring says what it owns)
  core/           the domain logic, no entry points: task/ review/ memory/ evals/ maintenance/
                  (crew-lint and its lint_* families, the doctor checks)
  harness/        hook runtime and the per-harness adapters
```

Rules that crew-lint enforces (crew-lint rule names in parentheses; the rest is Ruff):

- No module over 600 lines, entry points included, in every package under `src/crew/` and in
  `tui/` (`module-size`). An entry point holds argument handling and exit codes; logic lives in modules.
- No function over 50 statements (Ruff `PLR0915`): the branch boundary inside it is a function.
- Every function carries a return annotation (Ruff `ANN201`/`ANN202`).
- No docstring or comment narrates history: earlier behavior, measurements, incidents
  (`no-incident-narration`).
- No prompt, doc, hook or tool names a removed command form (`removed-command-form`).
- Prose a model reads is a `prompts/*.md` template beside its module, filled by `lib.markdown.fill`
  (`prose-in-code`; `lint_files.TEMPLATES` selects them). A template holds prose paragraphs only; the
  document around it is built in Python. Fields are `{{ name }}`; a literal `{{`, `{%` or `{#` is a
  string expression such as `{{ '{{' }}`. Error and help messages stay in code.
- Any Markdown document is built from `lib.markdown` `Section`s and rendered by `render_section`,
  `render_document`, `render_joined`, `render_spaced` or `render_round_trip` (`one-renderer`); line
  outputs (doctor lines, table rows) are not documents. A rendered block may be another `Section`'s
  body, and the renderer writes the blank lines between parts. A heading is a `Section`'s heading, never
  a literal joined into lines or written with its text in one literal (`f"## Tasks\n\n{body}"`), so each
  heading exists once, as a constant that parsers and lenses look up; only `lib/markdown.py` writes or
  imports the `---` separator (`RULE`).
- An import crosses packages only along an edge the `package-edges` block in TOOLS.md declares
  (`package-direction`).
- `atomic_write`, `gh`, `read_json_object`, `slug_from_url` and the UTC stamp are each defined once, and
  PROGRESS.md is touched only by `core/task/task_progress.py` (`single-owner`).
- **Git lives in `lib/git.py`, and `gh` in `lib/github.py`** (`direct-git`). No other Python module
  builds a `git` or `gh` argv, because a hand-rolled call reads empty output when git fails and then
  acts on it. Import the helper for the question (root, branch, remote, ancestry, blob, diff base) and
  let `GitError` reach the caller. A prompt asks a tool (`crew_repo_facts`,
  `crew_task_worktree`, `crew_pr_read` for a PR, its diff, threads, head files, a repository or an
  issue), never git; raw git stays only where the user approved a mutation, and raw `gh` only for a
  mutation or a search, because the hooks decide on the command text the caller wrote. Local reads use
  git alone; the network reads (`default_branch`, `fetch_remote`, `remote_tip`, `behind_count`) try
  `gh` first because it carries the authentication, fall back to git, and raise naming both.

## Imports

Every `crew` import is `crew.<package>.<module>`, in tools and tests alike; `crew_tui` is the one other
root and imports `crew`, never the reverse. Nothing touches `sys.path`. A module never runs a sibling command as a
process to reach its logic (`no-sibling-subprocess`): it imports the module that holds it.

## The task status contract

A spec's metadata is its YAML frontmatter, a typed `SpecMeta` (`spec_meta.py`). `task_status.py` owns
`status:`, read and written by line with the py39 guard's stdlib reader; no writer invents a spelling.

- The states are `DRAFTING`, `APPROVED`, `IMPLEMENTING`, `ON-HOLD`, and `DONE`; `ABANDONED` is a
  user-only side state. They are uppercase, and a status may carry a suffix after the token
  (`ON-HOLD (auto-hold: …; was APPROVED)`).
- Reads normalize (`head`): a legacy `done` and a `DONE` are one state. `token` rejects anything
  outside the set and names the allowed values, so a typo fails there.
- Writers emit the canonical spelling. `DONE` is written only by the done move
  (`crew-tool.py task-transition done`), once a PR for the task is open; the builder never writes a
  status, and a hand-written value skips the gate that records the PR and checks the criteria and the
  reviewed commit.
- A task's PR list is the PR URLs in its PROGRESS.md (`task_progress.pr_urls`): the `PR opened:` of
  its DONE transition and a `PR:` entry for each later one. `mark-done` and `reconcile --apply`
  (`task_prs.py`) append through `task_progress.append_pr`; the issue is the spec's `issue:`, else its first issue URL.

## Persistent memory

`crew-mem.py` keeps typed Markdown units in `~/.agent/memory` (SQLite FTS5 is a rebuildable index),
scoped by the upstream repository's bare name so forks and worktrees share it. Code, docs, and user
instructions win over it. Contract: `skills/crew-memory/references/contract.md`.

## Exit codes

Callers depend on this contract:

| Code | Meaning |
|---|---|
| `0` | Success, including "nothing to do" |
| `1` | The command ran and found a problem (lint finding, failed check) |
| `2` | Invalid invocation, or the infrastructure the command needs is unavailable |

Every other code is a named `EXIT_*` constant in its source module and has one row here
(`evals/tools/test_command_names.py` checks both ways; a bare `return 3` fails it):

| Command | Code | Meaning | Source |
|---|---|---|---|
| `crew-verify.py` | `3` | NOT VERIFIED: every gate passed, but the run was partial (mirror steps skipped) or only prose checks exist (`2` with `--strict`) | `core/task/task_verify_env.py` |
| `crew-verify.py --wait` | `4` | still running when `--wait-timeout` ran out; do not hand off | `core/task/task_verify.py` |
| `crew-task.py worktree check` | `4` | on a feature branch: use it as is | `core/task/task_worktrees.py` |
| `crew-task.py worktree check` | `5` | the tree is dirty | `core/task/task_worktrees.py` |
| `crew-tool.py mem-write` | `3` | duplicate candidates found; nothing written | `core/memory/memory_add.py` |
| `crew-mem.py import-inbox` | `3` | every draft was a duplicate; nothing imported | `core/memory/memory_inbox.py` |
| `crew-nightshift-e2e.py` | `3` | the server did not answer on its port | `scripts/crew_nightshift_e2e.py` |

A command that cannot proceed says why on stderr and exits `2`: `lib.cli.fail(message)`, never
`raise SystemExit("message")`, which exits `1` (crew-lint `no-systemexit-str`). Parsers are plain
`argparse.ArgumentParser(...)`, a required subcommand group `parser.add_subparsers(dest=...,
required=True)`. Silence with `0` is for a genuinely empty result: "nothing found" must be
distinguishable from a failure to look.

## Output

Human-facing commands print a table or prose to stdout. Anything an agent parses offers `--json`: valid
JSON on stdout, diagnostics on stderr, nothing interleaved. Output that can grow without bound accepts
`--max-chars` or `--limit`, and truncation prints a marker naming what was dropped and how to get the
rest, because a model that receives a cut list assumes it was complete.

## Glossary

One term per concept across every rule, agent, skill and reference (Vale's `Crew.Glossary` fails the
off-glossary synonyms it knows; crew-lint `glossary-terms` keeps this the one glossary). Load the `prompt-authoring` skill before writing or editing a prompt file.

| Term | Meaning |
| --- | --- |
| persona | A dispatched reviewer, critic or explorer: one lens over one artifact, read-only (`reviewer-*`, `specwriter-*`) |
| orchestrator | The `crew-review` or `crew-spec` skill, run inline in the main session; it dispatches personas |
| worker | A dispatched agent that produces a stage's work: `crew-builder` (writes) or `crew-pr-resolver` (read-only) |
| gate | A user approval only: Gate 1 approves SPEC.md, Gate 2 approves the PR in `crew open pr` |
| verification | The checks a stage runs (tests, lint, `crew-verify.py`); never called a gate |
| label | A finding's severity, from the one table in `agents/references/reviewer-contract.md` (code, spec and idea modes) |
| closing confirmation | The build workflow's one journal and memory question, asked after `crew open pr` opens the PR (the respond workflow's: `+ journal`) |

## Authoring agent and skill files

- **Frontmatter keys are harness-specific.** Cursor reads `name`, `description`, `readonly` and
  `is_background`, ignores `tools` and `maxTurns`, and inherits every parent tool, MCP included, so
  `readonly: true` is its only tool restriction. Claude Code reads `tools` and `maxTurns` and ignores
  `readonly`, so `maxTurns` binds there only, every turn budget is prose-enforced in Cursor, and `tools`
  speaks Claude Code ids. `tool_budget` is read by neither harness: it is a persona's tool-call budget,
  stated once in its text and kept two turns under `maxTurns` (`persona-turn-budget`). Frontmatter
  carries no harness comments and no `model:`.
- **Explorer budget** — `specwriter-explorer.md` declares 12 tool calls (the protocol and lookups reads
  included) and `maxTurns: 13` (one more for the report); change both together.
- **A dispatched agent has an allowlist; the docs and code-search servers come from the role map.** A
  deny list cannot keep out claude.ai connectors, plugin servers or tools the harness adds later, so
  each dispatched agent's `tools:` line names exactly its class's native tools and ends with the YAML
  comment `  # {{mcp_servers}}`. Install replaces the comment
  with one `, mcp__<server>__*` per server the home role map (`mcp` of `~/.agent/config.json`,
  written by `crew-doctor.py --mcp`) gives a role (removes it when none is), writing the agent into
  each harness's agents folder as a regular file, recorded in the install manifest (`rendered_agents`)
  and removed by uninstall; the SessionStart hook `agents-refresh.sh` rewrites a copy gone stale, and
  `crew doctor` fails one still stale. The classes are `AGENT_CLASSES` in `lint_prompts.py`, and
  `crew-lint`'s `agents-inherit-tools` fails any other line, a missing placeholder, or a `disallowedTools`:
  - **Read-only class** (`READONLY_AGENT_TOOLS`, every persona, explorer and critic): `Read, Grep, Glob`.
  - **`crew-pr-resolver`** (`RESOLVER_AGENT_TOOLS`): plus `Bash`, for `gh` reads and probes.
  - **`reviewer-probe`** (`PROBE_AGENT_TOOLS`): plus `Write` and `Bash`, for its throwaway artifact.
  - **`crew-builder`**: no `tools:` line; it inherits.

  With Bash, "never edits, pushes or posts" (the resolver) and "no edit outlives the run" (the probe)
  are instructions, not denies, and Claude Code, which ignores `readonly`, holds the resolver to its
  read-only promise by instruction only. Every `mcp__<server>__<tool>` id resolves against
  `mcp_servers` and every native id against `native_tools` in `tools.json` (`tool-id-unknown`), so a
  typo fails: register a new one there, never only in prose. The configured servers are assumed
  read-only (search, read and list tools); name only such servers in `mcp`.
- **`readonly: true` is enforced, not copied.** `crew-lint`'s `missing-readonly` rule fails any agent
  under `agents/` that omits it, except the classes `AGENT_CLASSES` in `lint_prompts.py` exempts.
  Two workers write: `crew-builder` the change it was dispatched to make, and `reviewer-probe` one
  throwaway artifact, run and deleted; the orchestrators are skills, where `readonly` never applies.
  `crew-pr-resolver` is a read-only analysis subagent: the main session creates its worktree before
  dispatch and applies the plan it returns as its final message. Add a class there when an agent
  must write, so the reason is reviewable.
- **Backgrounding is a call-site field.** Set `run_in_background: true` on the dispatch that needs it;
  `is_background` in frontmatter would state the same fact twice with no check that the copies agree.
- **Skill files** follow the workflow header, execution model, numbered steps shape;
  `crew-commit/SKILL.md` is the canonical example. Material a step needs only sometimes goes in
  `references/` and is linked, not inlined. An agent or skill file stays under 11,500 bytes, and
  `crew-lint --budget` fails one above 90% of that and the always-on set above 95% of its token ceiling
  (`prompt-headroom`), so the next edit has room.
- **A handoff trailer prints a tool's `next`.** The step after a stage has one owner,
  `core/task/next-steps.json`, resolved from facts by `core/task/task_next.py`: a stage tool returns it as `next`
  (review-finish, review-close, task-ship, task-prepare), and `crew_next_step` answers for a stage that ends in no
  tool, which the skill names (`stage`, with a `subject` the command takes). A file that hands work on ends with one
  `> Next: <the \`next\` of \`crew_…\`>` line, printed as written. `crew-lint` fails a trailer not at the end,
  duplicated, or naming no such tool, a `> Next:` naming a `crew` command, a stray `Next:`, and a stage key
  the table has no rule for.

## Editing and tests

Text changes follow the root `AGENTS.md` "Editing" section. A test goes in the area's file in
`evals/tools/` or `evals/reviewer/` (one file per tool or family), hermetic (no network, no API key);
CI runs every `test_*.py` there. Run a command in process with `evals/tools/cli_runner.py` unless the
test is about the process itself; the runner shares imported modules between calls, so a tool reads
HOME and the environment at call time, never at import. Otherwise follow the `crew-testing` skill.
