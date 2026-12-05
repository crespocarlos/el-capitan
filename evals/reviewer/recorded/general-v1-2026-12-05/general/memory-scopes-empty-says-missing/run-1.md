Read beyond the package: none. A glob of the working directory found only `src/crew/core/memory/memory_scopes.py`. The package has no repository memory, no guidance, no CLI entry point and no tests, so I could not check repository conventions or how the command is wired.

Approach: endorse — one read-only GROUP BY over `units`, with a separate render step, is the right size for showing how many active units each scope holds. The bugs are in how it reports and handles states other than a healthy store.

**[blocking] An existing store with no active units is reported as a missing store** — `render`, line 23
`if not counts:` treats two different states the same way:
- the store file does not exist, so `FileNotFoundError` is caught and `counts = {}`;
- the store exists but `SELECT … WHERE status = 'active'` returns no rows.

Failure scenario: an owner on a fresh install, or one whose units are all archived or superseded, runs `crew memory scopes`. The command prints `no memory store at <db>; run install.sh to create it`. The store is there, so the operator re-runs the installer for nothing. The message also hides the real answer: recall has nothing active to draw on. This is the exact question the command exists to answer.
Fix: return the "no store" message only from the `except FileNotFoundError` branch. When `counts` is empty, print a separate line, e.g. `no active memory units in <db>`.

**[attention] A store file without a `units` table crashes the command with a traceback** — `scope_counts`, lines 10–13
The guard is `db.is_file()`. A zero-byte file passes it, and so does a database file that was created but never got its schema, for example after an interrupted install. sqlite opens either one as an empty database, then `conn.execute("SELECT scope, COUNT(*) FROM units …")` raises `sqlite3.OperationalError: no such table: units`. `render` only catches `FileNotFoundError`, so the operator gets a Python traceback instead of a message saying what to do next.
Fix: catch `sqlite3.OperationalError` / `sqlite3.DatabaseError` in `render` and print a line that names the file and says the store is not initialised or is unreadable.

**[attention] No test covers the empty or missing-store branches** — `render`, lines 19–24
The diff adds no tests. A test that runs `render` on a store with zero active rows would have caught the first finding right away. As it stands, nothing tells "missing" apart from "empty", and nothing checks the column alignment.
Fix: add tests for three cases:
- the file is absent;
- the store exists with only inactive units;
- the store has two scopes of different name lengths, and the output is aligned and sorted.

**[needs more info] Is `crew memory scopes` registered as a CLI command?**
The module only defines `render`. Nothing in the package adds the `scopes` subcommand or resolves the `db` path. If no other change registers it, the command the summary describes does not exist for users. Where is it wired, and which path does it pass as `db`?

Skipped attack groups: prompt text, because the change has no prompt files. Repository-convention checks, because the package has no guidance or memory.

```crew-reply
{"assessment": {"word": "approve", "clause": "a single read-only GROUP BY is the right mechanism for showing active units per scope; the empty-store message misreports and must be fixed, but within this approach"},
 "findings": [
  {"label": "blocking", "title": "Existing store with zero active units is reported as a missing store", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 23, "evidence": "src/crew/core/memory/memory_scopes.py:19-24", "verified": true,
   "validation": "render sets counts = {} on FileNotFoundError and also when the active-unit query returns no rows; both reach the same `if not counts` branch",
   "excerpt": "    except FileNotFoundError:\n        counts = {}\n    if not counts:\n        return [f\"no memory store at {db}; run install.sh to create it\"]",
   "comment": "On a fresh install, or when every unit is archived or superseded, the store exists but `WHERE status = 'active'` returns no rows. `crew memory scopes` then prints `no memory store at <db>; run install.sh to create it`. The operator re-runs the installer for nothing and never learns the actual answer: recall has no active units to draw on.",
   "fix": "Return the 'no memory store' line only from the FileNotFoundError branch; for an empty result, print a separate line such as 'no active memory units in <db>'.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Store file without a units table crashes with a traceback", "kind": "reliability", "confidence": 3,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 10, "evidence": "src/crew/core/memory/memory_scopes.py:10-13", "verified": true,
   "validation": "the only guard is db.is_file(); the query against `units` has no handling for sqlite3.OperationalError, and render catches only FileNotFoundError",
   "excerpt": "    if not db.is_file():\n        raise FileNotFoundError(db)\n    with sqlite3.connect(db) as conn:",
   "comment": "A zero-byte or schema-less store file, for example after an interrupted install, passes `is_file()`. sqlite opens it as an empty database, the SELECT raises `sqlite3.OperationalError: no such table: units`, and `crew memory scopes` exits with a Python traceback instead of saying that the store is uninitialised and what to do.",
   "fix": "Catch sqlite3.DatabaseError in render and print a line that names the file and says it is not an initialised memory store.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the missing, empty or populated render paths", "kind": "testing", "confidence": 4,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 17, "evidence": "src/crew/core/memory/memory_scopes.py:17-26", "verified": true,
   "validation": "the diff adds only this module; the working directory contains no test file",
   "excerpt": "def render(db: Path) -> list[str]:",
   "comment": "Nothing tests render, so the conflation of missing and empty stores (the blocking finding) went unnoticed, and a broken implementation that, for example, counted inactive units or dropped the sort would also pass.",
   "fix": "Add tests for three cases: an absent file, a store with only inactive units, and two scopes of different name lengths, asserting the message, the counts and the alignment.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Where is `crew memory scopes` registered as a command?", "kind": "other", "confidence": 2,
   "file": "src/crew/core/memory/memory_scopes.py", "line": 1, "evidence": "src/crew/core/memory/memory_scopes.py:1", "verified": true,
   "validation": "the module defines render but the package contains no CLI registration or db-path resolution",
   "excerpt": "\"\"\"`crew memory scopes`: how many active units each scope holds, so the owner sees what recall can draw on.\"\"\"",
   "comment": "Which change registers the `scopes` subcommand and picks the `db` path? If none does, the command the summary describes is unreachable for users. If it passes a different path from the one recall uses, the counts describe the wrong store.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```