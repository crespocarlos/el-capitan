# Shared rules

Canonical rules live in `rules/`. Claude Code reads no `alwaysApply`, so an always-on rule is
imported here; anything scoped is a skill whose description triggers it. A routed skill runs in the
main session, so it dispatches its subagents from there.

@~/.claude/el-capitan/personal.md
@~/.claude/el-capitan/agent-output.md
@~/.claude/el-capitan/crew-router.md
@~/.claude/el-capitan/memory-capture.md

<!-- el-capitan:memory -->
Session memory is injected at session start; task-start recall is `personal.mdc` "Recall memory first".
<!-- /el-capitan:memory -->
