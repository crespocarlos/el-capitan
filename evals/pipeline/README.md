# Pipeline eval (#138)

Whether el-capitan beats a plain agent, measured two ways. Both spend or need a human, so neither runs in CI;
`test_pipeline_eval.py` covers their offline parts.

| Path | Contents |
| --- | --- |
| `findings_sample.py` | Precision of recorded review findings: `draw` a seeded random sample into a labelling sheet that hides each recorded outcome, label it by hand, then `score` it beside the fixed rate |
| `arms.py` | The full pipeline against a plain agent on closed issues: `prepare`, `run`, `blind`, `report` |
| `kibana-cases.json` | 12 closed `elastic/kibana` issues, each fixed by a merged PR with jest unit tests; `prepare` filled the base commit, the hidden test files and the issue text |

## Findings precision

`crew_review_metrics` reports what the coordinator marked fixed, which is not whether a finding was right.

```bash
uv run python evals/pipeline/findings_sample.py draw --size 50 --seed 138
# label each `verdict:` in ~/.agent/evals/findings-sample-<date>-seed138.md: real, trivial or wrong
uv run python evals/pipeline/findings_sample.py score ~/.agent/evals/findings-sample-<date>-seed138.md
```

The sheet stays outside the checkout because it quotes the reviewed code's findings.

## Pipeline against a plain agent

Both arms start from the fix PR's parent commit in one dedicated worktree and get only the issue's title and body.
The `plain` arm is Claude Code with the target repository's own `AGENTS.md` and nothing of el-capitan (no user
settings, so no hooks; no skills; no MCP servers). The `crew` arm is the installed setup, asked to review its change
and address the review. Afterwards the fix PR's own unit test files are checked out over the change and run.

```bash
git -C <kibana> worktree add --detach <worktree> <any commit>
uv run python evals/pipeline/arms.py run evals/pipeline/kibana-cases.json --worktree <worktree> \
  --model sonnet --budget 3 --total-budget 30 [--case <id> ...]
uv run python evals/pipeline/arms.py blind ~/.agent/evals/arms/kibana-cases-sonnet
# count the defects in each case's A.diff and B.diff in blind.md, without opening blind.key.json
uv run python evals/pipeline/arms.py report ~/.agent/evals/arms/kibana-cases-sonnet --out artifacts/evals/pipeline-vs-plain.md
```

`--model` runs both arms on one model, and the results go to a folder named after it, so one report never mixes
models. `--total-budget` starts no session once the run's recorded cost reaches it.

A recorded case and arm is skipped on a rerun; delete its folder to run it again. Each arm bootstraps the base
commit first (`node scripts/kbn bootstrap`, or a case's `setup`). Interventions are zero in both arms by
construction (headless, no human); the crew arm's review lands under `~/.agent/reviews/<worktree name>/`, so pass
`repo` to `crew_review_metrics` to keep it apart.
