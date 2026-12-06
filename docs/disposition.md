# Surface disposition

This table is the checked-in inventory for the agent-facing surface. A source is retained only
when it enforces a costly invariant, packages state, or provides an independently useful skill.

| Source | Disposition | Boundary |
|---|---|---|
| `src/crew/tools.json` entries | enforce/package | The catalog is the installed command boundary; each entry carries its reason. |
| `agents/crew-pr-resolver.md` | retained agent | Produces a read-only thread plan from an evidence package. |
| `agents/reviewer-*.md` | retained agent | Independent review lenses; read-only and package-backed. |
| `agents/references/*.md` | package | Shared contracts loaded by retained agents. |
| `skills/crew-review/SKILL.md` | specialized skill | Review is independently callable and evidence-producing. |
| `skills/crew-resolve/SKILL.md` | specialized skill | Resolve is independently callable and snapshot-based. |
| `skills/crew-address-review/SKILL.md` | specialized skill | Applies or rejects review findings. |
| `skills/crew-testing/SKILL.md` | specialized skill | Verification guidance is callable without a workflow stage. |
| `skills/verification/SKILL.md` | specialized skill | Shared verification contract for plain and workflow-originated changes. |
| `skills/crew-lookups/SKILL.md` | specialized skill | Bounded code and documentation lookup. |
| `skills/crew-memory/SKILL.md` | specialized skill | Explicit memory maintenance and recall. |
| `skills/crew-probing/SKILL.md` | specialized skill | Throwaway evidence probes. |
| `skills/crew-dispatch/SKILL.md` | package | Shared dispatch contracts for retained agents. |
| `skills/crew-explorer-protocol/SKILL.md` | package | Explorer evidence contract. |
| `skills/crew-thread-method/SKILL.md` | package | Resolver thread-decision contract. |
| `skills/crew-create-issue/SKILL.md` | specialized skill | Issue drafting independent of implementation stages. |
| `skills/crew-commit/SKILL.md` | specialized skill | Commit scope and message; the `commit-format` guard enforces the format. |
| `skills/crew-open-pr/SKILL.md` | specialized skill | PR target, description and labels; the `pr-draft` and `pr-repo` guards enforce draft and target. |
| `skills/crew-handoff/SKILL.md` | specialized skill | Explicit session handoff. |
| `skills/crew-log/SKILL.md` | package | Audit logging for owner-run records. |
| `skills/engineering/SKILL.md` | specialized skill | General engineering constraints. |
| `skills/prompt-authoring/SKILL.md` | specialized skill | Prompt authoring and evaluation. |
| `skills/plan-style/SKILL.md` | specialized skill | How a plan is shaped, in any harness plan mode or without one. |
| `skills/typescript/SKILL.md` | specialized skill | TypeScript-specific guidance. |
| `skills/voice/SKILL.md` | specialized skill | User-authored external prose. |
| Removed stage-routing source files | deleted surface | Old stage-command routing is removed; plain requests route directly. |
| Removed specification stage source | deleted surface | Spec stage command is not a supported compatibility interface. |
| Removed implementation stage source | deleted surface | Implement stage command is not a supported compatibility interface. |
| `rules/agent-output.mdc` | merged | Output guidance is part of plain-request behavior, without a trailer. |
| Removed memory-capture rule | merged | Capture criteria live in the `crew-memory` skill's contract, loaded when a lesson qualifies. |
| Removed router rule | deleted | Plain requests are the default; nothing needed a trigger. |
| `hooks/**` | enforce | Hooks protect secrets, pushes, ownership, and evidence capture. |
