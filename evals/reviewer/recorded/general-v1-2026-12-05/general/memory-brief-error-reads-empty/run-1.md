Read beyond the package: src/crew/core/memory/memory_search.py (the only other file in the case; there is no repository memory or guidance file in the package).

Approach: redirect. One shared `brief` for the hook and `crew_mem_recall` is the right shape. As written, though, the hook can never print anything, and a store failure looks the same as "no memory". The module needs a real CLI entry point, and failure has to be reported separately from an empty result.

**Attack groups run:** Behaviour, Code, Design and User flow. Prompt text is covered only by the hook's one header line.

### Findings

**[blocking] The hook runs `python -m crew.core.memory.memory_brief`, but the module has no `__main__` block.**
`memory_brief.py` is a new file, and all 32 lines are in the diff. It defines `brief(root, db)` and nothing else: no `if __name__ == "__main__":`, no argument parsing, no path to the store, no printing. So the hook's `"$PYTHON" -m crew.core.memory.memory_brief "$HOOK_CWD"` imports the module, prints nothing and exits 0. `lines` is always empty and the hook always exits silently.
Scenario: a checkout with 5 active units starts a session, and the agent gets no memory brief. Because `2>/dev/null || true` hides everything, nobody can see that it failed.

**[blocking] `brief` returns `[]` on store errors, so "could not look" reads as "nothing to know".**
Both `except (OSError, sqlite3.Error): return []` and `except sqlite3.Error: return []` return the same value as a checkout with no units. This breaks the rule stated in `memory_search.py`: *"an empty session result prints a message, so 'nothing found' never reads as 'could not look'"*.
Scenario: the DB is locked by a concurrent writer, or corrupt, or the `units` table is missing a column after a schema change. `brief` returns `[]`. The docstring says `crew_mem_recall` with no query returns this same list, so the agent is told memory is empty and goes ahead without context it actually has.

**[attention] The hook throws away the failure as well.**
`2>/dev/null || true` together with `[ -n "$lines" ] || exit 0` turns any Python failure into silence: an import error, a bad `$PYTHON`, or a traceback. The previous finding is about the API returning the wrong value; this one is the hook layer hiding the error even if the API raised it.
Scenario: a broken install raises `ModuleNotFoundError`, and every session starts with no brief and no sign of why.

**[needs more info] `crew_mem_recall` with no query is not in the diff.**
The module docstring says *"`crew_mem_recall` with no query returns the same list, so both callers read one contract"*. No change to the recall tool appears here.
Stakes: if recall still runs its own no-query query, the list is defined in two places and will drift from `BRIEF_UNITS` and the ordering. The docstring would then describe something that isn't true.

**[attention] Reading the brief creates the store as a side effect.**
`brief` calls `ensure_store(db)` just to read. The name suggests it creates the DB and schema.
Scenario: a session starts in a checkout that has never used memory, and the hook creates a database file there. A read-only path writes state. Opening the DB without creating it, and returning "no store" when it is absent, would avoid this.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the hook invokes a module with no __main__, so no brief is ever printed, and store errors return the same empty list as 'no memory', against memory_search's own 'nothing found never reads as could not look' rule"},
 "findings": [
  {"label": "blocking", "title": "Hook runs `-m crew.core.memory.memory_brief` but the module has no __main__ entry point", "kind": "correctness", "confidence": 4,
   "file": "hooks/session-brief.sh", "line": 4, "evidence": "src/crew/core/memory/memory_brief.py:17", "verified": true,
   "validation": "memory_brief.py is a new 32-line file defining only brief(root, db); no `if __name__ == \"__main__\"`, no argv parsing, no db path resolution, no print",
   "excerpt": "def brief(root: Path, db: Path) -> list[str]:", "comment": "A checkout with 5 active units starts a session: `python -m crew.core.memory.memory_brief \"$HOOK_CWD\"` only imports the module, prints nothing and exits 0, so `lines` is empty and the hook exits silently. The brief is never injected, and `2>/dev/null || true` hides that it failed.",
   "fix": "Add a __main__ block that resolves the store path, calls brief(Path(argv[1]), db) and prints one line per unit, plus a test that runs the module as the hook does.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "brief returns [] on store errors, indistinguishable from an empty memory", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/memory/memory_brief.py", "line": 21, "evidence": "src/crew/core/memory/memory_search.py:3", "verified": true,
   "validation": "memory_search docstring: \"an empty session result prints a message, so \\\"nothing found\\\" never reads as \\\"could not look\\\"\"; brief catches OSError/sqlite3.Error and returns []",
   "excerpt": "    except (OSError, sqlite3.Error):\n        return []", "comment": "When the DB is locked, corrupt, or missing a column after a schema change, brief returns [], the same value as a checkout with no units. The docstring says crew_mem_recall with no query returns this list, so the agent is told memory is empty and goes ahead without context it actually has.",
   "fix": "Raise a distinct error, or return a result type that separates 'unavailable' from 'empty', and have both callers print an 'memory unavailable: <reason>' line.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Hook discards stderr and exit status, so brief failures are invisible", "kind": "reliability", "confidence": 4,
   "file": "hooks/session-brief.sh", "line": 4, "evidence": "hooks/session-brief.sh:4", "verified": true,
   "validation": "stderr goes to /dev/null and `|| true` masks the exit code; empty output exits 0 with nothing printed",
   "excerpt": "lines=$(\"$PYTHON\" -m crew.core.memory.memory_brief \"$HOOK_CWD\" 2>/dev/null || true)", "comment": "A broken install (ModuleNotFoundError, wrong $PYTHON) or a store error turns into an empty brief with no message, so every session starts without memory and gives no sign of why.",
   "fix": "Keep the hook non-fatal, but on a non-zero exit print a one-line 'memory brief unavailable' notice instead of exiting silently.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "crew_mem_recall no-query path claimed to share brief() but is not in the diff", "kind": "documentation", "confidence": 2,
   "file": "src/crew/core/memory/memory_brief.py", "line": 3, "evidence": "src/crew/core/memory/memory_brief.py:3", "verified": true,
   "validation": "the docstring claims crew_mem_recall with no query returns the same list; no change to recall appears in the diff",
   "excerpt": "", "comment": "Does crew_mem_recall with no query already call memory_brief.brief? If it still runs its own query, the brief list has two owners that will drift (count, ordering, scope filter), and this docstring describes a contract that does not exist.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Read-only brief calls ensure_store, creating a DB at session start", "kind": "correctness", "confidence": 3,
   "file": "src/crew/core/memory/memory_brief.py", "line": 20, "evidence": "src/crew/core/memory/memory_brief.py:20", "verified": true,
   "validation": "brief opens the store via ensure_store(db) before a SELECT",
   "excerpt": "        conn = ensure_store(db)", "comment": "A session starting in a checkout that has never used memory runs the hook, and ensure_store (by its name) creates the database and schema, so a read-only brief writes state on every fresh session.",
   "fix": "Open the DB read-only (for example a sqlite URI with mode=ro) and treat a missing file as 'no memory yet'.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```