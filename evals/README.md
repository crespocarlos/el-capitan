# el-capitan evals

The reviewer eval (how often each review persona catches a seeded defect, and the owner's opt-in
live run) is documented in [reviewer/README.md](reviewer/README.md).

## The live matrix

`live_matrix.py` runs each installed harness CLI headless in a scratch repository, with two cases per harness: the
`source-edit` guard denying a shell overwrite of a tracked file, and the agent calling `repo_facts` then
`review_outcomes` and quoting what they return. Each ends `pass`, `fail` or `inconclusive`; `fail` exits 1.

It spends real model calls, one short turn per harness and case, so it is not in CI and nothing runs it for you. Run it
after a harness upgrade (when `elcap doctor` says the adapter is unverified on that version) and after a change to an
agent-facing tool or the MCP server:

```
uv run python evals/live_matrix.py --harness claude-code --case reads
uv run python evals/live_matrix.py --record   # every harness, both cases; --record stores the guard case's versions
```

Use `--harness codex` or `--harness cursor-cli` for the others. `inconclusive` on `reads` usually means the harness
asked for approval to use the MCP server or has not registered it, so check that before reading it as a bug.
