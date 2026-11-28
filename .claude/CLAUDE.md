# Shared rules

Canonical rules live in `rules/`. Claude Code reads no `alwaysApply` or globs, so an always-on rule
is imported here; a scoped rule or skill gets a one-line pointer (here, or in `personal.mdc` "Scoped
rules and skills").

Read ~/.claude/el-capitan/typescript.md before writing a .ts or .tsx file.
Read ~/.cursor/skills/prompt-authoring/SKILL.md before the work its description names.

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

For an explicit `crew <command>`, invoke the routed skill with the `Skill` tool; it runs in the main
session. The orchestrators (`crew-reviewer`, `crew-specwriter`) are skills, so they dispatch their
personas from the main session, each with its own context window. Never load a skill or agent file
by path to run it. `crew-pr-resolver`: the router's Dispatch.

<!-- el-capitan:memory -->
Claude Code and Cursor inject session memory at session start; other harnesses run `~/.agent/bin/crew-mem.py context --mode session` at task start. Follow `~/.cursor/skills/crew-memory/references/contract.md`.
<!-- /el-capitan:memory -->
