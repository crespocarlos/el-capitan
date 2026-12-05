Read beyond the package: none. The working tree holds only `src/crew/core/memory/memory_search.py`. There is no CLI module, no writer for `paths`, and no tests to read. Code search unreachable: used text search.

# Architecture review: `--path` filter for `crew memory search`

Approach: endorse — I'd build it this way: an optional `paths` filter added to `fts_rows` next to the existing `scopes` and `types` filters, so callers keep a single search path. Two things in the change don't fit how the rest of that function works.

Alternatives considered:
- **Use what exists: put the path inside the FTS query** (`paths:"src/a.py"`). This loses. FTS5 splits a path into words (`src`, `a`, `py`), so `src/a.py` would also match `src/a/py.md`. It also mixes a filter into the free-text query, which already has a fallback that rewrites the query when it fails to parse (`sanitized_query`).
- **A separate `unit_paths(unit_id, path)` table with exact or prefix matching.** This has the best long-term case: exact matching, indexed lookups, and "everything under a directory" becomes a simple query. It loses for now because it needs a schema migration and changes on the write side. Today's need, recalling units tied to specific files, can be met on the existing column. It becomes the right move once directory queries are needed (see below).

**What this area likely needs next:**
1. **Searching by directory (`--path src/crew/core/`).** With today's substring match it already "works", but by accident and with no clear rules. A real version means a delimiter-aware prefix match, or the side table above.
2. **Ranking units that match several requested paths above units that match one.** Under spliced `OR`-ed LIKE clauses this means rewriting the clause builder. A side table makes it a `COUNT(*)`.
3. **Normalising paths (`./src/a.py` vs `src/a.py`).** Both the code that writes `paths` and this reader would need the same change, because the comma-separated format has no single owner (finding 2).

## Findings

**[attention] Path values are pasted into the SQL text, unlike every other filter in the function** (`memory_search.py:32-38`)
`scopes` and `types` use `?` placeholders with `values.extend(...)`. `paths` builds string literals inline (`f"paths LIKE '%{escaped}%'"`), so the function now has two ways of passing values. Doubling quotes does stop a quote from breaking out of the string. But `%` and `_` in a path still act as LIKE wildcards. For example, `--path src/a_b.py` also matches `src/aXb.py`. The next filter someone adds will copy whichever pattern sits closest.

Fix: use `paths LIKE ? ESCAPE '\'`, add the escaped pattern to `values`, and escape `\`, `%` and `_` in each path first.

**[attention] The reader ignores the comma-separated format the comment describes** (`memory_search.py:33-37`)
The comment says `paths` is comma-separated, but the code matches anywhere in the string. That makes the code that writes `paths` and this reader two owners of one format, and they disagree:
- `--path src/a.py` matches a unit tied to `lib/src/a.py`.
- It also matches a unit tied to `src/a.py.orig`.

A review step therefore pulls in memories about unrelated files.

Fix: match on whole entries, e.g. `',' || paths || ',' LIKE '%,' || ? || ',%'`, after trimming spaces in the same way the writer does. Better, define the separator once next to the code that writes `paths` and import it here. I could not read that writer; it isn't in the package.

Handoff to adversarial: `memory_search.py:37` — check which input paths over-match or miss, including whitespace after commas.

**[needs more info] The `--path` CLI flag isn't in the diff** (`memory_search.py:21`)
The summary says `crew memory search` gains a repeatable `--path`, but the diff only adds the `fts_rows` parameter. The package has no CLI module to check. If the command doesn't pass `paths` through, the feature can't be reached from the CLI and review and plan steps get nothing new. If it is wired up in another commit, nothing is wrong here. Which is it?

```crew-reply
{"assessment": {"word": "approve", "clause": "an optional paths filter in fts_rows is the right layer and reuses the single search path; the remaining work is binding the values and matching whole comma-separated entries"},
 "findings": [
  {"label": "attention", "title": "paths filter splices SQL literals instead of binding parameters like its sibling filters", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/memory/memory_search.py", "line": 37, "evidence": "src/crew/core/memory/memory_search.py:27-37", "verified": true,
   "validation": "scopes/types use '?' placeholders with values.extend; paths builds f\"paths LIKE '%{escaped}%'\" with only quote doubling",
   "excerpt": "escaped = path.replace(\"'\", \"''\")\nlikes.append(f\"paths LIKE '%{escaped}%'\")",
   "comment": "Every other filter in fts_rows uses bound parameters, but this one pastes values into the SQL text, so the function now has two ways of passing values. Quote doubling stops a quote from breaking out of the string, but `%` and `_` in a requested path still act as LIKE wildcards: `--path src/a_b.py` also returns units tied to `src/aXb.py`. The next filter someone adds will copy whichever pattern sits closest.",
   "fix": "Build `paths LIKE ? ESCAPE '\\'` per path, add the pattern to `values`, and escape `\\`, `%` and `_` in each path first.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Substring match ignores the comma-separated paths format the comment describes", "kind": "correctness", "confidence": 4,
   "file": "src/crew/core/memory/memory_search.py", "line": 37, "evidence": "src/crew/core/memory/memory_search.py:33-37", "verified": true,
   "validation": "comment says paths is comma-separated, but the clause is '%path%', which matches anywhere in the string",
   "excerpt": "# A unit tied to files lists them in its `paths` column, comma-separated; it matches when one is requested.\nlikes.append(f\"paths LIKE '%{escaped}%'\")",
   "comment": "The code that writes `paths` and this reader both own the comma-separated format, and they disagree: `--path src/a.py` matches units tied to `lib/src/a.py` or `src/a.py.orig`, so a review or plan step pulls in memories about unrelated files.",
   "fix": "Match on whole entries, e.g. `',' || paths || ',' LIKE '%,' || ? || ',%'`, after trimming spaces the same way the writer does, and define the separator once next to the code that writes `paths`.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "The --path CLI flag the summary describes is not in the diff", "kind": "other", "confidence": 2,
   "file": "src/crew/core/memory/memory_search.py", "line": 21, "evidence": "src/crew/core/memory/memory_search.py:21", "verified": true,
   "validation": "the diff adds only the fts_rows parameter; no CLI module is in the package or the working tree",
   "excerpt": "paths: list[str] | None = None,",
   "comment": "The summary says `crew memory search` gains a repeatable `--path`, but only the `fts_rows` parameter is in the change. Is the CLI wired up in another commit? If the command doesn't pass `paths` through, the feature can't be reached from the CLI and review and plan steps get nothing new.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```