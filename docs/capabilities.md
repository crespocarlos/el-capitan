# Capabilities

<!-- generated (crew-lint.py --write-capabilities); edit the agents and skills, then regenerate -->

What each agent and skill can reach: the skills an agent preloads, the `crew_*` tools its text or a preloaded skill names, and who loads each skill.

## Agents

| Agent | Preloads | Crew tools |
| --- | --- | --- |
| `crew-pr-resolver` | thread-method, lookups, voice | none |
| `reviewer-acceptance` | lookups | none |
| `reviewer-attack` | lookups, testing | none |
| `reviewer-core` | lookups, testing, engineering | none |
| `reviewer-explorer` | explorer-protocol, lookups | none |
| `reviewer-impact` | lookups, engineering | none |
| `reviewer-probe` | probing, lookups | crew_review_finish |
| `reviewer-prompts` | lookups, prompt-authoring | none |
| `reviewer-verifier` | lookups | none |

## Skills

| Skill | Crew tools | Loaded by |
| --- | --- | --- |
| `address-review` | crew_mem_cite, crew_mem_recall, crew_mem_write, crew_pr_read, crew_review_close, crew_review_outcomes, crew_review_record_outcome, crew_review_rounds | none |
| `commit` | none | none |
| `create-issue` | crew_pr_read, crew_repo_facts | named: skills/plan-style/references/acceptance-criteria.md |
| `dispatch-agents` | crew_review_dispatch, crew_review_finish | named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md |
| `engineering` | none | named: .claude/CLAUDE.md; named: rules/personal.mdc; named: src/harness/install/prompts/memory-block.md; preload: reviewer-core; preload: reviewer-impact |
| `explorer-protocol` | none | named: agents/reviewer-explorer.md; preload: reviewer-explorer |
| `handoff` | crew_repo_facts | none |
| `journal-entry` | crew_mem_inbox, crew_mem_journal, crew_mem_write | named: skills/repo-memory/SKILL.md |
| `lens-review` | crew_guidance, crew_pr_read, crew_repo_facts, crew_review_comments, crew_review_dispatch, crew_review_finish, crew_review_head_read, crew_review_metrics, crew_review_prepare | named: skills/resolve-pr/references/acting-on-threads.md |
| `lookups` | none | named: addons/owner/skills/kibana/SKILL.md; named: agents/crew-pr-resolver.md; named: agents/references/reviewer-reads.md; named: agents/reviewer-probe.md; named: skills/engineering/SKILL.md; named: skills/explorer-protocol/SKILL.md; named: skills/plan-style/SKILL.md; preload: crew-pr-resolver; preload: reviewer-acceptance; preload: reviewer-attack; preload: reviewer-core; preload: reviewer-explorer; preload: reviewer-impact; preload: reviewer-probe; preload: reviewer-prompts; preload: reviewer-verifier |
| `open-pr` | crew_pr_read | none |
| `plan-style` | crew_mem_recall | named: skills/create-issue/SKILL.md |
| `probing` | crew_review_finish | named: agents/reviewer-probe.md; named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md; named: skills/thread-method/SKILL.md; preload: reviewer-probe |
| `prompt-authoring` | none | by path `(^\|/)(\.cursor\|\.claude\|rules\|agents\|skills\|prompts?)/.*\.mdc?$`: core package; named: agents/reviewer-prompts.md; named: skills/engineering/SKILL.md; preload: reviewer-prompts |
| `repo-memory` | crew_mem_cite, crew_mem_consolidate, crew_mem_inbox, crew_mem_journal, crew_mem_read, crew_mem_rescope, crew_mem_retire, crew_mem_write | none |
| `resolve-pr` | crew_mem_journal, crew_pr_read, crew_resolve_prepare, crew_review_close, crew_review_outcomes, crew_review_record_outcome, crew_review_rounds | named: agents/crew-pr-resolver.md; named: skills/address-review/SKILL.md |
| `testing` | none | by a lens rule: impact package; named: skills/address-review/SKILL.md; named: skills/engineering/SKILL.md; preload: reviewer-attack; preload: reviewer-core |
| `thread-method` | none | named: agents/crew-pr-resolver.md; preload: crew-pr-resolver |
| `typescript` | none | by path `\.tsx?$`: core package; named: addons/owner/skills/kibana/SKILL.md; named: skills/engineering/SKILL.md |
| `using-el-capitan` | crew_mem_recall | none |
| `verification` | none | none |
| `voice` | none | named: addons/owner/skills/idp/SKILL.md; named: agents/crew-pr-resolver.md; named: rules/personal.mdc; named: skills/address-review/references/pr-loop.md; named: skills/create-issue/SKILL.md; named: skills/lens-review/references/evidence-and-comments.md; named: skills/open-pr/SKILL.md; named: skills/resolve-pr/SKILL.md; preload: crew-pr-resolver |
