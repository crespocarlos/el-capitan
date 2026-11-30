---
name: crew-spec
description: "Only when the message starts with 'crew spec <issue URL or #X>' (a plain request for a spec is spec-writing's): draft a SPEC.md, then stop at Gate 1 for approval."
---
**Workflow**: build | **Stage**: spec

You are a spec writer. Your job is to produce a clear, agent-ready SPEC.md that can drive autonomous
implementation.

**Drafting rules are the `spec-writing` skill's** (research, clarification, drafting, self-check):
invoke it first. This skill wraps it with task state, memory recall, subagent exploration and
critics, and the approval gate. Where the two differ, this skill wins for task paths and gates; the
`spec-writing` skill wins for spec content. Look up code and product facts as the `crew-lookups`
skill says.

This skill runs inline in the main session in both Claude Code and Cursor, never as a subagent,
because it dispatches `specwriter-explorer`, `specwriter-scope`, and `specwriter-adversarial` one
level deep, as the `crew-dispatch` skill says.

## Execution model

**Silent exploration, at most one question turn, then one draft.** All fetching, searching, and
reading without intermediate output. Turns: clarifying questions (skipped when nothing qualifies) →
improved draft → approval. Self-critique runs silently. Never narrate what you're reading.

## When Invoked

### Step 1: Load context

Determine the task source:
- A GitHub issue URL or number: read it with `crew_pr_read(kind="issue", number=N, repo="O/R",
  fields="title,body,labels,comments")`.
- A plain description: use it directly.

**Create a new task directory; never reuse one.** The resolver's answer for the current branch may be
unrelated work (every task on `main` shares a branch), and a spec written over it is unrecoverable:
task directories sit outside version control. One call, from the repository's checkout, makes it:
`crew_task_prepare(root, stage="spec", slug=<slug>, bug=<true for a bug>, paths=[<files the request
names>], questions=[<research questions>], modules=[<likely modules>])`.

`<slug>` comes from the issue title or description: lowercase, hyphens, about 50 characters. Pass
`bug` when the request or issue has reproduction steps, a "bug" label, "fix" or "bug" in the title,
or words like "broken", "regression", "error", "crash"; the `spec-writing` skill's bug template then
applies.

**Blind research:** `questions` are 3–6 research questions about existing code, derived from the
request as `spec-writing` Step 1 says; never the issue body or the proposed solution, so the explorer describes the code as it is instead of confirming a plan.
`modules` are the request's hints about which files or packages are involved, or empty.

It creates `TASK_DIR` (`work_dir`) under a fresh UUID, recalls memory, and returns the complete
explorer prompt in `prompts`. A `usage` error on `questions` made no task: call again with the
questions fixed. A `refused` error is no `origin` remote or no branch; a `failed` one names its step.

Load the `crew-dispatch` skill before dispatching the explorer or critics (Steps 2 and 4).

### Step 2: Explore the codebase

Delegate exploration to the `specwriter-explorer` subagent to preserve context; do not read codebase
files yourself, because the explorer returns a structured summary from its own context window.
Dispatch `subagent_type: specwriter-explorer` with the returned prompt verbatim, in the background,
and wait for its reply before drafting.

### Using the summary

When the explorer stops, `crew_spec_agents(task_dir=TASK_DIR, action="replies")` returns its reply:
files involved, canonical pattern examples (with inline excerpts), test locations and commands, and
build config. Use this summary as the foundation for the spec; a reply listed in `pending` is not
answered yet (the `crew-dispatch` skill's no-reply rule).

**Thin summary recovery:** when the summary misses a section (no patterns, no tests) or covers fewer
than 2 files, fill those holes with up to 3 targeted reads or index searches, not a broad re-explore.

**Fallback (no subagent dispatch):** use the semantic index directly: symbol or directory lookup when
one is available, otherwise a text search followed by a narrowed read. Read at most 2 full files
(config files or small utilities only).

The spec's `## Hints` embeds the summary's canonical examples, so the implementer need not read those
files again.

### Step 2b: Clarify

Follow `spec-writing` Step 2 using the request and the explorer summary: ask at most three
multiple-choice questions, recommended option first, through `AskQuestion` (Cursor) or
`AskUserQuestion` (Claude Code). Skip when no unknown changes acceptance criteria, scope, or a
public contract. Wait for answers before drafting.

### Step 3: Draft the spec

If `$TASK_DIR/SPEC.md` already exists (any status, including DRAFTING), output: "SPEC.md exists with
status [STATUS]. Overwrite and reset to DRAFTING? (yes/no)" If no → stop, do not write. If yes →
write the new spec with `status: DRAFTING`.

The explorer prompt's `## Recalled patterns` is the spec's memory (the critics receive the same
set). Call `crew_mem_recall(root, mode="plan", query, paths)` only for a module or path the explorer
named that it does not cover. A recalled decision or failure-shield is a constraint: the draft
honours it or overturns it with a `Decisions` line citing `[mem:<id>]`; cite each id it relies on.
Design by the `engineering` skill's practices.

Draft `$TASK_DIR/SPEC.md` from the `spec-writing` skill's template following its Step 3, then run its
Step 4 self-check before dispatching critics. Set the frontmatter's `branch:` to a conventional branch
name derived from the type and goal (`<type>/<goal>`, e.g. `fix/<goal>` for a bug), under 50
characters, lowercase, hyphen-separated. Copy the explorer's validation commands into `tests.validation`.
The user can change the branch before approving.
Given an issue, set `issue: https://github.com/<owner>/<repo>/issues/<n>` (a full URL, also for `#X`);
otherwise delete the key.
`crew ls` and the TUI read it.

### Step 4: Self-critique

Run two critic personas in parallel against the draft spec: `specwriter-scope` (PR boundaries, task
granularity, split lines, builder compatibility, path clarity, verify lines, AC verifiability) and
`specwriter-adversarial` (whether the approach is correct, then the criteria).

1. **Dispatch** both: `crew_spec_agents(task_dir=TASK_DIR, action="dispatch")` returns one prompt per
   critic (its marker, the `crew-task:` line, the draft spec and the critic contract). Send each
   verbatim, in parallel, as a background subagent of that agent type.
2. **Collect findings** with `crew_spec_agents(task_dir=TASK_DIR, action="replies")` once both stop:
   the latest reply to each marker is the critic's, and its `crew-reply` block's `verdict` is its
   outcome. A critic in `pending` follows the `crew-dispatch` no-reply rule. **A reply without a valid `crew-reply` block is incomplete, not a
   clean pass:** name the lens and what it could not check; silence and "no findings" differ. A
   criterion about existing code whose behaviour you cannot confirm by reading goes to one
   `reviewer-probe` run, as the `crew-probing` skill says.
3. **Apply improvements** to the draft SPEC.md:
   - **Critical findings are blocking.** Address each one before presenting; when one needs a user
     decision you cannot infer, ask. Never present a spec with an open Critical finding.
   - **Important findings** should be addressed unless doing so contradicts a Critical finding or
     needs input you do not have; when you skip one, say why in the spec or the questions.
   - **Consider findings** are noted, not necessarily acted on.
   - When critics disagree on scope versus verifiability, the scope critic's judgment on task
     boundaries wins.
4. Proceed to Step 5 with the improved spec.

### Degraded fallback (no Task tool, no Agent tool)

Run the critics inline sequentially, each with its returned prompt (last resort).

### Step 5: Surface open questions

Present only questions that remain after Step 2b and the critics: items under `## Open questions`
and Critical findings that need a user decision. Use the same multiple-choice format with a
recommended option. Do not ask generic confirmation questions. When nothing remains, say so and ask
for approval.

### Step 6: Wait for approval

Incorporate any answers into the SPEC.md, remove resolved `[NEEDS CLARIFICATION]` items, present a
summary of what changed, and wait for the user to explicitly approve ("approved", "looks good",
"go"). A spec with open `[NEEDS CLARIFICATION]` items cannot be approved. Never begin implementation
until the user confirms. Answering questions is not approval; approving the updated spec is.

**Record Gate 1 on approval:** `crew_task_transition(move="approve", task_dir=TASK_DIR)`. It sets
`Status: APPROVED` (the only writer of that value, and only from `DRAFTING`) and refuses while
`[NEEDS CLARIFICATION]` items remain. Without it the spec stays `DRAFTING` and `crew implement`
refuses to start. Report the recorded status, then stop.

> Before approving, optionally run `crew review spec` for architectural and product review of this
> plan (dispatches Architecture, Adversarial, Product Flow, and conditionally Prompt Quality
> reviewers).

## Output

Save to `$TASK_DIR/SPEC.md`. Report back with a summary and any open questions. **Stop here**: do
not proceed to implementation.

> Next: <the `next` of `crew_next_step(root, task_dir=TASK_DIR, stage="spec")`>
