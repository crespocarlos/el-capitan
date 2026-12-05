Read beyond the package: none (the only unchanged file, `memory_search.py`, is in the working directory; I also grepped the case files for `__main__` and `crew_mem_recall`).

Approach: endorse — having one `brief()` function that both the session-start hook and `crew_mem_recall` call is the right design. The bugs are in how it reports failure and how the hook calls it, not in the idea.

**Verdict: request changes.** The hook can never print anything, and a store failure looks exactly like an empty memory.

Attack groups: I ran behaviour, code, design and user flow. I skipped prompt text, because the only prompt-like surface is the one-line header, and the title-injection risk is covered below.

### [blocking] The hook runs a module that has no entry point, so the brief is never printed
`hooks/session-brief.sh:4` runs `"$PYTHON" -m crew.core.memory.memory_brief "$HOOK_CWD"`. But `memory_brief.py` has no `if __name__ == "__main__":` block; searching the case files for `__main__` finds nothing. Running the module only imports it and defines `brief`, then exits 0 with no output. The hook then sees an empty `$lines`, hits `[ -n "$lines" ] || exit 0`, and exits. So every session starts without a brief, whatever the store holds. There is also no way to pass the `db` argument `brief()` needs, so a `__main__` block has to work out the store path itself. The `2>/dev/null || true` also hides this, which is why it would go unnoticed.

### [blocking] A store error returns `[]`, the same answer as "no memories"
`brief()` returns `[]` from both `except (OSError, sqlite3.Error)` blocks. Example: the DB is locked, corrupt, or behind a failed migration. The session-start hook stays silent, and `crew_mem_recall` with no query gives the agent an empty list, which it reasonably reads as "this checkout has no memory". That breaks the rule `memory_search.py` states: *"so 'nothing found' never reads as 'could not look'."* The two callers are meant to share this contract, so the failure needs to be visible in the return value: raise, or return a result that marks the error.

### [attention] The hook hides every failure from the operator
`2>/dev/null || true` together with `exit 0` on empty output means three different cases look identical: a crash (traceback, missing `$PYTHON`, import error), a store error, and a genuinely empty memory. All end in silence, and nothing is logged anywhere. When an operator asks "why didn't I get a brief?", the hook leaves no trace to follow. Keeping it non-fatal is right, but stderr should go to a log, or the hook should print a one-line "memory unavailable" notice.

### [attention] A title with a newline breaks the one-line contract and lands in context unframed
`f"[mem:{unit_id}] {title}"` interpolates the stored title as-is. Titles are written by agents, so a newline in one is plausible. If a title contains `"\n"`, the hook prints the extra text as its own line after the header. That line looks like a separate unit with no `[mem:…]` prefix, so untrusted text reaches the session context without the label that marks it. Collapse whitespace or newlines in `title` before formatting.

### [attention] No tests cover the new entry point
The diff adds no tests. A test that runs the hook against a populated store would have caught the missing `__main__` block. Another would check that a locked or corrupt store does not produce the same result as an empty one. Neither exists.

### [needs more info] The `crew_mem_recall` wiring is not in the diff
The summary and docstring say that `crew_mem_recall` with no query returns the same list, but no caller in the package calls `brief`. If recall is not actually changed, the "one contract for both callers" claim is false and the two will drift apart. Where is the recall change?

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the hook runs a module with no __main__ so it never prints, and store errors are reported as an empty memory, contradicting the 'nothing found never reads as could not look' rule"},
 "findings": [
 {"label": "blocking", "title": "Hook invokes memory_brief with -m but the module has no __main__, so it always prints nothing", "kind": "correctness", "confidence": 5,
  "file": "hooks/session-brief.sh", "line": 4, "evidence": "src/crew/core/memory/memory_brief.py:17", "verified": true,
  "validation": "memory_brief.py (32 lines) defines only brief(); grep for __main__ across case files finds nothing", "excerpt": "lines=$(\"$PYTHON\" -m crew.core.memory.memory_brief \"$HOOK_CWD\" 2>/dev/null || true)",
  "comment": "`python -m crew.core.memory.memory_brief <cwd>` imports the module, defines brief(), and exits 0 with no output. $lines is empty, the hook takes `exit 0`, and no session ever gets a brief, whatever the store holds. The `2>/dev/null || true` also hides it.",
  "fix": "Add a __main__ block that resolves the store path, calls brief(Path(argv[1]), db) and prints one line per unit; add a test that runs the hook against a populated store.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "blocking", "title": "brief() returns [] on store errors, indistinguishable from an empty memory", "kind": "reliability", "confidence": 4,
  "file": "src/crew/core/memory/memory_brief.py", "line": 21, "evidence": "src/crew/core/memory/memory_search.py:3", "verified": true,
  "validation": "both except branches return []; memory_search states 'nothing found never reads as could not look'", "excerpt": "    except (OSError, sqlite3.Error):\n        return []",
  "comment": "With a locked, corrupt or unmigrated DB, brief() returns []. crew_mem_recall with no query gives the agent an empty list and the hook stays silent, so both read as 'this checkout has no memory'. This breaks the rule memory_search.py states: 'nothing found' never reads as 'could not look'.",
  "fix": "Let the error propagate or return a result that marks the failure, and have each caller report 'memory unavailable' distinctly.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "Hook discards stderr and exit status, so every failure is silent", "kind": "reliability", "confidence": 4,
  "file": "hooks/session-brief.sh", "line": 4, "evidence": "hooks/session-brief.sh:4", "verified": true,
  "validation": "2>/dev/null || true followed by exit 0 on empty output", "excerpt": "",
  "comment": "A traceback, a missing $PYTHON, an import error and an empty store all end in silence, and nothing is logged. An operator asking why no brief appeared has nothing to follow.",
  "fix": "Keep the hook non-fatal, but send stderr to a log or print a one-line 'memory unavailable' notice when the command fails.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "Unsanitised title can break the one-line format and inject unlabelled lines", "kind": "security", "confidence": 3,
  "file": "src/crew/core/memory/memory_brief.py", "line": 32, "evidence": "src/crew/core/memory/memory_brief.py:32", "verified": true,
  "validation": "title interpolated verbatim into the output line", "excerpt": "",
  "comment": "A unit title containing a newline prints as extra lines under the 'Memory for this checkout' header. Those lines have no [mem:id] prefix and look like separate content, so agent-written text enters session context without the label that marks it.",
  "fix": "Collapse whitespace/newlines in title (e.g. ' '.join(title.split())) before formatting.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "No tests for brief() or the hook", "kind": "testing", "confidence": 4,
  "file": "src/crew/core/memory/memory_brief.py", "line": 17, "evidence": "src/crew/core/memory/memory_brief.py:17", "verified": true,
  "validation": "the diff adds no test file", "excerpt": "",
  "comment": "Nothing runs the hook end to end, so the missing __main__ shipped. Nothing checks that a store error stays distinguishable from an empty store.",
  "fix": "Add one test that runs the hook against a populated store and one for a failing store.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "needs more info", "title": "crew_mem_recall wiring to brief() is not in the diff", "kind": "other", "confidence": 2,
  "file": "src/crew/core/memory/memory_brief.py", "line": 3, "evidence": "src/crew/core/memory/memory_brief.py:3", "verified": true,
  "validation": "grep finds crew_mem_recall only in this docstring", "excerpt": "",
  "comment": "The docstring says crew_mem_recall with no query returns the same list, but no caller of brief() appears in the change. If recall was not updated, the 'one contract for both callers' claim is false and the two will drift. Where is the recall change?",
  "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```