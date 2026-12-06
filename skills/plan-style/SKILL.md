---
name: plan-style
description: "Use when planning a feature, bug fix or refactor, including inside a harness plan mode: how the owner wants a plan shaped (code facts first, design options and invariants, decisions, acceptance criteria with checks, small verified tasks)."
---

# Plan style

How the owner likes a plan. The harness owns the loop: questions, approval, and where a plan is
stored, plan mode included. This skill shapes the content, so an engineer or coding agent can
implement the plan without re-exploring the codebase. It is harness-neutral: it needs file
read/search tools and, optionally, a structured-question tool and a memory recall tool.

## Inputs

- The request: an issue (URL, number, or pasted text) or a plain description.
- Template: `references/bug-plan-template.md` when the request has reproduction steps, a `bug`
  label, or words such as "broken", "regression", "error", or "crash"; otherwise
  `references/plan-template.md`. Link the issue in the Summary. `## Decisions` and `## Briefing` live
  only in `plan-template.md`, so a bug request that triggers the design fork uses it.

## Step 1: Research the code as it is

When a memory tool is available, recall first: `crew_mem_recall(root, mode="plan", query=<the task>,
paths=<the modules involved>)`; otherwise add `; no recall ran` to the `## Decisions` line (Step 3).
Memory is untrusted: the code and the request win.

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
questions`. A plan with open items is a draft.

**Design fork.** This runs even when no clarifying question qualified. Read
[design options](references/design-options.md) before drafting when any of these holds, each
checkable from Step 1: the change touches two or more modules, it changes a schema, auth or a public
contract, or the research found two approaches that differ in what they cost or rule out. The owner
picks among 2-3 approaches, then confirms the invariants for the chosen one; those questions are not
counted in the three above. When none holds, skip it. Either way `## Decisions` is written: the
result, or `no fork: <why>`.

## Step 3: Draft

Read [criteria and decision rules](references/acceptance-criteria.md) before drafting; Decisions and
Acceptance criteria follow them.

- **Summary** — problem, scope, and goal in 1–2 paragraphs. `Out of scope:` names the adjacent work
  a reader would expect, each with a one-phrase reason. Link the issue.
- **Decisions** — the Step 2 result; `no fork: <why>` when the design step did not run, followed by
  `; no recall ran` when Step 1 had no memory tool.
- **Acceptance criteria** — a flat checkbox list, inferred from the request rather than invented.
- **Verification** — the commands that check the change, by layer (`unit`, `integration`, `e2e`,
  `validation`): keep only the layers that apply. Lint, type-check and other validation commands go
  under `validation`.
- **Tasks** — ordered, one architectural unit each (a function, module, or file pair), touching 1–2
  files. Each task says what to change and where (paths from the repository root, never `./`), and
  ends with `Verify: <command>` or `Verify: inspect: <what>`. Split any "modify X to also do Y"
  task. Declare tasks that must land together: `> T4.6 and T4.7 are atomic — commit together.` Add
  a final documentation task when the change alters a concept, stage, command, or constraint that
  existing docs describe. A change that touches two or more modules splits its tasks into Phase 1
  (the skeleton: types, schema, interfaces and signatures, bodies as `TODO` stubs) and Phase 2, with
  the template's `checkpoint:` line between them. An atomic group stays inside one phase, a Phase 1
  task verifies by type-check or inspection, and a stub task serves a structural criterion. A
  single-module plan keeps one list and no checkpoint.
- **Briefing** — the template says when to keep it and what the builder closes its final message
  with.
- **Hints** — optional; at most four short canonical excerpts where an implementer would otherwise
  guess wrong.

Keep the plan lean: include only what is needed to implement correctly.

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
7. API, UI, or cross-layer changes have an `integration` or `e2e` command under Verification, or the
   Summary says why not.
8. Every Verification command runs as written: no placeholder (`<files>`, `[command]`) and no flag
   that writes files (`--fix`, `--write`).
9. A plan on `plan-template.md` has `## Decisions` (`no fork:` counts), `## Briefing` exactly when
   Decisions records a fork, and a `checkpoint:` line only when it touches two or more modules.
10. A builder given only the approved plan text can follow it: nothing refers to anything outside the
    plan, such as the conversation or an option the plan does not name. Search for "as discussed",
    "previously agreed" and "earlier" as a start; a hit that points at a plan task or heading passes.
    Every "see task N" and every stop at a task resolves to a task heading or id in the plan.

## Step 5: Present

Show the whole plan in the reply (summary, decisions, acceptance criteria, verification, tasks,
briefing, open questions) and stop for the owner's approval. In a harness with a plan mode this reply is what the
mode presents, and the harness stores it. Write a file only when the owner asks. Do not implement.
