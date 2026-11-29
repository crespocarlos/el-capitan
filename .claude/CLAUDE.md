# Shared rules

Canonical rules live in `rules/`. Claude Code reads no `alwaysApply`, so an always-on rule is
imported here; anything scoped is a skill whose description triggers it.

@~/.claude/el-capitan/personal.md
@~/.claude/el-capitan/agent-output.md
@~/.claude/el-capitan/crew-router.md
@~/.claude/el-capitan/crew-orchestrator.md
@~/.claude/el-capitan/memory-capture.md

---

# el-capitan

Routing, workflows and the pipeline state machine live in the imported rules; this file adds only
harness specifics.

## Invocation

A routed skill runs in the main session. The orchestrators (`crew-reviewer`, `crew-specwriter`,
`crew-resolve`) are skills, so they dispatch their subagents from the main session, each with its own
context window.

<!-- el-capitan:memory -->
Session memory is injected at session start; task-start recall is `personal.mdc` "Recall memory first".
<!-- /el-capitan:memory -->
