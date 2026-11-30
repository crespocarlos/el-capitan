---
name: crew
description: "Use when a message starts with 'crew', or a plain code request runs as 'crew implement': el-capitan's routing table, the build and respond workflows, the task state machine and its gates, and workflow progress."
---

# el-capitan

Each workflow is a skill: invoke it by name with the Skill tool (its description names its trigger),
never by reading its file. A skill or agent outside this table is an add-on: route to it by its
description.

**Tools only.** Crew steps are the `crew_*` tools of the `crew` (read) and `crew-ops` (write) MCP
servers, called with named arguments, `root` the workspace checkout (a worker: its `WORK_DIR`); no
agent runs a crew script. When the crew tools are missing or refuse as stale, stop and name the
cause: restart the crew servers, or run `crew doctor` from a terminal. Offer no script or manual
fallback.

## Routing table

| Trigger | Crew member |
|---|---|
| `crew spec` issue/URL/description | crew-spec |
| `crew implement` | crew-implement → crew-builder |
| `crew commit` | crew-commit (respond workflow) |
| `crew open pr` | crew-open-pr |
| `crew review address` | crew-address-review skill — not crew-review |
| `crew review close` | crew-address-review skill → `crew_review_close` |
| `crew review` [PR #X \| spec \| idea \| changes \| (self)] | crew-review — `changes`: staged; `idea`: proposal |
| `crew pr` view\|diff\|repo\|issue | `crew_pr_read`; writes stay `gh` |
| `crew resolve PR` #X or URL | crew-resolve → crew-pr-resolver |
| `crew log` | crew-log |
| `crew memory` add text\|seed\|consolidate | crew-memory skill |
| `crew create issue` description | crew-create-issue |
| `crew evals` | crew-evals skill |
| `crew e2e` [PR\|status\|setup] | crew-e2e skill |
| `crew handoff` [resume] | crew-handoff skill |
| `crew ls` [all] [repo R] [status S] | `crew_task_list`, shown as a table |
| `crew report` [since 30d] [repo R] | `crew_task_stats` |
| `crew doctor` | owner's terminal only: `crew-doctor`; it checks the crew servers themselves |
| `crew gc` [--apply] | owner's terminal only: `crew-task` gc [--apply]; retention deletes task state |
| `crew help` | print this routing table (`crew-lint` generates it) |
| `crew idp` | crew-idp skill (quarterly, not a stage) |

**This table is authoritative**: no judgment-call overrides. A terminal command is never run by an
agent: name it, and the README's command it maps to, for the owner.

## Workflows

- **build** — `crew spec <issue>` → spec → implement → review → open-pr (Gate 2, then `ship`); ends
  at a draft PR.
- **respond** — `crew resolve PR <PR>` → address-pr → review → commit → push → reply; ends when every
  approved thread is replied to and pushed. Reviewer approval is external.

## State machine

```
DRAFTING → [gate: approve spec] → APPROVED → IMPLEMENTING → DONE
```

Review and commit are steps inside `IMPLEMENTING`; their results are evidence, not states. Opening
a PR ends it: the review cycle and the merge after that do not change the task's state.
Side states: `ON-HOLD` (automatic after 14 idle days) and `ABANDONED` (user only).

A gate is a user approval. Gate 1 is the user approving SPEC.md (`crew-spec` Step 6,
`crew_task_transition(move="approve")`); APPROVED → IMPLEMENTING is automatic (`crew_task_prepare`).
Gate 2 is the user approving the PR title, description, base and target in `crew-open-pr`, which
then calls `crew_task_ship`: it never asks and runs no tests, since verification is
`crew_task_verify`'s during implement and CI's on the PR. Gate 1 freezes the spec's `tests:` block:
only the owner changes it, with a terminal-only command; ask them, never edit it.

`DONE` is written only by the `done` move (`crew_task_ship`, or `crew_task_transition` for a PR opened
outside it) and means a PR is open; PROGRESS.md and METRIC lines are audit records, never gate
inputs. An idle DRAFTING or APPROVED task goes `ON-HOLD` with its prior state in the status; no tool
resumes it, so ask the owner to set Status back to the `was` value. A task can hold several PRs.

## Workflow progress

A skill this table routes that has two or more `Step N` headings: mirror them and its tools'
`steps` in your harness's progress tool, if any. In progress at its start (parallel ones together);
done when its check passes, its gate is answered, a tool's `completed` names it, or (a heading) the
next starts; removed if skipped. A failure or no answer overrides every done trigger: back to
pending, named in the report. Only the main session drives it.

## Invariants

- Never start `build` implementation without an approved SPEC.md.
- Done means the acceptance criteria pass.
- Git/gh is the source of truth for pipeline state; PROGRESS.md is the audit trail.
- `crew review` runs before the commit in both workflows, unless the owner answers `--no-review` in
  `respond`. Mid-iteration, ask an inline question or run one adversarial check.
- Every skill step that hands off names the next step and says "proceed immediately".
- Autopilot chains between gates, never through them, and never retries a failure on its own.
- A `next` with `chain: true` always runs at once: invoke its command's skill, which prints the trailer.
- Autopilot pauses and asks per `personal.mdc` "When to ask", and also when a step changes a public
  contract.
