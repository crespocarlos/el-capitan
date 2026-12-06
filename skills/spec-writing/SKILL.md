---
name: spec-writing
description: "Use when the user asks to write, draft or plan a spec or implementation plan for a feature, bug fix or refactor: an implementation-ready spec with summary, acceptance criteria, tests and tasks."
---

# Spec writing

Produce one spec that an engineer or coding agent can implement without re-exploring the codebase.
This skill is harness-neutral: it needs file read/search tools and, optionally, a
structured-question tool and a memory recall tool.

## Inputs

- The request: an issue (URL, number, or pasted text) or a plain description.
- Output path: the caller's path if given; otherwise `docs/specs/<slug>.md` in the repository, where
  `<slug>` is the lowercase, hyphenated title (≤50 characters). Confirm the path before writing when
  the directory does not exist.
- Template: `references/bug-spec-template.md` when the request has reproduction steps, a `bug`
  label, or words such as "broken", "regression", "error", or "crash"; otherwise
  `references/spec-template.md`. The metadata (`type`, `branch`, `base`, `issue`, `tests`) is the
  template's YAML frontmatter; omit the `branch` key when no branch is chosen.

## Step 1: Research the code as it is

Turn the request into 3–6 concrete research questions (where X lives, how Y is done today, which
tests cover Z, which validation commands run). Answer them from the code, not from the request: describe
what exists, with `path:line` pointers, and do not propose changes yet. Collect:

- files and modules involved;
- one or two canonical examples of the same kind of change, with 5–20 line excerpts;
- test files and the exact commands that run them;
- lint, type-check, and other quality-gate commands from the repository's agent or contributor
  guide.

Look up code whose file you do not know, and product or API facts, as the `crew-lookups` skill says.

## Step 2: Clarify before drafting

List the unknowns that would change acceptance criteria, scope, or a public contract. Rank them by
impact × uncertainty and ask at most three, in one batch. Each question is multiple choice, names
the recommended option first, and states what breaks if the guess is wrong. Use the harness's
structured-question tool when available. Do not ask what the code or request already answers. Skip
this step when nothing qualifies.

Record any unknown still unresolved after the answers as `[NEEDS CLARIFICATION: …]` under `## Open
questions`. A spec with open items is a draft, not a plan.

**Design fork.** This runs even when no clarifying question qualified. Read
[design options](references/design-options.md) before drafting when any of these holds, each
checkable from Step 1: the change touches two or more modules, it changes a schema, auth or a public
contract, or the research found two approaches that differ in what they cost or rule out. The owner
picks among 2-3 approaches and confirms the invariants; those questions are not counted in the three
above. When none holds, skip it. Either way `## Decisions` is written: the result, or `no fork:
<why>`.

## Step 3: Draft

- **Summary** — problem, scope, and goal in 1–2 paragraphs. `Out of scope:` names the adjacent work
  a reader would expect, each with a one-phrase reason. Link the issue.
- **Decisions** — the Step 2 result: the chosen and rejected options and each invariant, with a
  one-line reason; `no fork: <why>` when the design step did not run.
- **Acceptance criteria** — a flat checkbox list, inferred from the request rather than invented.
  Write behavior as `WHEN <trigger> THEN <observable outcome>`. Every criterion names its check: a
  command, or a file plus what to inspect. Structural constraints (boundaries, API surface, pattern
  reuse) and non-regression items are criteria too. A check that exists only after a PR opens belongs
  in `post_pr`, not this list: use non-empty, unique labels such as
  `post_pr: ["Scout suite passes on stateful classic"]`. These labels are informational only; they
  store no result or evidence and do not block `DONE`.
- **Tests** — the frontmatter's `tests` map: keep only the layers that apply (`unit`,
  `integration`, `e2e`, `validation`), each with a runnable command or a list of them. Lint,
  type-check and other validation commands go under `validation`.
- **Tasks** — ordered, one architectural unit each (a function, module, or file pair), touching 1–2
  files. Each task says what to change and where (paths from the repository root, never `./`), and
  ends with `Verify: <command>` or `Verify: inspect: <what>`. Split any "modify X to also do Y"
  task. Declare tasks that must land together: `> T4.6 and T4.7 are atomic — commit together.` Add
  a final documentation task when the change alters a concept, stage, command, or constraint that
  existing docs describe. A change that touches two or more modules splits its tasks into Phase 1
  (the skeleton: types, schema, interfaces and signatures, bodies as `TODO` stubs) and Phase 2, with
  the template's `checkpoint:` line between them. An atomic group stays inside one phase, a Phase 1
  task verifies by type-check or inspection, and a stub task serves a structural criterion. A
  single-module spec keeps one list and no checkpoint.
- **Hints** — optional; at most four short canonical excerpts where an implementer would otherwise
  guess wrong.

Keep the spec lean: include only what is needed to implement correctly.

## Step 4: Self-check

Fix every failure before presenting:

1. One PR: no group of tasks that could ship independently with no dependency on the rest.
2. Every criterion maps to at least one task, and every task serves a criterion.
3. Every criterion has a pass/fail check; no "appropriate", "properly", "fast", or "as needed"
   without a threshold.
4. Unhappy paths are covered for each behavior: empty input, missing resource, dependency failure,
   partial failure, concurrency where relevant.
5. Assumptions about services, environment, ordering, and permissions are stated.
6. Every verify command runs from the repository root without state from an earlier task, or the
   dependency is explicit.
7. API, UI, or cross-layer changes have an `integration` or `e2e` layer in `tests`, or the Summary
   says why not.
8. Every `tests` command runs as written: no placeholder (`<files>`, `[command]`) and no flag that
   writes files (`--fix`, `--write`). Gate 1 refuses either, and the block is frozen after it.
9. `## Decisions` is present (`no fork:` counts), and a `checkpoint:` line appears only in a
   spec that touches two or more modules.

## Step 5: Present

Write the file. Report the path, a plain-language summary of what will be built, the acceptance
criteria, and any open questions. Stop: do not implement.
