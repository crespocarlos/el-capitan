# Surface disposition

This table is the checked-in inventory for the agent-facing surface. A source is retained only
when it enforces a costly invariant, packages state, or provides an independently useful skill.

| Source | Disposition | Boundary |
|---|---|---|
| `src/crew/tools.json` entries | enforce/package | The catalog is the installed command boundary; each entry carries its reason. |
| `agents/crew-builder.md` | retained agent | Writes the dispatched task and reports checked work. |
| `agents/crew-pr-resolver.md` | retained agent | Produces a read-only thread plan from an evidence package. |
| `agents/reviewer-*.md` | retained agent | Independent review lenses; read-only and package-backed. |
| `agents/specwriter-*.md` | retained agent | Independent spec exploration and critique. |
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
| `skills/crew-evals*/**` | specialized skill | Evaluation inspection and comparison. |
| `skills/crew-handoff/SKILL.md` | specialized skill | Explicit session handoff. |
| `skills/crew-log/SKILL.md` | package | Audit logging for owner-run records. |
| `skills/engineering/SKILL.md` | specialized skill | General engineering constraints. |
| `skills/prompt-authoring/SKILL.md` | specialized skill | Prompt authoring and evaluation. |
| `skills/spec-writing/SKILL.md` | specialized skill | Spec authoring when explicitly requested. |
| `skills/typescript/SKILL.md` | specialized skill | TypeScript-specific guidance. |
| `skills/voice/SKILL.md` | specialized skill | User-authored external prose. |
| Removed stage-routing source files | deleted surface | Old stage-command routing is removed; plain requests route directly. |
| Removed specification stage source | deleted surface | Spec stage command is not a supported compatibility interface. |
| Removed implementation stage source | deleted surface | Implement stage command is not a supported compatibility interface. |
| Removed commit stage source | deleted surface | Commit stage command is replaced by direct enforcement. |
| Removed PR stage source | deleted surface | PR stage command is replaced by direct enforcement. |
| `rules/agent-output.mdc` | merged | Output guidance is part of plain-request behavior, without a trailer. |
| `rules/memory-capture.mdc` | enforce | Prevents unsafe or low-value memory capture. |
| `hooks/**` | enforce | Hooks protect secrets, pushes, ownership, and evidence capture. |
