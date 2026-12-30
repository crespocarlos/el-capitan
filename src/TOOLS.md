# Command catalog

`tools.json` lists the commands, nothing else: `install.sh` links the one `elcap` launcher into `~/.agent/bin/`, to
`~/.agent/venv/bin` (`[project.scripts]` in `pyproject.toml`), and `elcap <command>` runs each. Modules and data files are found on disk; each
module's docstring says what it owns. This page holds what the code cannot say: naming, the catalog fields, the
package edges, the agent envelope, the review close, the record formats and lens selection. Exit codes: `src/AGENTS.md`.

## Naming

- **A command is kebab-case**: `^[a-z0-9-]+$`, for example `mem`, run as `elcap mem`. It is a key of `COMMANDS` in
  `src/scripts/elcap.py`. Its module is `elcap_<snake_case>.py`, the name with `-` as `_` (`mem` → `elcap_mem.py`).
- **A module is snake_case**: `^[a-z0-9_]+\.py$`. Python cannot import a hyphenated name, so a module and a
  command never collide. A module the user never types is never installed (`review_flow.py`).
- **A command's directory fixes its audience** (`lint_catalog.AUDIENCES`): `tools/` agent, `scripts/` owner,
  `harness/` hook. Install links every entry; dev tools stay uncataloged under the root `scripts/dev/`.
- **Command names are public.** A rename is a breaking change applied in one change: the new name, every caller,
  the catalog entry and `COMMANDS`, with no alias. `prune_retired_tool_links` in `install.sh` removes a
  `~/.agent/bin` link whose target is in this tree but whose basename is not `elcap`.

`elcap lint` checks all of it: `command-name`, `tool-name` (every tree file is a module or a command),
`uncataloged-tool` (an entry point or `elcap_` file missing from the catalog), `invalid-tool-catalog` and
`cataloged-tool-unavailable` (the module exists).

## Catalog fields

| Field | Meaning | Read by |
|---|---|---|
| `name` | the command, run as `elcap <name>` | install.sh, `elcap lint`, `elcap doctor`, the tests |
| `dir` | the directory under `src/` holding `elcap_<snake_case>.py`; its audience | install.sh, `elcap lint` |
| `disposition` | why the command exists: one of `DISPOSITIONS` in `lint_catalog.py` (`enforce`, `package`, `specialized skill`, `retained agent`, `merged`, `deleted`) | `elcap lint` |
| `reason` | one sentence on that disposition | `elcap lint` |
| `agent_shell` | the owning skill of a command that skill's prompts may run in a shell (the commands the guard leaves open) | the hook adapter (`agent-shell.txt`), `elcap lint` `tools-not-scripts` |
| `json_smoke` | an invocation that must print valid JSON and nothing else (`@tmpdir` is a scratch directory) | `test_command_names.py` |

`mcp_servers` maps an MCP server to the tool names prompts use on it, and `native_tools` lists the harness tool ids
an agent's `tools:` line may name: `elcap lint` reports `mcp-tool-unknown` and `tool-id-unknown` against them, so a
new id is added here in the same change.

## Adding or retiring a command

1. Add or remove `src/<dir>/elcap_<snake_case>.py`, its `tools.json` entry and its `COMMANDS` key
   in one change.
2. Keep `--help` within 40 lines: purpose, one line per flag, one example when the invocation is not obvious.
3. Add `json_smoke` when it prints JSON; `agent_shell` names the owning skill when a skill's prompts run it in a
   shell.
4. Specialized skills are independently callable; do not add a stage-command route.
5. A feature that fits an existing command is a subcommand or a flag, never a new command (`src/AGENTS.md`).
6. Run `uv run elcap lint` and `bash tests/test.sh tests/test_command_names.py`.

## Package edges

A module's role is its top-level directory under `src/`. An import crosses roles only along an edge this block
declares (`elcap lint` `package-direction`): the entry points reach the domain through `core`, the
owner's scripts read the harness adapters (`core` only the names `lint_imports.CORE_HARNESS_NAMES` lists), and `lib`
imports nothing from elcap.

```package-edges
core -> harness lib
harness -> lib
tools -> core lib
scripts -> core harness lib
lib ->
```

## The envelope

`elcap tool` is the one agent surface. Each verb is a typed core function (`core/repo/api.py`'s `repo_facts` and `guidance`, `review_prepare`, `resolve_prepare`,
`review_flow`, `review_report`, `review_outcomes`, `review_pr_reads`, `memory_search`, `memory_add`) that returns a dataclass or raises
`lib/cli.ToolError` with an enumerated `code`; the command line is built from its signature, and `elcap mcp`
registers the same functions on the MCP SDK: `elcap` serves the reads, `elcap-ops` the routine and gated moves (each
`VERBS` entry names its `Access` class). Each server reports the revision install recorded and refuses a call once a later install recorded
another. A read-only agent reads an evidence package from `review-prepare` or `resolve-prepare` and calls no `elcap` MCP
tool but `review_head_read`, in a PR review; its prompt says so, since its harness offers it the whole `elcap` server.

- **Every answer** is `{v, ok, data | error:{code, step, message, hint}, warnings}` (`v` versions the records too):
  concise text by default, compact JSON with `--json`, one field bare with `--field`. An argparse error is one
  line, exit 2.
- **Reads:** `repo-facts`, `guidance`, `pr-read`, `review-head-read` (a PR review's unchanged files at its reviewed
  SHA only, for a lens or `reviewer-verifier`, recorded with their reason in `head/context.json`), `mem-recall`, `mem-read`, `review-outcomes`, `review-rounds`,
  `review-metrics` (each lens's and label's outcomes across every recorded review: the measurement a lens, prompt
  or model change is compared by, with a rate over fewer than 3 verdicts `not measurable`), `session-metrics`
  (per agent type, the share of Claude Code transcripts that called the code index, a docs server or a text search
  first, and the guard log's denies and skipped skills: the baseline a lookup or gate change is compared by). **Routine
  moves:** `review-prepare`, `resolve-prepare`, `review-dispatch`, `review-finish`, `review-record-outcome`,
  `review-comments`, `mem-write`, `mem-journal`, `mem-inbox`, `mem-cite`. **Gated moves** (the harness asks):
  `pr-thread`, `review-close`, `mem-consolidate`, `mem-rescope`, `mem-retire`. Each verb's contract is its function's docstring.
- **No verb reads git from the process's cwd**, because an MCP server starts wherever the session did. Git and gh
  run in the call's `root`, else the review directory's recorded checkout
  (`assemble.json` `repo`); a verb with none refuses, naming the argument to pass. Every `lib.git` helper
  takes `root: Path`; `run_unrooted` alone runs outside a checkout. `elcap lint` `no-cwd-git` flags a cwd read under
  `core/` and `tools/` but an argparse option's `default=`.
- **GitHub mutations stay literal `gh`** in prompts (`gh pr create`, `gh pr comment`, `gh issue create`), because
  the deny rules and the shell guard decide on the command text. Two verbs mutate GitHub, both gated:
  `pr-thread`, only with `execute`, and `review-close`, which pushes the owner's PR fixes and answers the PR (the
  review loop's close and resolve-pr's Act step).

## The close

`review-close` (`core/review/review_close.py`) is the one contract the owner's PR loop and resolve-pr's Act step
point to.

- **Refusals post nothing.** It refuses (`usage`) unless `root` is on the PR's head branch, origin is the head
  repository and the `gh` user is the author (`review-rounds` returns this check as `owner`); refuses (`review`) a
  loop close with no PR review or an unreadable one; refuses (`refused`) staged files other than `paths`, and a
  reply or summary claiming a fix in `{commit}` when no commit may be named. A failed commit or push (`failed`)
  posts nothing either.
- **Order.** Commit after the credential scan, push (never forced); once the named commit is on origin,
  reply to and resolve each thread, post the summary, then list what stays open: findings with no `fixed`, `unchanged` or
  `rejected` outcome, threads left open or unanswered, a `warning` when the last threads read failed or left pages unread.
- **Bodies.** `{commit}` becomes HEAD's short SHA when this close committed, HEAD is unpushed, or HEAD differs from
  the commit the last earlier close pushed. The summary reports the findings of the reviews `review-rounds` lists:
  each `fixed`, `unchanged` (it needed no edit) or `rejected` decision no earlier close reported, and every open one.
- **Records.** The reviews are found by their `run.json` (`mode`, `target`). Each close appends lines to
  `closes.jsonl` beside the repository's PR reviews: `repo#pr`, its id and `mode` (`pr`, or
  `threads` for resolve-pr), `replies_hash`, the named commit and its push state, each thread replied to, and an
  end line with the fingerprints the summary reported. Every write before the posts refuses on failure; a failed end
  line is a `warning`. The runs ledger gets the same close as telemetry only.
- **Re-run.** After an error, run the same close again with the same replies: it resumes the last unfinished close
  when its `replies_hash` and mode match, skipping the threads already answered. Any other unfinished close is ended
  `abandoned`, and a new one starts. A `gh` error names what was done; a `warning` means every post is done.
- **Respond's review** (`core/review/review_plan.py`). With `threads_only`, given replies or paths are kept with their snapshot,
  with `no_review`, the worktree and its HEAD, as the resolve plan (`resolve-<pr>.json` beside `closes.jsonl`,
  versioned); a call with neither resumes it, its `no_review` winning over the kept one. Immediately before action, the close
  validates the snapshot against the unresolved current threads and starts its resolve run. A plan for another worktree,
  or kept at a HEAD that moved since, refuses; an unreadable one refuses naming the file. `review-rounds` returns
  only a current plan as `plan`; a finished close and `discard_plan` (the defer answer) remove it. With `paths` and
  no `no_review`, when the staged edits of `paths` touch a `full_review` path or root AGENTS.md, or exceed the light
  tier's files or lines (`review_plan.review_needed`), the close refuses (`refused`, step `review`) before the commit
  until the newest `changes` review
  of `root` whose manifest is the staged bytes of `paths` is PASS, or WARN or BLOCK with an outcome for every emitted
  finding; a fix changes the bytes, so it is reviewed again. The hint is the table's `respond.close.unreviewed` or
  `respond.close.findings` step, and the message names the resume and the way out.

## Record formats

### Findings

`elcap review-findings` and `review-finish` hold every finding that reaches a gate to these fields:

- `file`/`line`: the actionable comment anchor, normally a changed line; `evidence` can cite a different `path:line`
  where the cause was verified. The diff gate checks the anchor, while evidence and its excerpt retain the verified source.
- `kind`: what sort of defect, one of `KINDS` (`security`, `correctness`, `reliability`, `documentation`,
  `testing`, `other`); kept out of the fingerprint.
- `confidence`: the reviewer's belief it is real, 1-5 (`5 confirmed` … `1 suspicion`), never a severity and never
  summed. A `blocking` or `attention` finding below 3 is refused toward `needs more info`. A score rises only with
  `confidence_from` and a `validation` sentence naming the read that settled it, and falls only with
  `probe: refuted` (`PROBE_OUTCOMES`) and the same pair; `review-record-outcome` holds a decision's score to the
  same halves.
- `validation`: one sentence on what a `verified: true` check read and concluded.
- `fix`: optional prose guidance for how to address the defect, distinct from `suggestion`.
- `suggestion`: optional exact replacement code for the anchored lines; `comments.md` renders it as a one-click
  GitHub suggestion. Keep prose guidance in `fix`.
- `excerpt`: the 2-3 lines read at `path:line@sha`, optional (a finding lacking only an excerpt keeps its label). When prepare fetched a PR head (`head/files`), `review-finish`
  takes them from the evidence path and line; an anchor remap refreshes them only when evidence is aligned with the
  anchor. A head lacking that evidence file or line keeps none; with no head fetched, the reply's excerpt is kept, in
  a self or changes review only when every non-blank line is a whole line of the cited evidence file within 3 lines
  of the cited line at that sha (`git show <sha>:<path>`; kept unchecked when git cannot run).

A reply's `elcap-reply` block is refused only for its own shape; a finding these rules refuse (an empty `evidence` or
`validation` included) stays in it. `review-finish` sets a finding `dropped` only on a probe's refutation (reason
`refuted by the probe`), on the verifier's (reason `verifier: …`; `review_verify` owns the result schema it
refuses a reply by, and a PR review persists only after its reply), past the caps (reason `past the review's cap`), or when these rules still refuse its record
after mending (reason `refused: …`, the refusal left after mending). The caps cut by label, then score: a lower label
before a higher one, never a record stamped `uncapped` (blocking, core or attack `attention`, or in a self review a conventions nit, as raised: the stamp
is set when the reply is read, before the probe or any mend, and survives a later relabel), nits and severity findings
against separate budgets (`MAX_NITS`, `MAX_FINDINGS`). Before the cut, `group_repeats` merges one lens's nits of one
title, a rule broken in several places, into the best scored of them; the others stay in the record as `merged`, and
once the verifier has decided each, `name_places` puts their places in its comment. Mending clears what no label fixes (`verified` with no
validation, a refused score move), then relabels the record `needs more info` when only its label is refused (the
evidence rule); with a `hunks.json`, it drops unknown hunk ids (a non-list `hunks` cites none), resolves an
emitted record left citing none from its file and line, and relabels a blocking or attention one still citing none
inside the diff `needs more info`. A mended record is kept, the refusal its reason, and no record refuses the whole
review. Per lens, `raised` = `emitted` + `cut` + `deferred` + `refuted` + `refused`; `## Run` in `details.md`
spells out each nonzero count of a lens in words, beside the lenses run and skipped and what each read. The report's
`### Reviewers` holds only what weakens the review (`reviewer_lines`), and is absent otherwise. The report
prints `Relabelled: <reason>` under each emitted finding whose reason starts with `refused:`, lists each cut finding
under `### Over the cap` (with `file:line` and `[fingerprint]`) and every other finding neither emitted nor merged
under `### Not emitted`.

`review-close` runs in the PR's checkout, so with no review of it, it takes the newest finished code review whose
`Reviewed at:` is an ancestor of its HEAD (`close_review`). It refuses while an attack finding of that
review stamped `uncapped` (an unstamped `blocking` or `attention` one in a review written before the stamp) is neither emitted, deferred as pre-existing, nor given an outcome (`fixed`, `deferred` or `rejected`), naming
each as `title [fingerprint]` on its own line with the review directory.

### Review directory

- **`assemble.json`** (`schema_version` 1; a missing file is refused as missing; `mode` is required, any other missing key means no such
  section): `repo`, `mode`,
  `mode_kind` (`pr` refuses `consumers` and `prompt_files`, which read the local index), `size_gate`, `consumers`
  (`[path, start, end, label]`), `prompt_files`, `guidance_keep` (`{persona: [level-2 heading prefix]}`), `slice` (needs `layers.json`), `skip_personas` (`{persona: why}`),
  `selected`, `questions` (`{lens: [question]}`) and `pieces` (the later reviewers of a split lens, such as
  `conventions-2`), the last three written by `review-dispatch`.
- **`manifest.json`** (self and changes): each changed file's blob id (in changes mode the index's), with the checkout's
  `root`, `head`, `branch` and, in self mode, the `base` it was asked with (`lasting_base`: one that moves with the branch
  is kept as its commit). `repo_facts` `unreviewed` and `elcap watch` compare each of a branch's files with the newest
  finished review that names it (`not_reviewed`); a manifest without `branch` counts as no review there.
- **Provenance:** the capture hook stores each reply beside `<persona>.provenance.json` (`harness`, `agent_id|null`,
  `model|null`, `time`, `sha256`); `persist` verifies the hash, and a directory without one is
  `provenance: absent (legacy)`. Codex encrypts the prompt an agent is sent, so there the hook tells the reviewers of a
  split lens apart by the package each opened first; the reply of one that opened none is not saved. Fewer agents than lenses is a `Degraded: 1 agent, N lenses` review capped at `WARN`.
### Lens selection

The lenses, and when each is selected, are data: `core/review/personas.json`, read through `review_personas.py`.
`review-prepare` recommends impact for a code review from paths (its `select.paths`), from a change spanning
packages or adding public types, and from the repository's own idioms: a changed line matching a pattern of the
`architecture:` line in the checkout's AGENTS.md (`<label>=<regex>`, entries separated by `; `), else of `architecture` in
`~/.agent/config.json` (`{"<label>": "<regex>"}`), the label its reason (`review_vocabulary.architecture_lines`). An
invalid setting falls back to the next, with a note in prepare's summary and a doctor WARN; no idiom is a code default.

The light tier (`review_vocabulary.LIGHT_FILES`, `LIGHT_LINES`) recommends `core` alone for a `self` or `changes`
review whose measured change holds at most 5 files and 150 changed lines. The measured change is the branch's (the fork
point against the working tree, even when `changes` reviews a staged slice); when that is over the limits and an
earlier review of the same checkout finished (its `REVIEW.md` and manifest exist), it is the files whose content
differs from what that review read, with their hunks (`review_prepare.round_delta`), and the summary says
`since review <run>`. A first review of a large branch is not light. A round is also not light when the change since the
newest finished review that did not run light (`assemble.json` has no `light`), or since the fork point when none did,
exceeds `DRIFT_FACTOR` (2) times the limits, so light rounds cannot add up unread; `review_metrics` reports
`light_reviews` of `finished_reviews`. The tier yields to a full review and to any other
recommended lens. Every code review runs `core`, and past the light tier `conventions`: a light run given a second lens
needs it too. A lens with `split` in `personas.json` (`conventions`) gets one reviewer per that many added lines, whole
files each and at most `review_pieces.MAX_PIECES`; each has its own package, marker and reply (`conventions-2`), its prompt
is keyed `reviewer-conventions#2`, and its findings carry the lens's name. `line_checks.py` lists likely breaches of the
rules a script can read (braces, chained ternaries, `describe` titles) on added lines, under `## Line checks` in the
conventions packages, or `core`'s when that lens is not in the run; a reviewer confirms each. A full review adds the lenses whose `select` has `full`
(`attack`), which dispatch then requires, at any size and in every code mode
(`review_vocabulary.full_reason`): `full=true`, a changed path of the branch, or a rename's old path, matching a
`full_review:` pattern of the root AGENTS.md (space-separated regular expressions; one that does not compile is noted
and makes every code review full), or a change of that AGENTS.md. Without a local checkout the setting cannot be read,
and the summary says so. Prepare's `summary` names the tier (`light: …`, `full: <reason>` or `not light: <reason>`),
and `assemble.json` records `light` and `required` for dispatch and the report.

#### Kibana example (opt-in)

DI anchored on a container, so `fn.bind(this)` does not match:

`architecture: plugin setup=\b(?:setup|start)\s*\(\s*core\b|\bCore(?:Setup|Start)\b|\bPlugin(?:Initializer|Context)\b; dependency-injection wiring=\bcontainer\.(?:re)?bind\s*[<(]|\.toSelf\(\)|@injectable\b|\bContainerModule\b; a cross-service contract=\b(?:DataStream|IndexTemplate|ComponentTemplate)\w*|\brouter\.(?:get|post|put|patch|delete)\(|\bversioned\.\w+\(`

## Review yield

**Review yield** counts accepted `[blocking]` and `[attention]` findings only (disposition `patch` or `decide`) per
persona run, never `[nit]`, `[concern]`, `[needs more info]`, deferred or dropped ones.
