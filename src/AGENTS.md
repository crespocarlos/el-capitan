# Working with the Python tools

For any agent editing `src/`: the root `AGENTS.md` covers the pipeline, this file the code it runs.

## Run it, do not guess

```bash
uv run elcap lint --budget      # catalog, references, module cap, imports, budget
bash scripts/dev/ruff.sh check . && bash scripts/dev/ruff.sh format --check .   # Ruff, pinned in ruff.toml
uv run basedpyright             # types, against the baseline in .basedpyright
bash tests/test.sh -n auto      # every test: the dev group of pyproject.toml
bash tests/test.sh --changed -n auto   # while iterating: only the suites the change since origin/main reaches
```

`--changed` is a fast inner loop, not verification: a change is verified by the full run above.

codespell, run with the exact command of the `validate.yml` step that names it, checks prompt spelling;
`elcap lint`'s `style` rules are the writing standard (emphasis capitals, emoji and off-glossary terms among them), and
`elcap lint --list-rules` prints every rule. Ruff (`ruff.toml`) owns generic Python style. `ruff.toml`'s `per-file-ignores` is a baseline of existing violations, as
`.basedpyright/baseline.json` is for types: delete an entry when its file is clean, never add one for
new code. Behavioral changes also need the area's suite: `uv run python evals/memory/run.py`
for memory, `bash tests/test.sh tests/test_<name>.py` for one suite (`tmp` fixture: `tests/conftest.py`). Suites that create temporary git repositories
(`test_harness_parity.py`, `evals/memory/run.py`) fail in the Cursor sandbox with `Operation not
permitted`: run them with full permissions and check exit codes directly, not through `tail`.

## Hooks

A hook rule is a `python` module named in `hooks/contract.json`: it runs in `elcap hook`'s process
(`harness/runtime/guard/` for the shell guard, `harness/runtime/rules/` for the rest), keeps the module ceiling, and
needs no `jq`. The one script left, `hooks/agents-refresh.sh`, is exempt from the ceiling. All obey one contract, pinned by
`tests/test_harness_parity.py`: a rule reads the normalised event `elcap hook` gives it and
answers in no harness's format: a deny is `{"deny": MESSAGE}`, no objection is `{}`,
an unreadable input is one stderr line; the adapter in `src/harness/` encodes it.

- **One guard per event, a function per rule.** A new shell rule is a function in
  `harness/runtime/guard/`, listed in `RULES` of `shell.py` (off switch and failure handling included); any other
  rule is its own module with `run(event, env, hooks, errors)`, listed in `hooks/contract.json`. A rule a harness's deny rules hold goes in `DEMOTED` of
  `shell.py`, as `local-pr-ref` and `pr-repo` do.
- **Register a new hook in both configs;** `elcap lint` fails an unregistered one, which guards nothing.
- **Pin both directions in `tests/hook_cases.py`,** the verdict contract: a new rule adds its allow
  and deny cases there, and a new hook file is classified in it.

## Hard stops

A refusal stays only when it protects data, a secret or an irreversible action.

| Where | Stops |
|---|---|
| `harness/runtime/guard/` | all in Python, in `elcap hook`'s process: `too-complex`, `owner-only`, `launchers`, `destructive-git`, `pr-draft`, `commit-format`, `source-edit`, `credentials` (last, its own contract rule), and the demoted `local-pr-ref`, `pr-repo` |

## Interpreter and dependencies

The tools run on a uv-managed CPython 3.12+ in `~/.agent/venv`, which `install.sh` builds from
`pyproject.toml` and `uv.lock` (`uv sync --frozen`); in the checkout, `uv run` uses `.venv`. A new
dependency is pinned in both files, gets one line in `docs/dependencies.md`, and is never imported on
a hook or hot command path (PyYAML loads inside the functions that read YAML).

## The catalog decides what exists

`src/tools.json` lists the commands, and only they are installed: `install.sh` links the catalog,
not directories, so a module cannot leak into the command surface. Modules and data files are found on
disk and carry no entry. Fields, naming and the steps to add a command: `TOOLS.md`.

## Features that live inside existing commands

A feature that fits an existing command is a subcommand or flag plus modules, never a new top-level
command (it costs always-on router budget). Added this way:

- `elcap doctor` (`doctor_checks.py`): install health; `--mcp` (owner only) writes the MCP role map.
- `elcap review-findings capture` and `elcap tool review-finish` (`review_render.py`,
  `review_consolidate.py`, `review_findings.py`); `elcap tool review-dispatch` records skips and
  optional slices (`assemble_inputs.py` decides, `assemble_build.py` writes).
- Prose for these stages lives in linked `references/` files (`stage-rules.md`, `worker-dispatch.md`).

## Settings a repository declares in its AGENTS.md

el-capitan is project-agnostic: nothing about a target repo is guessed from its job or branch names.
A repo opts in with a line in its root `AGENTS.md`, read by `lib.files.agents_setting` (a line in a
code fence is not a setting). Each setting is optional, with one default.

| Setting | Format | Default when absent |
|---|---|---|
| `landing_bases` | `landing_bases: ^\d+\.\d+$ ^\d+\.x$` (space separated), or a fenced block, one pattern per line | the default branch is the only normal base |
| `e2e` | `e2e: npm run e2e` (the script `e2e` runs) | no e2e run; job names are never guessed |
| `mcp` | `mcp: docs=a,b code_search=c`: every role's servers (`mcp_roles.py`); a role left out has none | the home role map |
| `architecture` | `architecture: <label>=<regex>; …` (`TOOLS.md` → Lens selection) | its key in `~/.agent/config.json` |
| `full_review` | `full_review: ^hooks/ \.sql$` (space-separated regular expressions searched in each changed path): a match rules out the light review | size and the lens rules decide |

- A `landing_bases` pattern must match the whole branch name (`^\d+\.x$` matches `9.x`, not
  `feat/9.x-fix`).

## Naming

`TOOLS.md` "Naming" covers commands, modules, audiences and renames. `hooks/`, `rules/`, `agents/` and
`skills/` are the caller surface: `rg -n "agent/bin/" hooks rules agents skills install.sh` lists it.

## Module layout

```
src/
  tools.json  TOOLS.md   the command catalog and its contracts
  tools/          the agent tools: `elcap tool` and the agent commands
  scripts/        the owner's commands (doctor, watch, lint, evals, nightshift e2e) and their modules:
                  maintenance/ (the lint_* families, the doctor checks), watch/, evals/, nightshift/
  lib/            shared helpers (each module's docstring says what it owns)
  core/           the domain logic, no entry points: repo/ review/ memory/
  harness/        targets/ (the per-harness adapters and manifests), install/ (what install.sh and
                  uninstall run), runtime/ (the hook entry point, config and the MCP role map),
                  sessions/ (one reader per harness's session logs, for `elcap watch`)
```

A new harness in `elcap watch` is one module in `harness/sessions/` with `NAME`, `logs`, `read` and `resume`, listed in
`READERS` of `scripts/watch/snapshot.py`. Its reader reports a state or a count only when the log holds it; what it cannot
see goes into `Watch.notes`, so the list never reads as empty when it is blind.

Rules that `elcap lint` enforces (its rule names in parentheses; the rest is Ruff):

- No module over 600 lines, entry points included, in every package under `src/` and in
  `evals/` (`module-size`). An entry point holds argument handling and exit codes; logic lives in modules.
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
- The engine (`src/` Python, `hooks/`) names no agent: `personas.json` does (`engine-names-no-persona`; an
  allowlist entry with its reason in `lint_declared.json` is the one escape, which also declares each agent
  class's required headings, `agent-headings`).
- `atomic_write`, `gh`, `read_json_object`, `slug_from_url` and the UTC stamp are each defined once
  (`single-owner`).
- **The `.agent` root lives in `lib/runtime.py`** (`agent-root-literal`). `RuntimePaths.default(home)` is
  `ELCAP_AGENT_HOME` when set, else `<home>/.agent`; a module takes `.state`, `.bin`, `.venv`,
  `.install_manifest` and the rest from it and never joins `".agent"` itself. A docstring or message that names
  `~/.agent` is text. `agents-refresh.sh` and the rendered hook commands still spell `$HOME/.agent`.
- **Git lives in `lib/git.py`, and `gh` in `lib/github.py`** (`direct-git`). No other Python module
  builds a `git` or `gh` argv, because a hand-rolled call reads empty output when git fails and then
  acts on it. Import the helper for the question (root, branch, remote, ancestry, blob, diff base) and
  let `GitError` reach the caller. A prompt asks a tool (`repo_facts`,
  `pr_read` for a PR, its diff, threads, checks, status, head files, a repository or an
  issue), never git; raw git stays only where the user approved a mutation, and raw `gh` only for a
  mutation or a search, because the hooks decide on the command text the caller wrote. Local reads use
  git alone; the network reads (`default_branch`, `fetch_remote`, `remote_tip`, `behind_count`) try
  `gh` first because it carries the authentication, fall back to git, and raise naming both.

## Imports

Every `elcap` import is `elcap.<package>.<module>`, in tools and tests alike. Nothing touches `sys.path`. A module never runs a sibling command as a
process to reach its logic (`no-sibling-subprocess`): it imports the module that holds it.

## Persistent memory

`elcap mem` keeps typed Markdown units in `~/.agent/memory` (SQLite FTS5 is a rebuildable index),
scoped by the upstream repository's bare name so forks and worktrees share it. Code, docs, and user
instructions win over it. Contract: `skills/repo-memory/references/contract.md`.

## Exit codes

Callers depend on this contract:

| Code | Meaning |
|---|---|
| `0` | Success, including "nothing to do" |
| `1` | The command ran and found a problem (lint finding, failed check) |
| `2` | Invalid invocation, or the infrastructure the command needs is unavailable |

Every other code is a named `EXIT_*` constant in its source module, never a bare `return 3`, and has
one row here:

| Command | Code | Meaning | Source |
|---|---|---|---|
| `elcap tool mem-write` | `3` | duplicate candidates; nothing written | `core/memory/memory_add.py` |
| `elcap mem import-inbox` | `3` | every draft was a duplicate; nothing imported | `core/memory/memory_inbox.py` |
| `elcap nightshift-e2e` | `3` | the server did not answer | `scripts/elcap_nightshift_e2e.py` |

A command that cannot proceed says why on stderr and exits `2`: `lib.cli.fail(message)`, never
`raise SystemExit("message")`, which exits `1` (`elcap lint` `no-systemexit-str`). Parsers are plain
`argparse.ArgumentParser(...)`, a required subcommand group `parser.add_subparsers(dest=...,
required=True)`. Silence with `0` is for a genuinely empty result: "nothing found" must be
distinguishable from a failure to look.

## Output

Human-facing commands print a table or prose to stdout. Anything an agent parses offers `--json`: valid
JSON on stdout, diagnostics on stderr, nothing interleaved. Output that can grow without bound accepts
`--max-chars` or `--limit`, and truncation prints a marker naming what was dropped and how to get the
rest, because a model that receives a cut list assumes it was complete.

## Glossary

One term per concept across every rule, agent, skill and reference (`elcap lint` `off-glossary` fails the
synonyms it knows; `glossary-terms` keeps this the one glossary). Load the `prompt-authoring` skill before writing or editing a prompt file.

| Term | Meaning |
| --- | --- |
| persona | A dispatched reviewer: one lens over one artifact, read-only (`reviewer-*`) |
| orchestrator | A skill that coordinates several independent personas or steps in the main session |
| worker | A dispatched agent that produces a bounded work product: `pr-resolver` (read-only) |
| gate | A user approval for an action that is hard to reverse or costly to get wrong |
| verification | The checks a stage runs (tests, lint, a criterion's `verify:` command); never called a gate |
| label | A finding's severity, from the one table in `agents/references/reviewer-contract.md` (code, spec and idea modes) |
| closing confirmation | An optional user decision recorded after a workflow completes |

## Authoring agent and skill files

- **Frontmatter keys are harness-specific.** Cursor reads `name`, `description`, `readonly` and
  `is_background`, ignores `tools` and `maxTurns`, and inherits every parent tool, MCP included, so
  `readonly: true` is its only tool restriction. That key is documented to stop file edits and
  state-changing shell commands; nothing recorded here shows it stopping an MCP call, so assume it does
  not. Claude Code reads `tools` and `maxTurns` and ignores
  `readonly`, so `maxTurns` binds there only, every turn budget is prose-enforced in Cursor, and `tools`
  speaks Claude Code ids. `tool_budget` is read by neither harness: it is the tool-call budget of a persona,
  the verifier or `pr-resolver`, stated once in its text and kept two turns under `maxTurns`
  (`persona-turn-budget`). Frontmatter
  carries no harness comments and no `model:` (`agent-model-key`).
- **An agent states its claim.** Each file under `agents/` opens with one `**Claim**:` line: what it does
  that the main agent or another lens does not, and how that is measured. An agent that has no measured
  claim after the next `review_outcomes` read is merged into a skill.
- **A dispatched agent has an allowlist; the docs and code-search servers come from the role map.** A
  deny list cannot keep out claude.ai connectors, plugin servers or tools the harness adds later, so
  each dispatched agent's `tools:` line names exactly its class's native tools and ends with the YAML
  comment `  # {{mcp_servers}}`. Install replaces the comment
  with `, mcp__elcap__*` and one `, mcp__<server>__*` per server the home role map (`mcp` of
  `~/.agent/config.json`, written by `elcap doctor --mcp`) gives a role, writing the agent into
  each harness's agents folder as a regular file, recorded in the install manifest (`rendered`)
  and removed by uninstall; the SessionStart hook `agents-refresh.sh` rewrites a copy gone stale, and
  `elcap doctor` fails one still stale. The classes are `AGENT_CLASSES` in `lint_prompts.py`, and
  `elcap lint`'s `agents-inherit-tools` fails any other line, a missing placeholder, or a `disallowedTools`:
  - **Read-only class** (`READONLY_AGENT_TOOLS`, every persona, verifier and resolver): `Read, Grep, Glob`.
  - **`reviewer-probe`** (`PROBE_AGENT_TOOLS`): plus `Write` and `Bash`, for its throwaway artifact.
  The one `elcap` MCP tool a read-only agent may call is `review_head_read`, which a persona or the
  verifier uses in a PR review (`lookups` skill). Every harness offers it the whole
  `elcap` server, so this is an instruction, not a deny; `readonly-agent-tool` holds the prompts to
  it. With Bash, "no edit outlives the run" (the probe) is an instruction, not a deny. Every
  `mcp__<server>__<tool>` id resolves against
  `mcp_servers` and every native id against `native_tools` in `tools.json` (`tool-id-unknown`), so a
  typo fails: register a new one there, never only in prose. The configured servers are assumed
  read-only (search, read and list tools); name only such servers in `mcp`.
- **`readonly: true` is enforced, not copied.** `elcap lint`'s `missing-readonly` rule fails any agent
  under `agents/` that omits it, except the classes `AGENT_CLASSES` in `lint_prompts.py` exempts.
  One agent writes: `reviewer-probe`, one
  throwaway artifact, run and deleted; the orchestrators are skills, where `readonly` never applies.
  `pr-resolver` is a read-only analysis subagent: the main session creates its worktree before
  dispatch and applies the plan it returns as its final message. Add a class there when an agent
  must write, so the reason is reviewable.
- **Backgrounding is a call-site field.** Set `run_in_background: true` on the dispatch that needs it;
  `is_background` in frontmatter would state the same fact twice with no check that the copies agree.
- **Skill files** follow the workflow header, execution model, numbered steps shape;
  `verification/SKILL.md` is the canonical standalone example. Material a step needs only sometimes goes in
  `references/` and is linked, not inlined. An agent or skill file stays under 11,500 bytes, and
  `elcap lint --budget` fails one above 90% of that and the always-on set above 95% of its token ceiling
  (`prompt-headroom`), so the next edit has room.
- **Next actions are plain output.** A skill or tool states the next action only when checked facts
  leave one, and names any dependency. There is no required handoff trailer or next-step table.

## Editing and tests

Text changes follow the root `AGENTS.md` "Editing" section. A test goes in the area's file in
`tests/` (reviewer tests in `tests/reviewer/`; one file per tool or family), hermetic (no network, no API key);
CI runs every `test_*.py` there. Run a command in process with `tests/cli_runner.py` unless the
test is about the process itself; the runner shares imported modules between calls, so a tool reads
HOME and the environment at call time, never at import. Otherwise follow the `testing` skill.
