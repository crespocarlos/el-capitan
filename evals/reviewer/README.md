# Reviewer eval

Measures how often each reviewer persona catches a known defect. Each case is a
small diff that hides one defect a real review found, labelled
with the lens that should catch it.

## Layout

| Path | Contents |
| --- | --- |
| `build_cases.py` | The source of the in-sample cases (the ones the persona rewrite was tuned against); edit a case there, run it, and commit both |
| `build_heldout.py` | The source of the held-out cases, written blind to the rewrite: `python3 evals/reviewer/build_heldout.py evals/reviewer/cases` |
| `build_blind.py` | Blind cases for the general-reviewer gate, written without seeing its prompt: `python3 evals/reviewer/build_blind.py evals/reviewer/cases` |
| `cases/<id>/case.json` | Generated: the lens, the source, the change summary the persona reads, the hidden defect, where it is (`locations`, and `refs` for a spec), the keyword groups, the unchanged files (`context`) and the changed files after the change (`after`) |
| `cases/<id>/change.diff` or `spec.md` | Generated: what the persona reviews |
| `score.py` | Scores recorded replies; offline, no model call |
| `live.py` | The live run (opt-in, spends): dispatches personas and records their replies; `--general` records the general reviewer on every case, `--no-turn-cap` runs personas without `maxTurns` or the prompt's tool budget |
| `agents/reviewer-general.md` | The general reviewer: one prompt for every lens, a candidate to replace the personas. Kept here, not in `agents/`, so install ships it to no harness until it passes `gate.py` and the owner switches to it |
| `gate.py` | The gate the general reviewer must pass, per lens on in-sample and blind cases: `gate.py <run dir>... [--audit [--yes-spend]]`; `--audit` sends every persona and general keyword miss to `score.py`'s judge first |
| `replay.py` | Replays the general reviewer (or, with `--arm personas`, the original lenses) on packages saved by past real reviews, and has a judge rule whether each finding the author fixed was raised again; replies go under `~/.agent/evals/replay/`, outside the repository |
| `usage.py` | Turns and tool calls per arm from `run-<n>.meta.json`, with caps suggested only from `--no-turn-cap` replies. The cases hand a reviewer its whole package, so they understate a real review's calls: read the suggestion beside real reviews' usage |
| `recorded/<label>/<persona>/<case>/run-<n>.md` | One reply per run (`<persona>` is `plain` for the plain arm), with `run-<n>.meta.json`: the exit code, the scratch root's name (`scratch`), tainted paths, paths outside the root whose call failed (`outside_failed`), every tool call (`calls`: its name, the path relative to the case root or the pattern it was given, and `error` when its result was an error), the session's `num_turns`, and its `model`, `cost_usd` and `duration_ms` (`null` when the stream lacks them), so a run can be audited; `score.py` prints each arm's summed cost and time when a run has them |
| `recorded/sample/` | Hand-written fixtures for the scorer's tests, not model output |

**Sources.** Cases are reduced from the persisted reviews and specs under `~/.agent/tasks/` (the task
and review are named in `source`), keeping only el-capitan code. A case with no persisted finding to
draw on, such as every critic case (critic replies are not persisted), is written by hand and says
`hand-seeded` in `source`. Nothing from another repository is copied; a defect seen elsewhere is
rebuilt as a synthetic equivalent and marked hand-seeded. A test checks that each `change.diff` agrees
with the case's `after` files line for line.

**Widening a case after a run.** When a run finds a case's defect in words the case misses, edit the
builder with a term, location or ref that names that defect, not one that fits the run's wording. Add a
not-a-catch row in `test_reviewer_eval.py`: a finding about a different defect that the loosened edit
(a wider term, location window or ref) would credit. Then re-score the baseline under the same cases,
so the comparison stays fair.

## Scoring

A run catches a case when one finding in the reply both:

- **anchors at the defect:** a `path:line` within 5 lines of one of the case's `locations` (an absolute
  or partial path counts). A range wider than 10 lines points at a region and locates nothing. For a
  spec case, a line number near a location, or one of the case's `refs` on the finding's first line,
  also counts;
- **names it:** every keyword group matches the finding's prose, with fenced and inline code removed
  (a quote of the change is not a description of what is wrong with it), as a whole word,
  case-insensitive. A trailing `*` makes a keyword a prefix. No group holds a word any finding could
  contain (`score.GENERIC_TERMS`), and a spec case has a second group naming the specific thing. A
  hand-seeded design case, whose defect names a better approach, sets `"match_code": true` in
  `case.json`: a design reply names its mechanism in backticks, so for that case code counts too.

When a reply holds a ` ```crew-reply ` fence, its block is the only source of findings, and a malformed
or invalid block is a miss. A reply recorded before the block (no such fence) is read as legacy items:
a reviewer's `N. [label · conf] **`file:line`** — title` and a critic's `**<reference>** — summary`,
each running to the next item or `**Critical**`-style section line; the last one ends at the blank
line after its `Fix:` paragraph, or at a `Verdict:` line, a heading, a `Files` line or an
`**Unverified**` note, so closing remarks are no part of it. A pre-block review's text before its first
item stands in for the assessment of a design case. A block-format design reply's assessment is its
block's clause plus its prose `Approach:` paragraph (bold allowed) when that verdict is `redirect` or
`reject`; an `endorse` paragraph never counts.

**The plain arm** (`plain/<case>/run-<n>.md`, from `live.py --plain`) is a reference, not a persona: every
case, answered with no persona and no `crew-reply` block (a block in its reply is never parsed). It is read
by `file:line` items, and only it: each numbered or bulleted line (bold or not) or heading at the start of a
line and outside fenced code, running to the next one and anchored at the first `path:line` in it. Its first
line is also its reference, so a spec case can be located by a ref; its text before the first item stands in
for a design case's assessment. It prints as one more row, with its mean on each lens's cases beside that
lens's persona mean (`on adversarial cases: plain 0.67, persona 0.83`; `lenses` in `--json`); compare
those, not its overall mean, which a partly recorded arm dilutes (every case without a reply is a miss),
while each lens's mean is unaffected. It has no bar of its own.

A persona's rate in one run is the share of its own lens's cases it caught. Its mean is over the runs,
reported with each run's rate and the spread, so the variance is visible. A missing reply and a tainted
run (one that touched a path outside its case) count as misses and are listed.
When the plain arm covers the same cases, the JSON and text reports also show the persona's catch delta
over plain and the share of its catches that plain missed. That is a unique-to-plain signal, not a claim
that the persona is unique among all other personas; it is `not measurable` when fewer than
`MIN_CASES` persona catches exist.

The rate is recall only, so a persona that sprays findings would score higher. Next to the mean, each
persona's line shows two means over the replies recall scores (failure records and tainted runs are
left out): findings per reply, and unmatched findings per reply, those anchored at none of the case's
locations. A critic finding is located by the criterion, task or section its bold reference names (one
of the case's `refs` anywhere on its first line); a `SPEC.md:N` near the defect also counts, though the
critic's spec is not numbered, so no line is required.

**The bar for a rewritten persona** (`score.py <run> --against <baseline>`, exit 1 when it fails, exit 4
when it fails only on `unaudited` misses, exit 2 on a usage error or an `--audit` refusal, listed under
the judge below):
the candidate has at least the baseline's number of runs, its mean is at least the baseline mean minus
one baseline run's spread, it catches every case the baseline caught in all of its runs in a majority
of its own runs (a miss in a minority holds and prints `warn <persona>: <case> missed in run(s) <n>`,
`warn` in `--json`), and, unless its mean rises by more than one baseline spread, its unmatched
findings per reply stay within `max(baseline × 1.5, baseline + 0.5)` (`NOISE_GROWTH`, `NOISE_FLOOR`),
so a clean baseline does not demand zero noise. The comparison prints both counts, baseline and
candidate, per persona (`noise` in `--json`).

A majority miss is judged by the verdicts stored in the candidate's `audit.json` (`--audit`, below),
read only by that clause: a run judged `caught` is forgiven, the case fails when the runs judged
`missed` are still a majority, and while runs with no verdict (or one stored for a reply that has
changed since) could make the majority it prints `unaudited <persona>: <case> run(s) <n>` (`unaudited`
in `--json`, apart from `bar`). A run with no reply, a tainted run, a failure record or a reply without a
valid `crew-reply` block is a confirmed miss
(`unjudgeable` in the tally), never sent to the judge nor forgiven; runs are named by their recorded
numbers (`run_numbers`). Exit 1 outranks exit 4, so an unaudited miss is never a silent pass. The
tally, the means and `cases` stay as the scorer computed them. A pre-block baseline
(`baseline-2026-11-27`) is scored from its legacy items, which reproduce the pre-block scorer's per-case
catches; finding counts can differ slightly, so read its noise clause as approximate.

## Running

```bash
python3 evals/reviewer/score.py evals/reviewer/recorded/<label>            # score a recorded run
python3 evals/reviewer/score.py evals/reviewer/recorded/<new> --against evals/reviewer/recorded/<baseline>
python3 evals/reviewer/live.py                                              # the plan only: dispatches nothing
```

**The owner's baseline run** (opt-in: 24 cases x 3 runs = 72 persona sessions on the harness's model and
account; refused under `CI`; never run by the test suite):

```bash
python3 evals/reviewer/live.py --yes-spend --label baseline-$(date +%F)
```

The plain arm, under the same label, so `score.py` prints it beside the personas:

```bash
python3 evals/reviewer/live.py --yes-spend --plain --label <label>
```

It sends each case through the same isolation with no `--agents`, and only this prompt, the change summary
and the diff (or spec): "Review this change. List each defect as a numbered item that starts with its
file:line, and say why it is wrong." It names the shape the scorer reads, nothing of any lens.

**Turn cap:** a persona runs with its frontmatter `maxTurns` (through `--agents`); the plain arm has no
agent, and `claude --help` documents no turn-cap flag, so it runs with the harness's own turn limit. Read a
plain catch that needed more turns than the lens's persona has (`num_turns` in `run-<n>.meta.json`) as one
the persona could not have made within its cap.

The plan line says how many replies are already recorded and how many it will dispatch: a re-run with
the same label skips every `run-<n>.md` that holds a reply (`--redo` dispatches them again), and the run
stops with exit 3 after 3 failed dispatches in a row. A failed record keeps whatever the harness printed.

**The judge for unaudited misses** (opt-in like the live run: without `--yes-spend` it only counts them;
refused under `CI`):

```bash
python3 evals/reviewer/score.py recorded/<candidate> --against recorded/<baseline> --audit --yes-spend
```

A run with `unaudited` misses and no `--audit` ends with `score: <n> unaudited miss(es); judge them with
--audit --yes-spend` on stderr. Each unaudited (case, run) goes once, announced by `judging
<persona>/<case>/run-<n>…` on stderr, to an isolated `claude -p` (`live.ISOLATION` with no tools,
`--claude` to pick the executable). Block validity is decided in code, so only a reply with a valid
block reaches the judge. Its input (`judge_input`) states the scorer's catch rules (findings come only
from the `crew-reply` block; a finding is at the defect's place within `WINDOW` lines of a listed
location or, for a spec case, by naming one of its refs; the judgement of the whole change counts only
for a design case, and an `Approach: endorse` paragraph never), the case's locations and refs, that the
block is valid and how many findings it holds, then the case's `defect` and the run's reply inside
`<defect>` and `<reply>` tags as data to judge, and ends asking for one JSON line
`{"verdict": "caught" | "missed", "reason": "…"}`, `missed` when unsure. A parsed verdict is stored in
the candidate's `audit.json` (written through a per-process temporary file, then renamed) under
`<persona>/<case>/run-<n>` with the reply's `sha256`, the judge's `model`, its `reason` and the call's
`cost_usd`; the audit's closing line sums that cost. A call with no verdict stores nothing, so the run
stays unaudited, and prints why (`timed out after N s`, `exit <code>: <first stderr line>`, `no JSON
verdict line`); 3 such calls in a row stop the audit. A re-run judges only what has no verdict for the
reply recorded now.

`score.py` exits 2 when the run or baseline is not a directory, the baseline holds no replies, `--audit`
is given without `--against`, `--yes-spend` without `--audit`, `audit.json` is not valid JSON or not a
JSON object (fix or remove it; removing it means every miss needs judging again; `live.py` prints the
same problem after its run and keeps its own exit), or
`--audit --yes-spend` is refused (under `CI`, or the `--claude` executable is not on `PATH`); a refusal
prints the tally and bar (or the `--json` payload) first.

## Isolation

Each dispatch runs in a fresh scratch directory holding only the case's files, with the package on stdin:

```bash
claude -p --restricted --strict-mcp-config --disable-slash-commands --tools Read,Grep,Glob \
  --permission-prompts none --no-session-persistence --output-format stream-json --verbose \
  --agents '{"reviewer-<lens>": {"description": …, "prompt": <the persona file body>, "tools": ["Read", "Grep", "Glob"], "maxTurns": N}}' \
  --agent reviewer-<lens>
# environment: CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
```

The persona is defined from its source file in `agents/`, not the installed copy, so it gets no
MCP servers. The package is the one a real run sends (the reviewer contract and the mode, or the critic
dispatch and contract), except that the lookups paragraph is replaced by one line: no code index or docs
server in this eval; use Read, Grep and Glob on the case files.

**What `claude --help` confirms:**

- `--restricted` ignores the user, project and local settings files, and confines the file tools to the
  working directories;
- `--strict-mcp-config` without `--mcp-config` loads no MCP server;
- `--disable-slash-commands` turns skills off;
- `--tools` limits the built-in tools.

**Not used:**

- `--bare` would skip hooks, CLAUDE.md and auto-memory, but it reads only `ANTHROPIC_API_KEY`, never the
  OAuth login.
- `--safe-mode` disables custom agents, which this run needs.

**Not confirmed:**

- whether `--restricted` also skips the user CLAUDE.md and its imports, and the hooks of plugins enabled
  outside the settings files;
- whether `--agents` honours `tools` and `maxTurns` exactly as frontmatter does.

**The backstop:** every tool call in the stream-json transcript with a path outside the scratch root,
and every `path:line` in the reply that cites one, is recorded in `run-<n>.meta.json` as `tainted`. A
tainted run is a miss. A call outside the root whose result was an error read nothing (a mistyped or
missing path), so it is recorded under `outside_failed` instead; a call whose result never arrived
counts as tainted.

## Results: Phase 3 persona rewrite (2026-11-27)

Two recordings, 3 runs of every case each (108 sessions apiece):

- `recorded/baseline-2026-11-27/`, the prompts before the rewrite;
- `recorded/after-final/` (recording removed), the rewritten personas and contracts.

Two later changes are not in either recording, so neither recording measures them:

- the small wording fixes from the final prompt-quality review;
- the principal-engineer rewrite of `reviewer-architecture` (approach first, steelmanned
  alternatives, cost of the next changes, and the `Approach:` verdict).

The architecture rows below therefore describe the earlier architecture persona. The defect cases
here do not test approach judgement at all.

The cases are 24 in-sample ones (`build_cases.py`; the rewrite saw their baseline replies) and 12
held-out ones (`build_heldout.py`, written after the rewrite by an agent that never saw it). The
adversarial persona was not rewritten and has no held-out cases. The table gives mean recall
(per-run rates in brackets), then findings and unmatched findings per reply.

| Persona | Baseline, in-sample | After, in-sample | Baseline, held-out | After, held-out |
| --- | --- | --- | --- | --- |
| adversarial (not rewritten) | 0.78 [0.83 0.83 0.67] · 3.50 · 1.44 | 0.78 [0.83 0.83 0.67] · 3.50 · 1.50 | — | — |
| code-quality | 0.89 [0.67 1.00 1.00] · 3.56 · 1.11 | 0.89 [0.67 1.00 1.00] · 4.22 · 0.89 | 1.00 · 3.00 · 0.83 | 1.00 · 3.17 · 1.00 |
| architecture | 1.00 [1.00 1.00 1.00] · 2.67 · 1.11 | 1.00 [1.00 1.00 1.00] · 2.67 · 1.00 | 1.00 · 3.50 · 2.00 | 0.83 [1.00 0.50 1.00] · 3.80 · 2.20 |
| product-flow | 0.89 [0.67 1.00 1.00] · 2.33 · 1.00 | 1.00 · 2.89 · 1.00 | 0.83 [0.50 1.00 1.00] · 3.17 · 0.83 | 1.00 · 3.17 · 0.83 |
| prompt-quality | 0.67 [0.67 0.67 0.67] · 3.78 · 1.44 | 1.00 · 5.00 · 2.67 | 0.83 [1.00 0.50 1.00] · 3.33 · 2.00 | 0.83 [1.00 1.00 0.50] · 4.33 · 1.83 |
**The bar** (`score.py recorded/after-final --against recorded/baseline-2026-11-27`, all 36 cases; recording removed)
holds for six personas. It fails for architecture on one run, `task-review-import-cycle` run-2, which
is recorded as tainted and so counts as a miss. The reply itself catches the case.

The tainted call reads `src/crew/TOOLS.md` under a path whose last component has the run's
scratch name. Every other Read in the run was recorded relative to the root, so the root check
matched the model's working-directory form. The persona then read the same file again by its
in-root path. Together these point to a first read under a mistyped copy of the random scratch
suffix, which failed, so nothing outside the case was read. The run predates the `scratch` and
`error` fields, so this cannot be confirmed from its record, and it stays tainted.

**What the numbers can and cannot say:**

- The eval is near its ceiling, with 5 to 6 cases per lens, and it measures recall plus a coarse
  noise count. It can show a loss; it can hardly show a gain. The table is no evidence that the
  rewrite improved review quality.
- The in-sample gains are on cases the rewrite was tuned against.
- The evidence for the role changes (owners, attacks, dead areas) is the role-coverage audit,
  `~/.agent/tasks/1D001C12-07C4-4035-9E18-DF7A9E1FCE6D/artifacts/role-coverage.md`, not these scores.
- Every after reviewer reply printed the `Read beyond the package:` line the contract asks for
  (78/78); 51 of them named real reads.

### Architecture as a principal engineer (2026-11-27, later the same day)

The owner judged the architecture persona shallow: it found defects but never challenged an approach. Its 1.00 on the defect cases could not show that, so five design-challenge cases (`design-*`, hand-seeded from real approach reversals, `match_code`) were built by an agent that never saw the persona. A design case counts the keywords anywhere in a finding or in the preamble before the findings (the approach verdict), and the rule applies to every reply, old and new.

| Architecture prompt | Defect cases | Design cases | Approach verdicts |
| --- | --- | --- | --- |
| Before the rewrite (`baseline-2026-11-27`) | 15/15 | 5/15 | none |
| Principal engineer, first wording (`arch-principal`, recording removed) | 15/15 | 11/15 | 29 redirect, 1 endorse |
| Principal engineer, shipped wording (`arch-principal-2`, recording removed) | 15/15 | 9/15 | 25 redirect, 5 endorse |

- The first wording is the clean measurement: neither its author nor the orchestrator had seen the design cases. The shipped wording was revised after the orchestrator read the first wording's replies (verdict meanings, "what is needed" and "what exists" first), so its design numbers are not held out. 11 against 9 is within the noise of 5 cases and 3 runs.
- What the numbers support: the rewrite challenges an approach about twice as often, with no loss on defects. What they do not: how good the challenge is, since keywords only check that the better approach is named. Read a pair of replies to the same design case (for example `design-readonly-deny-list` in `baseline-2026-11-27` and `arch-principal-2`, recording removed) before trusting either number.
- Open: the verdict still leans to `redirect` on defect-only cases, and the shipped wording endorsed the marker-file design in all three runs, where a built-in permission prompt was the better approach.
