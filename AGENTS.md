# el-capitan — Agent Guide

Spec-driven agentic engineering pipeline. Markdown, shell, and Python only — no build step, no
package manager.

## Bootstrap

None: skip the bootstrap step in any worktree.

## Tests

Hermetic suites, also run in CI (`.github/workflows/validate.yml`). Verification of a change means
those plus any acceptance criteria the change's spec or issue states. Suites and full-permission runs:
`src/AGENTS.md`. Paths never given a light review:

full_review: ^hooks/ ^src/harness/ review_vocabulary\.py review_prepare\.py review_flow\.py

## Layout

| Path | Contents |
|---|---|
| `rules/` | The always-loaded rule, `core.mdc`; one person's own go in `addon/rules/` |
| `agents/`, `skills/`, `hooks/` | Canonical agent, skill and hook rule sources — edit only here |
| `.claude/` | This repo's Claude Code settings, `CLAUDE.md` and `skills` link; no agents link (install renders them) |
| `src/` | Every command and module; catalog in `tools.json`, prose in `TOOLS.md` |
| `tests/` | Hermetic pytest suites, one file per tool or family |
| `evals/` | Evals: the memory eval, the reviewer eval cases and recorded runs, the live harness matrix |
| `install.sh` | Links skills and references into `~/.agent/`, and each harness from there |

Tool-tree layout, module naming, exit codes, output contracts, and the glossary:
`src/AGENTS.md`.

## Editing

Edit with the edit or write tool (`core.mdc`): a `python3 - <<'PY'`, `sed -i`, `tee` or redirect
rewrite bypasses the edit log and turns a wrong anchor into a silent no-op. Shell heredocs are for
scratch files (temp, `artifacts/`, `review/`) only.

- **Prompt files** — load the `prompt-authoring` skill before writing or editing a prompt file.
  Frontmatter, tool ids, the size ceiling and `references/`: `src/AGENTS.md` → Authoring agent
  and skill files, enforced by `elcap lint`.
- **Prompt growth** — a change that adds rule or prompt text names what it replaces, or justifies the
  net growth in its PR body; `elcap lint --budget` prints the byte delta since the merge base with
  `origin/main`, and fails a file above 90% of its ceiling.
- **Templates** — edit `skills/plan-style/references/`, the only copies; a change affects every
  future plan. Before review, give a subagent only a small plan built from the changed template and
  check that it follows each stop and reports as the template says; a gap found there costs less than
  a review round.
- **Implementation** — plain requests are edited and verified by the harness itself; an agent may
 use its own separate worker or worktree. El-capitan adds review, resolve, memory and the shell guard.
- **Guards are hooks, not prose** — a rule that must hold every time lives in `hooks/`,
  named in `hooks/contract.json` with an allow and a deny case in `tests/hook_cases.py`.
- **Reviewer personas** — the procedure is
  [persona authoring](skills/lens-review/references/persona-authoring.md).

The pipeline improves itself through its own `elcap` commands. Persistent memory (`elcap mem`):
`src/AGENTS.md`.
