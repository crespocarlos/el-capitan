# Command catalog

`tools.json` lists the commands, nothing else: `install.sh` links each into `~/.agent/bin/`, to its launcher in
`~/.agent/venv/bin` (`[project.scripts]` in `pyproject.toml`). Modules and data files are found on disk; each
module's docstring says what it owns. This page holds what the code cannot say: naming, the catalog fields, the
package edges, the agent envelope, the record formats, and the gates and cost. Exit codes: `src/crew/AGENTS.md`.

## Naming

- **A command is kebab-case with the `crew-` prefix**: `^crew-[a-z0-9-]+\.py$`, for example `crew-ls.py`.
  It is what `~/.agent/bin` links, whether or not a `crew` verb fronts it. Its module is `crew_<snake_case>.py`,
  the stem after `crew-` with `-` as `_` (`crew-ls.py` → `crew_ls.py`).
- **A module is snake_case**: `^[a-z0-9_]+\.py$`. Python cannot import a hyphenated name, so a module and a
  command never collide. A module the user never types is never installed (`task_status.py`).
- **A command's directory fixes its audience** (`lint_catalog.AUDIENCES`): `tools/` agent, `scripts/` owner,
  `harness/` hook. Install links every entry; dev tools stay uncataloged under the root `scripts/dev/`.
- **Basenames are public.** A rename is a breaking change applied in one change: the new basename, every caller,
  the catalog entry and the launcher, with no alias. `prune_retired_tool_links` in `install.sh` removes a
  `~/.agent/bin` link whose target is in this tree but whose basename is no longer cataloged.

`crew-lint` checks all of it: `command-name`, `tool-name` (every tree file is a module or a command),
`uncataloged-tool` (an entry point or `crew-` file missing from the catalog), `invalid-tool-catalog` and
`cataloged-tool-unavailable` (the module and its launcher exist).

## Catalog fields

| Field | Meaning | Read by |
|---|---|---|
| `name` | the basename `~/.agent/bin` links | install.sh, crew-lint, crew-doctor, the tests |
| `dir` | the directory under `src/crew/` holding `crew_<snake_case>.py`; its audience | install.sh, crew-lint |
| `agent_shell` | the owning skill of a command that skill's prompts may run in a shell (the guard's open launchers) | the hook adapter (`agent-shell.txt`), crew-lint `tools-not-scripts` |
| `json_smoke` | an invocation that must print valid JSON and nothing else (`@tmpdir` is a scratch directory) | `test_command_names.py` |
| `flag_help` | subcommand `--help` invocations whose text, not the command's own, must name the `help_flags` | `test_command_names.py` |
| `help_flags` | flags that text must name: the bounds (`--limit`, `--max-chars`), or `--json` | `test_command_names.py` |
| `routes` | each `crew` verb the command answers, with the one-line summary of `crew help` | `lint_capabilities.py` |

`mcp_servers` maps an MCP server to the tool names prompts use on it, and `native_tools` lists the harness tool ids
an agent's `tools:` line may name: crew-lint reports `mcp-tool-unknown` and `tool-id-unknown` against them, so a
new id is added here in the same change.

## Adding or retiring a command

1. Add or remove `src/crew/<dir>/crew_<snake_case>.py`, its `tools.json` entry and its `[project.scripts]` launcher
   in one change.
2. Keep `--help` within 40 lines: purpose, one line per flag, one example when the invocation is not obvious.
3. Add `json_smoke` when it prints JSON. `help_flags` names each bound (`--limit`, `--max-chars`) and `--json` when
   the command takes one; `agent_shell` names the owning skill when a skill's prompts run it in a shell.
4. For a command a `crew` verb fronts, add its `routes` entry and the verb's row in `skills/crew/SKILL.md`.
5. A feature that fits an existing command is a subcommand or a flag, never a new command (`src/crew/AGENTS.md`).
6. Run `uv run crew-lint.py` and `bash evals/test.sh evals/tools/test_command_names.py`.

## Package edges

A module's role is its top-level directory under `src/crew/`. An import crosses roles only along an edge this block
declares (crew-lint `package-direction`): the entry points and the TUI reach the domain through `core`, the
owner's scripts read the harness adapters (`core` only the names `lint_imports.CORE_HARNESS_NAMES` lists, the TUI
only the config dirs, `install_blocks.config_dirs`), and `lib` imports nothing from crew.

```package-edges
core -> harness lib
harness -> lib
tools -> core lib
scripts -> core harness lib
tui -> core harness lib
lib ->
```

## The envelope

`crew-tool.py` is the one agent surface. Each verb is a typed core function (`core/task/api.py`, `review_prepare`,
`review_flow`, `review_report`, `review_pr_reads`, `memory_search`, `memory_add`) that returns a dataclass or raises
`lib/cli.ToolError` with an enumerated `code`; the command line is built from its signature, and `crew-mcp.py`
registers the same functions on the MCP SDK: `crew` serves the reads, `crew-ops` the moves (each `VERBS` entry names
its class). Each server reports the revision install recorded and refuses a call once a later install recorded
another. A read-only agent is granted `crew` only.

- **Every answer** is `{v, ok, data | error:{code, step, message, hint}, warnings}` (`v` versions the records too):
  concise text by default, compact JSON with `--json`, one field bare with `--field`. An argparse error is one
  line, exit 2.
- **Reads:** `task-context`, `task-list`, `repo-facts`, `pr-read`, `mem-recall`, `guidance`, `next-step` (the
  step the stage tools' `next` names, for a stage that ends in no tool). **Moves:**
  `review-prepare`, `task-transition MOVE TASK_DIR` (approve, implement, done, block; no owner-only move:
  amending frozen `tests:` is the owner's terminal-only `crew-task.py amend-tests`; see the gates in `skills/crew/SKILL.md`),
  `task-log`, `task-prepare`, `task-lock`, `task-ship`, `review-dispatch`, `review-finish`,
  `review-record-outcome`, `mem-write`. Each verb's contract is its function's docstring.
- **No verb reads git from the process's cwd**, because an MCP server starts wherever the session did. Git and gh
  run in the call's `root`, else the task's recorded worktree, else the review directory's recorded checkout
  (`assemble.json` `repo`); a verb with none refuses, naming the argument to pass. Every `crew.lib.git` helper
  takes `root: Path`; `run_unrooted` alone runs outside a checkout. crew-lint `no-cwd-git` flags a cwd read under
  `core/` and `tools/` but an argparse option's `default=`.
- **GitHub mutations stay literal `gh`** in prompts (`gh pr create`, `gh pr comment`, `gh issue create`), because
  the deny rules and the shell guard decide on the command text. Two verbs mutate GitHub, both owner-only:
  `pr-thread`, only with `execute`, and `review-close`, which pushes the owner's PR fixes and answers the PR (the
  review loop's close and crew-resolve's Act step).

## The close

`review-close` (`core/review/review_close.py`) is the one contract the owner's PR loop and crew-resolve's Act step
point to.

- **Refusals post nothing.** It refuses (`usage`) unless `root` is on the PR's head branch, origin is the head
  repository and the `gh` user is the author (`review-rounds` returns this check as `owner`); refuses (`review`) a
  loop close with no PR review or an unreadable one; refuses (`refused`) staged files other than `paths`, and a
  reply or summary claiming a fix in `{commit}` when no commit may be named. A failed commit or push (`failed`)
  posts nothing either.
- **Order.** Commit after the credential scan, push (never forced); once the named commit is on origin, move the
  checkout's IMPLEMENTING task of the PR to DONE when `done_problems` finds nothing (else its problems join `open`),
  reply to and resolve each thread, post the summary, then list what stays open: findings with no fixed or rejected
  outcome, threads left open or unanswered, a `warning` when the last threads read failed or left pages unread.
- **Bodies.** `{commit}` becomes HEAD's short SHA when this close committed, HEAD is unpushed, or HEAD differs from
  the commit the last earlier close pushed. The summary reports the findings of the reviews `review-rounds` lists:
  each fixed or rejected decision no earlier close reported, and every open one.
- **Records.** The reviews are found by their `run.json` (`mode`, `target`). Each close appends lines to
  `closes.jsonl` beside the repository's PR reviews, which gc never prunes: `repo#pr`, its id and `mode` (`pr`, or
  `threads` for crew-resolve), `replies_hash`, the named commit and its push state, each thread replied to, and an
  end line with the fingerprints the summary reported. Every write before the posts refuses on failure; a failed end
  line is a `warning`. The runs ledger gets the same close as telemetry only.
- **Re-run.** After an error, run the same close again with the same replies: it resumes the last unfinished close
  when its `replies_hash` and mode match, skipping the threads already answered. Any other unfinished close is ended
  `abandoned`, and a new one starts. A `gh` error names what was done; a `warning` means every post is done.
- **Respond's review** (`core/review/review_plan.py`). With `threads_only`, given replies or paths are kept, with
  `run`, `no_review`, the worktree and its HEAD, as the resolve run's plan (`resolve-<pr>.json` beside `closes.jsonl`,
  versioned); a call with neither resumes it, its `no_review` winning over the kept one. A plan for another worktree,
  or kept at a HEAD that moved since, refuses; an unreadable one refuses naming the file. `review-rounds` returns
  only a current plan as `plan`; a finished close and `discard_plan` (the defer answer) remove it. With `paths` and
  no `no_review`, the close refuses (`refused`, step `review`) before the commit until the newest `changes` review
  of `root` whose manifest is the staged bytes of `paths` is PASS, or WARN or BLOCK with an outcome for every emitted
  finding; a fix changes the bytes, so it is reviewed again. The hint is the table's `respond.close.unreviewed` or
  `respond.close.findings` step, and the message names the resume and the way out.

## Record formats

### PROGRESS.md and METRIC lines

- **PROGRESS.md** is a task's append-only event log, owned by `core/task/task_progress.py`: every entry is
  `[YYYY-MM-DDTHH:MM:SSZ] KIND: body` (TRANSITION, METRIC, BLOCKED, WORKTREE, PR, SHIP, WARN, TESTS); legacy local
  `[YYYY-MM-DD HH:MM:SS]` and `[YYYY-MM-DD HH:MM]` stamps still parse. Its one gate input is the status integrity
  check: the newest `[gate]`-stamped transition, which only the gates write, must match SPEC.md's Status, else the
  task is TAMPERED. `task-log --step` writes a pipeline step only and refuses a status target or the stamp.
- **METRIC lines** are audit records, never parsed for gates. `task-log --metric <event> [key=value ...]` stores one
  JSON object (`schema_version`, `event`, the fields, counts as numbers); `stage_start stage=<implement|review>` and
  `stage_end stage=... tokens_reported=<n|unknown>` are validated. `task_progress.metric` also reads the older
  `event key=value` form.
- **`agent_end`** is written by the `capture-reply.sh` hook (`task_usage.py`), one per subagent whose prompt carries
  `crew-task: <TASK_DIR>`, with `agent_id` and `harness`. In Claude Code `tokens` is the last call's context and
  `input`, `output`, `cache_read`, `cache_write` are summed over the calls; a Cursor entry has `tokens=unknown` and
  counts toward no total. Only an agent's latest entry counts, so a resumed agent is not added twice; an entry
  belongs to the stage of the `stage_start` before it, else `other`.
- **`builder_report`** is written by the same hook after it saves a `crew-builder` report (`task_builder_report.py`),
  so it follows that run's `agent_end`: `agent_id` and `part` (the batch's task range, or `final`); `task-report save`
  with `agent_id` writes the same line. The
  `builder-resume` hook (`pre_agent_message`, fail-open) denies a `SendMessage` to an id that has one in any task.
  `crew report` prints `builder resumes after a report` (every `agent_end` of an id with an earlier `builder_report`)
  and `builder-resume guard denials`, counted from `~/.agent/state/guard.log` across repos.

### Builder evidence reconciliation

`crew-tool.py task-report --action reconcile --task-dir TASK_DIR --repo WORK_DIR` is the task-report action that
consumes a saved builder report after final verification. It returns `applied`, `recovered`, and one decision per
evidence claim (`identity`, `accepted`, `reason`, and `command`). `TASK_DIR` identifies the task record and
`WORK_DIR` is the implementation checkout whose HEAD and content tree the evidence binds.

Reconciliation reads the saved report and finalized `gates.json` verification results before it accepts any claim.
It refuses missing, stale, ambiguous, incomplete, or mismatched evidence; one rejected claim leaves every requested
task and criterion checkbox unchanged. It runs accepted declared `verify:` commands in an isolated checkout, then
rechecks the authoritative bindings while it owns the task-scoped reconciliation lock. A retry returns the durable
committed decision for the same report instead of running commands or updating checkboxes again.

Builders do not mutate task checkboxes. A dispatched builder's task-owned worker-session record lets the file hook
deny a direct SPEC.md write; after the worker releases its lock, the main session invokes reconciliation to apply only
validated decisions. These are verification results, not approval gates.

### One token measure

`task_progress.task_usage_totals` is what `crew ls --cost`, `crew ls --json`, `crew report` and the TUI show: **new**
tokens (`input + output + cache_write`) and **cache reads**, each summed over an agent's calls and over the task's
agents. A stage run with no `agent_end` adds its `stage_end`'s `tokens_reported` as new, marked `~` (a final context,
not a sum). `crew report` labels its line `tokens (last 30 days, all tasks)`: its window includes DONE tasks, and an
agent counts when its latest `agent_end` falls inside it. Cursor sessions (`cursor_stop`) and running agents
(`task_live.py`) are shown apart, labelled.

### Findings

`crew-review-findings.py` and `review-finish` hold every finding that reaches a gate to these fields:

- `kind`: what sort of defect, one of `KINDS` (`security`, `correctness`, `reliability`, `documentation`,
  `testing`, `other`); kept out of the fingerprint.
- `confidence`: the reviewer's belief it is real, 1-5 (`5 confirmed` … `1 suspicion`), never a severity and never
  summed. A `blocking` or `attention` finding below 3 is refused toward `needs more info`. A score rises only with
  `confidence_from` and a `validation` sentence naming the read that settled it, and falls only with
  `probe: refuted` (`PROBE_OUTCOMES`) and the same pair; `review-record-outcome` holds a decision's score to the
  same halves.
- `validation`: one sentence on what a `verified: true` check read and concluded.
- `excerpt`: the 2-3 lines read, on a `blocking` or `attention` finding whose evidence is `path:line@sha`, so the
  record can be re-read once network access is gone. When prepare fetched a PR head (`head/files`), `review-finish`
  and an anchor's remap take them from it, and a head lacking that file or line keeps none; with no head fetched, the
  `excerpt` the reply's finding carries is kept, in a self or changes review only when every non-blank line of it is
  a whole line of that file within 3 lines of the cited one at that sha (`git show <sha>:<path>`; kept unchecked when
  git cannot run).

A reply's `crew-reply` block is refused only for its own shape; a finding these rules refuse (an empty `evidence` or
`validation` included) stays in it. `review-finish` sets a finding `dropped` only on a probe's refutation (reason
`refuted by the probe`), past the caps (reason `past the review's cap`), or when these rules still refuse its record
after mending (reason `refused: …`, the refusal left after mending). The caps cut by label, then score: a lower label
before a higher one, never a record stamped `uncapped` (blocking, or adversarial `attention`, as raised: the stamp
is set when the reply is read, before the probe or any mend, and survives a later relabel), nits and severity findings
against separate budgets (`MAX_NITS`, `MAX_FINDINGS`). Mending clears what no label fixes (`verified` with no
validation, a refused score move), then relabels the record `needs more info` when only its label is refused (the
evidence or excerpt rule); with a `hunks.json`, it drops unknown hunk ids (a non-list `hunks` cites none), resolves an
emitted record left citing none from its file and line, and relabels a blocking or attention one still citing none
inside the diff `needs more info`. A mended record is kept, the refusal its reason, and no record refuses the whole
review. Per lens, `raised` = `emitted` + `cut` + `deferred` + `refuted` + `refused`; the report's `### Reviewers`
spells out each nonzero count of a lens in words, beside the lenses run, unanswered and skipped. The report
prints `Relabelled: <reason>` under each emitted finding whose reason starts with `refused:`, lists each cut finding
under `### Over the cap` (with `file:line` and `[fingerprint]`) and every other finding neither emitted nor merged
under `### Not emitted`.

`task-ship` fails closed, the backstop for a review written before adversarial findings were exempt from the caps: it
checks the task's newest finished code review (`self` or `changes`, with `consolidation.json`) whose manifest records the
shipped worktree, or, with no recorded root, whose `Reviewed at:` is an ancestor of its HEAD (`task_review.branch_review`,
which `mark-done` reads too), and names it as the first entry of `steps`. When reviews exist and none fits, it refuses
naming every candidate and why it was passed over; a newer unfinished review of the shipped worktree, or of none
recorded yet, holds it ("finish that review or run a new one"). A task with no review at all is unchanged.
With no task, it ships only what the newest `self` or `changes` review of the checkout (its `run.json` `target`)
saw: a finished `self` review of no task (a `changes` manifest records working-tree bytes, not the staged ones it
read), checked by content (`task_ship_checks.no_task_ship_review`). After fetching `<base_remote>/<base>`, every path
changed since the merge base, committed, staged, unstaged or untracked and not ignored, must be in the review's
`manifest.json` `files` (`{}` is valid) at its current blob id (a deleted path matches one the manifest does not
hold), so ship's own commit keeps a review valid and an edit after it does not. The check runs again after the merge
step, before push, so a base merge that changes a reviewed path refuses on the first run as on a rerun. Its first
step names the review. Otherwise it refuses offering `unreviewed=<reason>`, naming up to 10 paths "changed since
review <dir>", "the base merge changed", "not in review <dir>", or "review held back" (an untracked file over the
review's size limit: `git add -N` it). `unreviewed=<reason>` ships anyway; it is refused when blank or with
`task_dir`. The steps name it, and each body sent to `gh`, never `body_file`, carries one
`Shipped without a review: <reason>` line.
`review-close` runs in the PR's checkout, so with no review of it, it takes the newest finished code review whose
`Reviewed at:` is an ancestor of its HEAD (`close_review`). It refuses while an adversarial finding of that
review stamped `uncapped` (an unstamped `blocking` or `attention` one in a review written before the stamp) is neither emitted, deferred as pre-existing, nor given an outcome (`fixed`, `deferred` or `rejected`), naming
each as `title [fingerprint]` on its own line with the review directory.

### Review directory

- **`assemble.json`** (`schema_version` 1; a missing file is refused as missing; `mode` is required, any other missing key means no such
  section): `repo`, `mode`,
  `mode_kind` (`pr` refuses `consumers` and `prompt_files`, which read the local index), `size_gate`, `consumers`
  (`[path, start, end, label]`), `prompt_files`, `guidance_keep` (`{persona: [level-2 heading prefix]}`), `report`
  (its Unverified claims go to every persona), `slice` (needs `layers.json`), `skip_personas` (`{persona: why}`),
  `selected` and `questions` (`{lens: [question]}`, written by `review-dispatch`).
- **Provenance:** the capture hook stores each reply beside `<persona>.provenance.json` (`harness`, `agent_id|null`,
  `model|null`, `time`, `sha256`); `persist` verifies the hash, and a directory without one is
  `provenance: absent (legacy)`. Fewer agents than lenses is a `Degraded: 1 agent, N lenses` review capped at `WARN`.
- **`gates.json`** (`schema_version: 1`) is `crew-verify.py`'s result: one exit code per gate, which the
  `task-report` verb checks a builder report against.

### Lens selection

`review-prepare` recommends architecture for a code review from paths (`SELECT_RULES`), from a change spanning
packages or adding public types, and from the repository's own idioms: a changed line matching a pattern of the
`architecture:` line in the checkout's AGENTS.md (`<label>=<regex>`, entries separated by `; `), else of `architecture` in
`~/.agent/config.json` (`{"<label>": "<regex>"}`), the label its reason (`review_vocabulary.architecture_lines`). An
invalid setting falls back to the next, with a note in prepare's summary and a doctor WARN; no idiom is a code default.

The light tier (`review_vocabulary.LIGHT_FILES`, `LIGHT_LINES`) recommends `code-quality` alone for a `self` or `changes`
review where no task resolves (`task_context` answers `none`; a resolver error runs the full set) and the branch's
change, the fork point against the working tree even when `changes` reviews a staged slice, holds at most 5 files and
150 changed lines. It yields to `full=true` (`crew review --full`, `crew review changes --full`), to any other recommended lens, to a changed path
or rename's old path matching a `full_review:` pattern of the root AGENTS.md (space-separated regular expressions; one
that does not compile is noted and counts as a match), and to a change of that AGENTS.md. Prepare's `summary` names
the tier (`light: …` or `full: <reason>`), `assemble.json` records `light` and `required` for dispatch and the
report, and a change made with no task learns of the review from `crew_next_step(root, stage="change")`.

#### Kibana example (opt-in)

DI anchored on a container, so `fn.bind(this)` does not match:

`architecture: plugin setup=\b(?:setup|start)\s*\(\s*core\b|\bCore(?:Setup|Start)\b|\bPlugin(?:Initializer|Context)\b; dependency-injection wiring=\bcontainer\.(?:re)?bind\s*[<(]|\.toSelf\(\)|@injectable\b|\bContainerModule\b; a cross-service contract=\b(?:DataStream|IndexTemplate|ComponentTemplate)\w*|\brouter\.(?:get|post|put|patch|delete)\(|\bversioned\.\w+\(`

## Gates and cost

`crew-verify.py` runs the repository's CI as its CI runs it, read from the BASE branch, by mirroring its `run:`
steps (PyYAML, every scalar kept as written). The `AGENTS.md` `gates` block is the fallback for a repository with no
CI; the repository's optional `gates.json` (in its `.agent` directory) adds gates, never changes a CI one (a clash warns, naming both
commands), and stands alone only as the sole source. With none of the three, the task's SPEC.md `tests` commands are
the gates (`source: spec tests`). Node is pinned from the first of `.nvmrc`, `.node-version`,
`.tool-versions` (its `nodejs` line), `package.json` `engines.node` (none: "no Node pin found, using PATH", the PATH
left alone). CI it cannot read (`.buildkite/`, `.circleci/`, ...) is named ("CI not readable here (buildkite)") and
skipped; the nearest `AGENTS.md` of each touched path may describe checks in prose, which it prints as
"repo-declared check, run this: <line>" and never runs. With no runnable gate it says "NOT VERIFIED" (exit 3, or 2
with `--strict`).
Passes are cached by tree hash, expanded command, env and Node version (`--no-cache` re-runs); a failure is never replayed.

**Tiers.** The base `AGENTS.md` `gates` block may hold `tier fast: <name>, <name>`: those gates (from any source) are
`fast`, the rest `build`; an unknown name warns in `notes` and stays `build`. With no such line `tier` is ignored and
every gate runs. `--tier fast` (`tier="fast"` on `crew_task_verify`) runs only the fast gates, writes
`gates.fast.json` with `tier: "fast"`, `verified: false` and `not_run`, and exits 5 (verdict `fast_pass`). Without
`--tier fast` every gate runs and `gates.json` is written; only that build run is `pass`.
- The builder report check reads `gates.fast.json` when present, else `gates.json`, because a builder's report lists the fast gates.
- A build run keeps `gates.fast.json`; a repo with no `tier fast:` line has a stale one removed.
- The PR body says `tier: build` only when `gates.json` is a build pass; otherwise the PR is stated as not fully verified, with `not_run` read from `gates.fast.json`.

A gate named `projects`, or starting with `tier `, is read as a declaration and not run as a gate.

**Scoping.** A gate command may hold `{changed}` (paths changed against the base, deleted excluded, untracked
included) and `{projects}` (the lines the block's `projects: <command>` prints, given the changed paths on stdin);
values are shell-quoted and space-separated. Nothing changed or affected puts the gate under `scoped_out`, which does
not block a pass while another gate runs; when every gate is scoped out nothing ran, and the run is NOT VERIFIED (exit 3). A missing or failing `projects:` command, or an expansion over 64 KiB, skips the gate as
unresolvable: the run is partial and exits 3.

```
gates:
  lint: npx eslint {changed}
  test: npx jest --findRelatedTests {changed}
  e2e: npx nx run-many -t e2e -p {projects}
  tier fast: lint, test
  projects: node scripts/affected-projects.js
```

Cost is the METRIC lines above: `crew ls --cost` totals them per task, stage, agent kind and harness, and `crew
report` over a window. **Review yield** counts accepted `[blocking]` and `[attention]` findings only (disposition
`patch` or `decide`) per persona run, never `[nit]`, `[concern]`, `[needs more info]`, deferred or dropped ones.
