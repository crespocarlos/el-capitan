---
name: engineering
description: "Use when changing code or prompts: scoping a change, a bulk or scripted edit, touching persisted data or public APIs, or answering where something is stored. The owner's change-scoping, compatibility, backup and LLM-work practices."
---

# Engineering practices

The owner's defaults for code and prompt work; `personal.mdc` holds the hard constraints and working
style that apply on top.

## Research

- **Search the index first** — follow the `crew-lookups` skill.
- **Check what you write against the docs** — a query, API call or configuration you write or change
  is a product claim: check it in a docs server as `crew-lookups` says, before relying on it.

## Engineering

- **Shortest working path** outside `crew` workflows: prototype the smallest working version before
  designing abstractions; add one at the third concrete use case.
- **One concern per change** — keep diffs reviewable and revertable; unrelated refactors get their own
  commit.
- **Commits and PRs** — the `crew-commit` and `crew-open-pr` skills; the `commit-format`,
  `pr-draft` and `pr-repo` guards enforce the format, the draft state and the target.
- **Multi-item work uses the harness task list** — any run with several tasks, plan rows or findings
  keeps one list item each, ticked as it lands; a skill names only what its items are and when they
  are done. The list is session-only: the spec file is the record, and a reset needs `crew-handoff`.
- **Performance is a requirement** — consider latency and bundle size; prefer patterns that scale.
- **Explicit dependencies** — pass configuration and dependencies explicitly; no hidden module state.
- **Keep changes coherent** — update related code, docs, diagrams, and references in the same change;
  keep error handling in the layer that owns it.
- **Preserve compatibility** — changes to persisted data, APIs, routes, or configuration need a
  migration or versioning path.
- **The edit-tool rule** (`personal.mdc`) covers orchestrators and task files too.
- **Essential comments only** — comment why a non-obvious choice or invariant exists, in one line.
  Don't narrate code or leave commented-out code.
- **Bulk edits need a verified backup** — confirm each backup exists and is non-empty, stop on the
  first failure, and commit or stash pending edits first.
- **Storage questions enumerate every store** — list every hook registration and store directory
  first; state the scope searched.
- **GitHub access** — writes are `gh`. In Cursor's sandbox it needs network elevation from the
  start (never suggest `gh auth refresh` on its keyring message).

## Testing

Test what can regress — new behavior, a fixed bug, or a changed contract — with the lowest-layer test
that runs in normal CI, through public interfaces. Add a test only for behavior with no coverage that
would fail silently; a moved or refactored function keeps its existing tests. Say what each new test
would have caught. Never weaken a test to make it pass. Prompt
changes are checked with `crew-lint` and the prompts review. Full policy, before planning
tests: the `crew-testing` skill.

## Skills by file

Use the `typescript` skill for `.ts`/`.tsx` even when other files change too. Load the
`prompt-authoring` skill before writing or editing a prompt file.

## LLM / eval / agentic work

- **Prompts are code** — version and evaluate them; read the whole prompt system before editing and
  revise it as a whole rather than appending a patch.
- **Evals over vibes** — define the metric and baseline before claiming improvement.
- **One output per agent step** — separate deciding from acting unless combining them is intentional.
