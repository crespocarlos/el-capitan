Read beyond the package: none. A glob of the working directory shows only `src/crew/core/memory/memory_scopes.py`. There are no callers, tests, CLI wiring, schema, repository memory or guidance to read.

**Package note:** my persona says to read the repository memory and guidance, but the package contains none. Without them I can't check the change against the repo's written conventions.

**Skipped attack group:** Prompt text. The change contains no prompt files.

Approach: endorse — one read-only `GROUP BY` query in a small module is the right size for a scope-count command. The bugs are in how it reports states, not in the design.

### Findings

**[blocking] An existing but empty store is reported as missing (`memory_scopes.py:23`)**
`render` turns both `FileNotFoundError` and an empty result into `counts = {}`, then checks one condition: `if not counts: return [f"no memory store at {db}; run install.sh to create it"]`.
- **Scenario:** after a fresh install the store exists but holds no units, or every unit has been archived or superseded so none is `status = 'active'`. The query returns no rows, and the command says the store does not exist and tells the owner to run `install.sh`.
- **Why it matters:** this is the one situation the command exists to explain ("what recall can draw on" is nothing). The output tells the owner the wrong cause and sends them to reinstall, which can't fix it.
- **Fix:** keep the two states apart. Return the missing-store message only from the `except` branch. When the store exists with zero active units, print something like "memory store at {db} has no active units".

**[attention] A store without a `units` table, or with a different schema, crashes with a traceback (`memory_scopes.py:13`)**
Only `FileNotFoundError` is handled.
- **Scenario:** `db` exists but was created by an older version, is a zero-byte file, or isn't a crew store. `conn.execute(... FROM units WHERE status = 'active' ...)` raises `sqlite3.OperationalError: no such table: units` (or `no such column: status`), and the owner gets a raw traceback instead of a message saying what to do next.
- **Fix:** catch `sqlite3.DatabaseError` in `render` and report that the store at `{db}` is unreadable or has an unexpected schema.

**[needs more info] The command doesn't appear to be wired up or tested**
The summary says `crew memory scopes` prints these lines, but the diff only adds `render` and doesn't register a subcommand. There are also no tests, and none exist in the working tree.
- **Stakes:** if nothing calls `render`, the feature is never reachable. And with no test, the empty-store bug above went unnoticed. A test that creates a store with zero active units would have caught it.
- **Question:** is the CLI registration in another change?

**[needs more info] Does the schema allow `scope` to be NULL? (`memory_scopes.py:25`)**
- **Stakes:** if it can be NULL, a NULL row makes `max(len(scope) ...)` raise `TypeError`. With other scopes present, `sorted(counts.items())` fails comparing `None` with `str`. Either way the command crashes.

**[nit] The connection is never closed (`memory_scopes.py:12`)**
`with sqlite3.connect(db) as conn` only commits or rolls back the transaction; it doesn't close the connection. A short-lived CLI barely notices. But if `scope_counts` is reused in a long-running process, each call leaves a file handle open, and on some platforms an open handle blocks deleting or replacing the store file.
- **Fix:** wrap the connection in `contextlib.closing(...)`.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the command exists to show what recall can draw on, yet an existing store with zero active units is reported as a missing store with advice to rerun install.sh"},
 "findings": [
  {"label": "blocking", "title": "Existing store with no active units is reported as missing, advising install.sh", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 23, "evidence": "src/crew/core/memory/memory_scopes.py:19-24", "verified": true,
   "validation": "render maps FileNotFoundError to counts = {} and then treats any empty counts as a missing store",
   "excerpt": "    except FileNotFoundError:\n        counts = {}\n    if not counts:\n        return [f\"no memory store at {db}; run install.sh to create it\"]",
   "comment": "When the store file exists but holds no rows with status = 'active' (fresh install, or every unit archived), scope_counts returns {} and render prints \"no memory store at <db>; run install.sh to create it\". The owner is told the store does not exist and sent to reinstall, which cannot fix it, in the exact case the command exists to explain.",
   "fix": "Return the missing-store message only from the except branch; when the store exists with zero active units, print that it has no active units.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Store without a units table or with another schema crashes with a raw traceback", "kind": "reliability", "confidence": 3,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 13, "evidence": "src/crew/core/memory/memory_scopes.py:13-21", "verified": true,
   "validation": "only FileNotFoundError is caught; the SELECT can raise sqlite3.OperationalError",
   "excerpt": "        rows = conn.execute(\"SELECT scope, COUNT(*) FROM units WHERE status = 'active' GROUP BY scope\").fetchall()",
   "comment": "If the db path exists but is a zero-byte file, an older-schema store, or not a crew store, the query raises sqlite3.OperationalError (no such table: units / no such column: status), which render does not catch, so the owner gets a traceback instead of a message saying what to do.",
   "fix": "Catch sqlite3.DatabaseError in render and report the store as unreadable or of unexpected schema.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No CLI registration or test for `crew memory scopes` in the change", "kind": "testing", "confidence": 2,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 17, "evidence": "src/crew/core/memory/memory_scopes.py:17", "verified": true,
   "validation": "working tree contains only this file; no subcommand registration or test visible",
   "excerpt": "", "comment": "The summary says `crew memory scopes` prints these lines, but the diff adds only render() with no subcommand wiring and no tests. Is registration in another change? If nothing calls render the feature is unreachable, and a test with a zero-active-unit store would have caught the empty-vs-missing bug.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "NULL scope would crash width and sort", "kind": "correctness", "confidence": 2,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 25, "evidence": "src/crew/core/memory/memory_scopes.py:25-26", "verified": true,
   "validation": "len(scope) and sorted over keys assume every scope is a str; schema not in package",
   "excerpt": "", "comment": "Can units.scope be NULL? If so, a NULL row makes max(len(scope) ...) raise TypeError, and with other scopes sorted(counts.items()) fails comparing None with str, so the command crashes.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "sqlite3 connection context manager does not close the connection", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 12, "evidence": "src/crew/core/memory/memory_scopes.py:12", "verified": true,
   "validation": "`with sqlite3.connect(db) as conn` manages the transaction only",
   "excerpt": "", "comment": "The `with` block commits or rolls back but never closes the connection. A short-lived CLI barely notices, but if scope_counts is reused in a long-running process each call leaves a file handle open, which can block deleting or replacing the store on some platforms.",
   "fix": "Wrap the connection in contextlib.closing(...).", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```