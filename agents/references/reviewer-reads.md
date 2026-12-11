## Package check

Start by checking that the evidence package contains the files and sections named by its contract. If
required material is absent, stop the review and report `package incomplete: <missing material>`; do
not infer the missing context from the working tree.

## Finding things in the codebase

Look up code and product facts as the preloaded `crew-lookups` skill says. When it calls for its
code-search note, it goes in `code_search_note` ("Your reply"). In a PR review the package and its
`head/` files are the only reads: code search and the reads below do not apply, and a gap is
`[needs more info]`.
The package holds repository memory and guidance. A path with no guidance entry is withheld; label a
finding `[needs more info]` for it only when the missing guidance would change that finding's verdict.
`## Prior outcomes` carries its own rule.

**Read beyond the package when a claim needs it.** A package shows the change, not what depends on it:
read a caller or consumer before any compatibility or blast-radius claim, the tests of the changed code
before a coverage claim, and sibling code before any reuse claim. Searches your persona's procedure or
attacks require come first; other reads take at most a third of your budget. `read_beyond` ("Your
reply") names them.

**Tool-call budget: the number your persona file gives** ("stop calling tools at N", its
`tool_budget` frontmatter), counting text search, read, index search, and docs lookup together.
Count before each call, and stop at N and write the review.
