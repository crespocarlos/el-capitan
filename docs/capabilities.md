# Capabilities

<!-- generated (elcap-lint.py --write-capabilities); edit the agents and skills, then regenerate -->

What each agent and skill can reach: the skills an agent preloads, the `elcap` MCP tools its text or a preloaded skill names, and who loads each skill.

## Agents

| Agent | Preloads | Elcap tools |
| --- | --- | --- |
| `elcap-pr-resolver` | thread-method, lookups, voice | none |
| `reviewer-acceptance` | lookups | none |
| `reviewer-attack` | lookups, testing | none |
| `reviewer-core` | lookups, testing, engineering | none |
| `reviewer-explorer` | explorer-protocol, lookups | none |
| `reviewer-impact` | lookups, engineering | none |
| `reviewer-probe` | probing, lookups | review_finish |
| `reviewer-prompts` | lookups, prompt-authoring | none |
| `reviewer-verifier` | lookups | none |

## Skills

| Skill | Elcap tools | Loaded by |
| --- | --- | --- |
| `address-review` | mem_cite, mem_recall, mem_write, pr_read, review_close, review_outcomes, review_record_outcome, review_rounds | none |
| `commit` | none | none |
| `create-issue` | pr_read, repo_facts | named: skills/plan-style/references/acceptance-criteria.md |
| `dispatch-agents` | review_dispatch, review_finish | named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md |
| `engineering` | none | named: .claude/CLAUDE.md; named: rules/personal.mdc; named: src/harness/install/prompts/memory-block.md; preload: reviewer-core; preload: reviewer-impact |
| `explorer-protocol` | none | named: agents/reviewer-explorer.md; preload: reviewer-explorer |
| `handoff` | repo_facts | none |
| `journal-entry` | mem_inbox, mem_journal, mem_write | named: skills/repo-memory/SKILL.md |
| `lens-review` | guidance, pr_read, repo_facts, resolve_prepare, review_comments, review_dispatch, review_finish, review_head_read, review_metrics, review_prepare | named: skills/resolve-pr/references/acting-on-threads.md |
| `lookups` | none | named: addons/owner/skills/kibana/SKILL.md; named: agents/elcap-pr-resolver.md; named: agents/references/reviewer-reads.md; named: agents/reviewer-probe.md; named: skills/engineering/SKILL.md; named: skills/explorer-protocol/SKILL.md; named: skills/plan-style/SKILL.md; preload: elcap-pr-resolver; preload: reviewer-acceptance; preload: reviewer-attack; preload: reviewer-core; preload: reviewer-explorer; preload: reviewer-impact; preload: reviewer-probe; preload: reviewer-prompts; preload: reviewer-verifier |
| `open-pr` | pr_read | none |
| `plan-style` | mem_recall | named: skills/create-issue/SKILL.md |
| `probing` | review_finish | named: agents/reviewer-probe.md; named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md; named: skills/thread-method/SKILL.md; preload: reviewer-probe |
| `prompt-authoring` | none | by path `(^\|/)(\.cursor\|\.claude\|rules\|agents\|skills\|prompts?)/.*\.mdc?$`: core package; named: agents/reviewer-prompts.md; named: skills/engineering/SKILL.md; preload: reviewer-prompts |
| `repo-memory` | mem_cite, mem_consolidate, mem_inbox, mem_journal, mem_read, mem_rescope, mem_retire, mem_write | none |
| `resolve-pr` | mem_journal, pr_read, resolve_prepare, review_close, review_outcomes, review_record_outcome, review_rounds | named: agents/elcap-pr-resolver.md; named: skills/address-review/SKILL.md |
| `testing` | none | by a lens rule: impact package; named: skills/address-review/SKILL.md; named: skills/engineering/SKILL.md; preload: reviewer-attack; preload: reviewer-core |
| `thread-method` | none | named: agents/elcap-pr-resolver.md; preload: elcap-pr-resolver |
| `typescript` | none | by path `\.tsx?$`: core package; named: addons/owner/skills/kibana/SKILL.md; named: skills/engineering/SKILL.md |
| `using-el-capitan` | mem_recall | none |
| `verification` | none | none |
| `voice` | none | named: addons/owner/skills/idp/SKILL.md; named: agents/elcap-pr-resolver.md; named: rules/personal.mdc; named: skills/address-review/references/pr-loop.md; named: skills/create-issue/SKILL.md; named: skills/lens-review/references/evidence-and-comments.md; named: skills/open-pr/SKILL.md; named: skills/resolve-pr/SKILL.md; preload: elcap-pr-resolver |
