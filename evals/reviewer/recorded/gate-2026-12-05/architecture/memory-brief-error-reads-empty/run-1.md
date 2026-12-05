Read beyond the package: src/crew/core/memory/memory_search.py; searched the case tree for `crew_mem_recall`, `__main__` and callers of `brief(`
code search unreachable: used text search

# Architecture review: memory brief for session start and no-query recall

The design is sound: one `brief` function in the memory package, shared by the session-start hook and by `crew_mem_recall` with no query. Two contract problems need fixing before it ships. The hook cannot reach the function, and a store error comes back looking the same as an empty memory.

**Approach: endorse.** One function behind both the hook and recall is the right shape, because it gives a single owner for what the brief contains. The two blocking findings are defects inside that approach, not reasons to change it.

**Alternatives considered:**
- **Use what exists:** have the hook call the existing recall path with an empty query. This loses because recall's search is built around a query and ranking. With no query there is nothing to rank, so the "most recently confirmed" ordering would still need new code somewhere. A small dedicated function is cheaper.
- **Let the hook query SQLite itself.** It is less code in one sense, but the brief's contents would then live in two places: the shell script and the recall tool. They would drift apart the first time scope rules change. The shared function avoids that, which is the design's main strength.

**Next changes, priced:**
- **Ranking the brief by relevance or use count instead of recency.** This touches one SQL statement, and both callers pick it up for free.
- **Adding a scope** (for example, a per-branch scope). Under this design that means changing the query here and the scope filter in `memory_search.py`. That scope rule has two owners today, and a shared scope-predicate helper would make the change cheap.
- **Telling "unavailable" apart from "empty"** (finding 2). Each caller has to change once if the return type changes. Doing it now, while there are only two callers, costs less than doing it later.

## Findings

**1. [blocking] The hook can never print the brief.**
- `hooks/session-brief.sh:4` runs `"$PYTHON" -m crew.core.memory.memory_brief "$HOOK_CWD"`.
- `memory_brief.py` has no `if __name__ == "__main__"` block. The search found no `__main__` anywhere in the tree.
- `brief` also takes a `db` argument, and the hook doesn't pass one.

So running the module just imports it and exits 0 with no output. `lines` is empty, and the hook exits 0 at line 5 on every session start. The `2>/dev/null || true` hides any error, so nothing would ever reveal that the feature is dead.

Fix: add a `__main__` block that works out the store path the same way the other memory commands do. It should call `brief(Path(argv[1]), db)` and print one line per unit.

**2. [blocking] A store error reads as "no memory", against the sibling's stated contract.**
- The docstring of `memory_search.py` (lines 3–4) promises that an empty result prints a message, "so 'nothing found' never reads as 'could not look'".
- `brief` returns `[]` both when the store can't be opened (`except (OSError, sqlite3.Error): return []`) and when the query fails.
- The hook then also drops stderr and the exit code.

Concretely, a locked or corrupt `memory.db` gives `crew_mem_recall` with no query an empty list, with no message. The agent concludes this checkout has no memory, which is the exact confusion the sibling module was written to prevent. Recall is the consumer that breaks.

Fix: let `brief` raise, or return a result that marks the store as unavailable. The recall tool should then report "memory unavailable". The hook may stay quiet, but should log the failure to stderr or a log file rather than `/dev/null`.

**3. [needs more info] The `crew_mem_recall` change isn't in the package.**
The module docstring says recall with no query "returns the same list". No file calls `brief(` or names `crew_mem_recall` apart from that docstring. If recall isn't actually wired to `brief`, the recall tool is still a second owner of what the brief contains, and the two will drift. The stakes: is the recall change in another commit? If not, finding 2's consumer doesn't exist yet and this PR adds an unfulfilled contract.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the shared-entry-point design is right, but the hook can never invoke brief (no __main__, no db argument) and store errors are indistinguishable from an empty memory, against the sibling recall contract"},
 "findings": [
  {"label": "blocking", "title": "Hook runs memory_brief with -m but the module has no __main__ and brief needs a db argument; the brief never prints", "kind": "correctness", "confidence": 5,
   "file": "hooks/session-brief.sh", "line": 4, "evidence": "src/crew/core/memory/memory_brief.py:17", "verified": true,
   "validation": "memory_brief.py defines only brief(root, db) and has no __main__ block; grep for __main__ across the tree found none",
   "excerpt": "def brief(root: Path, db: Path) -> list[str]:",
   "comment": "On every session start the hook runs `python -m crew.core.memory.memory_brief \"$HOOK_CWD\"`. The module only defines `brief`, so running it imports it and exits 0 with no output. `lines` is empty, and the hook exits 0 at line 5. The `2>/dev/null || true` hides any error, so the brief silently never shows up.",
   "fix": "Add a __main__ block that works out the store path like the other memory commands, calls brief(Path(sys.argv[1]), db) and prints one line per unit.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "brief returns [] on store errors, so 'could not look' reads as 'nothing found', against memory_search's contract", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/memory/memory_brief.py", "line": 21, "evidence": "src/crew/core/memory/memory_search.py:3", "verified": true,
   "validation": "memory_search.py docstring: 'an empty session result prints a message, so \"nothing found\" never reads as \"could not look\"'; brief catches OSError/sqlite3.Error and returns []",
   "excerpt": "    except (OSError, sqlite3.Error):\n        return []",
   "comment": "With a locked or corrupt memory.db, ensure_store raises and brief returns []. crew_mem_recall with no query then returns an empty list with no message, and the agent concludes the checkout has no memory. That is the exact confusion memory_search.py was written to prevent. The hook adds another layer of silence with 2>/dev/null || true.",
   "fix": "Let brief raise, or return a result that marks the store as unavailable. Have recall report 'memory unavailable', and have the hook log the failure instead of discarding stderr.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "crew_mem_recall wiring to brief is claimed but not in the package", "kind": "other", "confidence": 3,
   "file": "src/crew/core/memory/memory_brief.py", "line": 3, "evidence": "src/crew/core/memory/memory_brief.py:3", "verified": true,
   "validation": "Grep for crew_mem_recall and brief( finds only the docstring and the definition",
   "excerpt": "", "comment": "The docstring says crew_mem_recall with no query returns the same list, but no caller of brief exists except the hook. Is the recall change in another commit? If not, recall still owns its own idea of what the brief contains, and the 'one contract' claim does not hold yet.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```