---
name: crew-explorer-protocol
description: "Use only inside reviewer-explorer, which preloads it: how they spend their search budget and return their summary."
---

# Explorer protocol

How the read-only explorer (`reviewer-explorer`) searches. Its file
sets its own questions, budget counts, and output sections; this skill sets how the calls are spent.

## Tool priority

Look up code and product facts as the `crew-lookups` skill says. Read only the ranges a search
identified, never a whole file: the summary you return is what the consumer reads instead of the file.
Validate the launch package before searching. If its questions, project context, or repository
identity is missing, return `package incomplete: <missing material>` and no invented summary.

## Budget slots

The explorer's budget line gives a count per slot and a total; stop when the total is spent and report
what is still open.

| Slot | Calls that count |
| --- | --- |
| docs lookup | a docs-server search or page fetch, or an official-docs or library-source read, for a product or API fact a question depends on |
| index check | the index's repository or ref list, once, before any index search |
| index search | the index's search, grep or tree tool, or the harness's own index search |
| repository search | a path or text search (`Grep`/`Glob` in Cursor, the native search tool elsewhere) |
| file read | the index's line-range read, or a native read of a line range |

When the code index is unreachable, the index slots go to repository search, and the lookups line
`code search unreachable: used text search` goes in the summary.

## Returning

Return the summary the explorer file defines, closed by one `crew-reply` block (the last thing in the
reply): `{"sections": {"<section heading>": ["<item, path:line first>", ...]}}`, one key per
section that has items (`{}` when nothing was found). A reply without a valid block is pending. Omit
an empty section rather than padding it; keep excerpts to the lines that show the pattern; never
paste a whole file. The summary feeds the consumer's context, so a fact you summarized is one it
does not re-read.
