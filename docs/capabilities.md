# Capabilities

<!-- generated (elcap lint --write-capabilities); edit the agents and skills, then regenerate -->

What each agent and skill can reach: the skills an agent preloads, the `elcap` MCP tools its text or a preloaded skill names, and who loads each skill.

## Agents

| Agent | Preloads | Elcap tools |
| --- | --- | --- |
| `pr-resolver` | thread-method, lookups, voice | review_head_read |
| `reviewer-acceptance` | lookups | review_head_read |
| `reviewer-attack` | lookups, testing | review_head_read |
| `reviewer-conventions` | lookups, testing, engineering | review_head_read |
| `reviewer-core` | lookups, testing, engineering | review_head_read |
| `reviewer-impact` | lookups, engineering | review_head_read |
| `reviewer-probe` | probing, lookups | review_finish, review_head_read |
| `reviewer-prompts` | lookups, prompt-authoring | review_head_read |
| `reviewer-verifier` | lookups | review_head_read |

## Skills

| Skill | Elcap tools | Loaded by |
| --- | --- | --- |
| `address-review` | mem_cite, mem_inbox, mem_recall, mem_write, pr_read, review_close, review_outcomes, review_record_outcome, review_rounds | named: skills/lens-review/references/auto-apply.md |
| `commit` | none | none |
| `create-issue` | pr_read, repo_facts | named: skills/plan-style/references/acceptance-criteria.md |
| `dispatch-agents` | review_dispatch, review_finish | named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md |
| `engineering` | none | named: .claude/CLAUDE.md; named: rules/core.mdc; named: src/harness/install/prompts/memory-block.md; preload: reviewer-conventions; preload: reviewer-core; preload: reviewer-impact |
| `handoff` | repo_facts | none |
| `journal-entry` | mem_inbox, mem_journal, mem_write | named: skills/repo-memory/SKILL.md |
| `lens-review` | guidance, resolve_prepare, review_comments, review_dispatch, review_finish, review_head_read, review_metrics, review_prepare | named: skills/resolve-pr/references/acting-on-threads.md |
| `lookups` | review_head_read | named: addon/skills/kibana/SKILL.md; named: agents/pr-resolver.md; named: agents/references/reviewer-reads.md; named: agents/reviewer-probe.md; named: skills/engineering/SKILL.md; named: skills/plan-style/SKILL.md; preload: pr-resolver; preload: reviewer-acceptance; preload: reviewer-attack; preload: reviewer-conventions; preload: reviewer-core; preload: reviewer-impact; preload: reviewer-probe; preload: reviewer-prompts; preload: reviewer-verifier |
| `onboard-repo` | repo_facts | none |
| `open-pr` | pr_read, repo_facts | none |
| `plan-style` | mem_recall | named: skills/create-issue/SKILL.md |
| `probing` | review_finish | named: agents/reviewer-probe.md; named: skills/lens-review/SKILL.md; named: skills/resolve-pr/SKILL.md; named: skills/thread-method/SKILL.md; preload: reviewer-probe |
| `prompt-authoring` | none | by path `(^\|/)(\.cursor\|\.claude\|rules\|agents\|skills\|prompts?)/.*\.mdc?$`: core package; named: agents/reviewer-prompts.md; named: skills/engineering/SKILL.md; preload: reviewer-prompts |
| `repo-memory` | mem_cite, mem_consolidate, mem_inbox, mem_journal, mem_read, mem_rescope, mem_retire, mem_write | none |
| `resolve-pr` | mem_journal, pr_read, resolve_prepare, review_close, review_outcomes, review_record_outcome, review_rounds | named: agents/pr-resolver.md; named: skills/address-review/SKILL.md |
| `testing` | none | by a lens rule: impact package; named: skills/address-review/SKILL.md; named: skills/engineering/SKILL.md; preload: reviewer-attack; preload: reviewer-conventions; preload: reviewer-core |
| `thread-method` | none | named: agents/pr-resolver.md; preload: pr-resolver |
| `typescript` | none | by path `\.tsx?$`: core package, conventions package; named: addon/skills/kibana/SKILL.md; named: skills/engineering/SKILL.md |
| `using-el-capitan` | mem_recall | none |
| `verification` | none | named: skills/address-review/SKILL.md |
| `voice` | none | named: addon/skills/idp/SKILL.md; named: agents/pr-resolver.md; named: rules/core.mdc; named: skills/address-review/references/pr-loop.md; named: skills/create-issue/SKILL.md; named: skills/lens-review/references/evidence-and-comments.md; named: skills/open-pr/SKILL.md; named: skills/resolve-pr/SKILL.md; preload: pr-resolver |
