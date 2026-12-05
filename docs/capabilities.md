# Capabilities

<!-- generated (crew-lint.py --write-capabilities); edit the agents and skills, then regenerate -->

What each agent and skill can reach: the skills an agent preloads, the `crew_*` tools its text or a preloaded skill names, and who loads each skill.

## Agents

| Agent | Preloads | Crew tools |
| --- | --- | --- |
| `crew-pr-resolver` | crew-thread-method, crew-lookups, voice | none |
| `reviewer-adversarial` | crew-lookups, crew-testing | none |
| `reviewer-architecture` | crew-lookups, engineering | none |
| `reviewer-code-quality` | crew-lookups, crew-testing, engineering | none |
| `reviewer-explorer` | crew-explorer-protocol, crew-lookups | none |
| `reviewer-general` | crew-lookups, crew-testing, engineering | none |
| `reviewer-layers` | crew-lookups | none |
| `reviewer-probe` | crew-probing, crew-lookups | crew_review_finish |
| `reviewer-product-flow` | crew-lookups | none |
| `reviewer-prompt-quality` | crew-lookups, prompt-authoring | none |

## Skills

| Skill | Crew tools | Loaded by |
| --- | --- | --- |
| `crew-address-review` | crew_mem_cite, crew_mem_recall, crew_mem_write, crew_pr_read, crew_review_close, crew_review_outcomes, crew_review_record_outcome, crew_review_rounds | none |
| `crew-commit` | none | none |
| `crew-create-issue` | crew_pr_read, crew_repo_facts | none |
| `crew-dispatch` | crew_review_dispatch, crew_review_finish | named: skills/crew-resolve/SKILL.md; named: skills/crew-review/SKILL.md |
| `crew-explorer-protocol` | none | named: agents/reviewer-explorer.md; preload: reviewer-explorer |
| `crew-handoff` | crew_repo_facts | none |
| `crew-log` | crew_mem_inbox, crew_mem_journal, crew_mem_write | named: skills/crew-memory/SKILL.md |
| `crew-lookups` | none | named: agents/crew-pr-resolver.md; named: agents/references/reviewer-reads.md; named: agents/reviewer-layers.md; named: agents/reviewer-probe.md; named: skills/crew-explorer-protocol/SKILL.md; named: skills/engineering/SKILL.md; named: skills/spec-writing/SKILL.md; preload: crew-pr-resolver; preload: reviewer-adversarial; preload: reviewer-architecture; preload: reviewer-code-quality; preload: reviewer-explorer; preload: reviewer-general; preload: reviewer-layers; preload: reviewer-probe; preload: reviewer-product-flow; preload: reviewer-prompt-quality |
| `crew-memory` | crew_mem_cite, crew_mem_consolidate, crew_mem_inbox, crew_mem_journal, crew_mem_rescope, crew_mem_write | none |
| `crew-open-pr` | crew_pr_read | none |
| `crew-probing` | crew_review_finish | named: agents/reviewer-probe.md; named: skills/crew-resolve/SKILL.md; named: skills/crew-review/SKILL.md; named: skills/crew-thread-method/SKILL.md; preload: reviewer-probe |
| `crew-resolve` | crew_mem_journal, crew_pr_read, crew_resolve_prepare, crew_review_close, crew_review_outcomes, crew_review_record_outcome, crew_review_rounds | named: agents/crew-pr-resolver.md; named: skills/crew-address-review/SKILL.md |
| `crew-review` | crew_guidance, crew_pr_read, crew_repo_facts, crew_review_comments, crew_review_dispatch, crew_review_finish, crew_review_metrics, crew_review_prepare | named: skills/crew-resolve/references/acting-on-threads.md |
| `crew-testing` | none | named: agents/reviewer-code-quality.md; named: skills/crew-address-review/SKILL.md; named: skills/engineering/SKILL.md; preload: reviewer-adversarial; preload: reviewer-code-quality; preload: reviewer-general |
| `crew-thread-method` | none | named: agents/crew-pr-resolver.md; preload: crew-pr-resolver |
| `engineering` | none | named: rules/personal.mdc; named: skills/crew-testing/SKILL.md; preload: reviewer-architecture; preload: reviewer-code-quality; preload: reviewer-general |
| `prompt-authoring` | none | by path `(^\|/)(\.cursor\|\.claude\|rules\|agents\|skills\|prompts?)/.*\.mdc?$`: ; named: agents/reviewer-prompt-quality.md; named: skills/engineering/SKILL.md; preload: reviewer-prompt-quality |
| `spec-writing` | none | named: skills/crew-create-issue/SKILL.md |
| `typescript` | none | by path `\.tsx?$`: general package, code-quality package; named: addons/owner/skills/kibana/SKILL.md; named: skills/engineering/SKILL.md |
| `verification` | none | none |
| `voice` | none | named: addons/owner/skills/crew-idp/SKILL.md; named: agents/crew-pr-resolver.md; named: rules/personal.mdc; named: skills/crew-address-review/references/pr-loop.md; named: skills/crew-create-issue/SKILL.md; named: skills/crew-open-pr/SKILL.md; named: skills/crew-resolve/SKILL.md; named: skills/crew-review/references/evidence-and-comments.md; preload: crew-pr-resolver |
