# Shared rules

Canonical rules live in `rules/`; an always-on rule loads through install's block in the global
CLAUDE.md, so this file imports none; a scoped rule is a skill whose description triggers it. A
routed skill runs in the main session, so it dispatches its subagents from there.

<!-- el-capitan:memory -->
Session memory is injected at session start; task-start recall is `personal.mdc` "Recall memory first".
<!-- /el-capitan:memory -->
