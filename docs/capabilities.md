# Capabilities

<!-- generated (crew-lint.py --write-capabilities); edit the agents and skills, then regenerate -->

What each agent and skill can reach: the skills an agent preloads, the `crew_*` tools its text or a preloaded skill names, and who loads each skill.

## Agents

| Agent | Preloads | Crew tools |
| --- | --- | --- |
| `crew-builder` | crew-testing, crew-lookups, engineering | crew_guidance, crew_mem_recall |
| `crew-pr-resolver` | crew-thread-method, crew-lookups, voice | none |
| `reviewer-adversarial` | crew-lookups, crew-testing | none |
| `reviewer-architecture` | crew-lookups, engineering | none |
| `reviewer-code-quality` | crew-lookups, crew-testing, engineering | none |
| `reviewer-explorer` | crew-explorer-protocol, crew-lookups | none |
| `reviewer-layers` | crew-lookups | none |
| `reviewer-probe` | crew-probing, crew-lookups | crew_review_finish |
| `reviewer-product-flow` | crew-lookups | none |
| `reviewer-prompt-quality` | crew-lookups, prompt-authoring | none |
| `specwriter-adversarial` | crew-lookups, engineering | none |
| `specwriter-explorer` | crew-explorer-protocol, crew-lookups | none |
| `specwriter-scope` | crew-lookups, engineering | none |

## Skills

| Skill | Crew tools | Loaded by |
| --- | --- | --- |
| `crew` | crew_pr_read, crew_review_close, crew_task_list, crew_task_prepare, crew_task_report, crew_task_ship, crew_task_stats, crew_task_transition | named: rules/crew-router.mdc; named: skills/crew-handoff/SKILL.md |
| `crew-address-review` | crew_mem_cite, crew_mem_recall, crew_mem_write, crew_next_step, crew_pr_read, crew_repo_facts, crew_review_close, crew_review_outcomes, crew_review_record_outcome, crew_review_rounds, crew_task_context, crew_task_prepare, crew_task_worktree | route: crew review address; route: crew review close |
| `crew-commit` | crew_next_step, crew_pr_read, crew_repo_facts, crew_task_context, crew_task_log | named: skills/crew-address-review/references/pr-loop.md; named: skills/crew-resolve/references/acting-on-threads.md; route: crew commit |
| `crew-create-issue` | crew_next_step, crew_pr_read, crew_repo_facts | route: crew create issue |
| `crew-dispatch` | crew_review_dispatch, crew_review_finish, crew_spec_agents | named: skills/crew-implement/SKILL.md; named: skills/crew-implement/references/worker-dispatch.md; named: skills/crew-resolve/SKILL.md; named: skills/crew-review/SKILL.md; named: skills/crew-spec/SKILL.md |
| `crew-explorer-protocol` | none | named: agents/reviewer-explorer.md; named: agents/specwriter-explorer.md; preload: reviewer-explorer; preload: specwriter-explorer |
| `crew-handoff` | crew_repo_facts, crew_task_context | route: crew handoff |
| `crew-implement` | crew_mem_write, crew_next_step, crew_review_finish, crew_task_context, crew_task_list, crew_task_log, crew_task_prepare, crew_task_report, crew_task_ship, crew_task_transition | route: crew implement |
| `crew-log` | crew_mem_inbox, crew_mem_journal, crew_mem_write, crew_task_context | route: crew log |
| `crew-lookups` | none | named: agents/crew-builder.md; named: agents/crew-pr-resolver.md; named: agents/references/critic-contract.md; named: agents/references/reviewer-reads.md; named: agents/reviewer-layers.md; named: agents/reviewer-probe.md; named: skills/crew-explorer-protocol/SKILL.md; named: skills/crew-spec/SKILL.md; named: skills/engineering/SKILL.md; named: skills/spec-writing/SKILL.md; preload: crew-builder; preload: crew-pr-resolver; preload: reviewer-adversarial; preload: reviewer-architecture; preload: reviewer-code-quality; preload: reviewer-explorer; preload: reviewer-layers; preload: reviewer-probe; preload: reviewer-product-flow; preload: reviewer-prompt-quality; preload: specwriter-adversarial; preload: specwriter-explorer; preload: specwriter-scope |
| `crew-memory` | crew_mem_cite, crew_mem_consolidate, crew_mem_inbox, crew_mem_journal, crew_mem_rescope, crew_mem_write | route: crew memory |
| `crew-open-pr` | crew_mem_consolidate, crew_mem_inbox, crew_mem_journal, crew_pr_read, crew_repo_facts, crew_task_context, crew_task_ship, crew_task_transition | route: crew open pr |
| `crew-probing` | crew_review_finish | named: agents/reviewer-probe.md; named: skills/crew-resolve/SKILL.md; named: skills/crew-review/SKILL.md; named: skills/crew-spec/SKILL.md; named: skills/crew-thread-method/SKILL.md; preload: reviewer-probe |
| `crew-resolve` | crew_mem_journal, crew_next_step, crew_pr_read, crew_resolve_prepare, crew_review_close, crew_review_rounds, crew_task_worktree | named: agents/crew-pr-resolver.md; route: crew resolve PR |
| `crew-review` | crew_guidance, crew_next_step, crew_pr_read, crew_repo_facts, crew_review_comments, crew_review_dispatch, crew_review_finish, crew_review_prepare, crew_task_context, crew_task_transition | route: crew review |
| `crew-spec` | crew_mem_recall, crew_next_step, crew_pr_read, crew_spec_agents, crew_task_prepare, crew_task_transition | route: crew spec |
| `crew-testing` | none | named: agents/crew-builder.md; named: agents/reviewer-code-quality.md; named: skills/crew-address-review/SKILL.md; named: skills/crew-implement/SKILL.md; named: skills/engineering/SKILL.md; preload: crew-builder; preload: reviewer-adversarial; preload: reviewer-code-quality |
| `crew-thread-method` | none | named: agents/crew-pr-resolver.md; preload: crew-pr-resolver |
| `engineering` | none | named: rules/personal.mdc; named: skills/crew-spec/SKILL.md; named: skills/crew-testing/SKILL.md; preload: crew-builder; preload: reviewer-architecture; preload: reviewer-code-quality; preload: specwriter-adversarial; preload: specwriter-scope |
| `prompt-authoring` | none | by path `(^\|/)(\.cursor\|\.claude\|rules\|agents\|skills\|prompts?)/.*\.mdc?$\|prompt`: builder prompt; named: agents/reviewer-prompt-quality.md; named: skills/engineering/SKILL.md; preload: reviewer-prompt-quality |
| `spec-writing` | none | named: skills/crew-spec/SKILL.md |
| `typescript` | none | by path `\.tsx?$`: builder prompt, code-quality package; named: addons/owner/skills/kibana/SKILL.md; named: skills/engineering/SKILL.md |
| `voice` | none | named: addons/owner/skills/crew-idp/SKILL.md; named: agents/crew-pr-resolver.md; named: rules/personal.mdc; named: skills/crew-address-review/references/pr-loop.md; named: skills/crew-resolve/SKILL.md; named: skills/crew-resolve/references/acting-on-threads.md; named: skills/crew-review/references/evidence-and-comments.md; preload: crew-pr-resolver |
