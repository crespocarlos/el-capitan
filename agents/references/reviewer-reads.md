## Package check

Start by checking that the evidence package contains the files and sections named by its contract. If
required material is absent, stop the review and report `package incomplete: <missing material>`; do
not infer the missing context from the working tree.

## Finding things in the codebase

Look up code and product facts as the preloaded `crew-lookups` skill says. For a name in the local
checkout (never in PR mode), `crew_symbol(root, name)` answers its definitions, references and tests
in one call. When a code-search server listed under `## MCP servers` cannot be reached, put
`code search unreachable: used text search` on its own line at the top of your reply.
The package holds repository memory and guidance. A path with no guidance entry is withheld; label a
finding `[needs more info]` for it only when the missing guidance would change that finding's verdict.
`## Prior outcomes` carries its own rule.

**Look beyond the package, briefly.** A package shows the change, not what depends on it, and an
explorer section reaches only some packages. Spend at least one call, and at most a third of your
budget, on what the change touches: a caller or consumer before any compatibility or blast-radius
claim, the tests of the changed code, or sibling code before any reuse claim. Searches your persona's
procedure or attacks require come first and may exceed that cap; it applies to discretionary reads.
Put
`Read beyond the package: <files, or none>` on its own line at the top of your reply (after the
code-search note when there is one), so the reader can tell what the review saw.

**Tool-call budget: the number your persona file gives** ("stop calling tools at N", its
`tool_budget` frontmatter), counting text search, read, index search, and docs lookup together.
Count before each call, and stop at N and write the review.
