# Shared rules

Canonical rules live in `rules/`; an always-on rule loads through install's block in the global
CLAUDE.md, so this file imports none; a scoped rule is a skill whose description triggers it. A
routed skill runs in the main session, so it dispatches its subagents from there.

<!-- el-capitan:memory -->
Nothing injects memory: at the start of non-trivial work call `crew_mem_recall` (the `crew` MCP server) with the task as the query. When a recalled unit changes what you do, record it with `crew_mem_cite` (`helped`, or `misled` when it was wrong).
Before editing code load the `engineering` skill; before editing a prompt, agent, skill or rule file load `prompt-authoring`.
<!-- /el-capitan:memory -->
