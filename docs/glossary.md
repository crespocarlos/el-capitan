# Glossary

The words the docs and the agents use. The prompts' own glossary, one term per concept, is in
[`src/crew/AGENTS.md`](../src/crew/AGENTS.md#glossary).

| Term | Meaning |
|---|---|
| **Spec** | A document written from the spec template: problem, acceptance criteria, tests. Optional; nothing requires one before an edit. |
| **Gate** | A point where work stops for approval before a costly or hard-to-reverse action. A check run on its own is verification, not a gate. |
| **Orchestrator** | A skill run inline in your session that coordinates independent personas or steps. |
| **Worker** | An agent dispatched in the background to produce a stage's work: `crew-pr-resolver` analyses review threads read-only. |
| **Persona** | One reviewer or critic lens (adversarial, architecture, code quality, product flow, prompt quality, scope) that reads a package and returns findings. |
| **Hunk** | One contiguous changed block in a diff, numbered `h1`, `h2`, and so on, so a finding and a gate can cite the same change. |
| **Layer map** | The diff grouped into ordered layers (`layers.json`) so each persona reads in a sensible order. Every hunk sits in exactly one layer. |
| **Package** | The context one persona receives: contract, mode, hunk reference, guidance, memory, spec, and the diff. |
| **Finding** | One reported issue, with a severity label, a `file:line` anchor, evidence, and a verdict. |
| **Unit** | One typed Markdown file in `~/.agent/memory`: a durable lesson, a procedure, a project fact, or an observation. |
| **Inbox** | `~/.agent/memory/.inbox/`: drafted memory units waiting for your approval. Nothing in it is recalled until it is imported. |
| **Guard** | A hook that can block a command or a write: the shell guard (credentials, destructive git, owner-only and other rules) and the PR-review read guard. See [hooks](hooks.md). |
