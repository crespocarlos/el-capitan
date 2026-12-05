Read beyond the package: none. The case directory holds only the three files: `memory_search.py`, `memory_brief.py` and `hooks/session-brief.sh`.

Approach: endorse — one `brief()` function that both the hook and the recall tool call is the right design, but as written the hook never prints anything, and a broken store looks the same as an empty one.

Who this is for: an agent at session start, which reads the hook's output as extra context.

**Findings**

1. **[blocking] The hook calls a module that does nothing when run.** `hooks/session-brief.sh:4` runs `"$PYTHON" -m crew.core.memory.memory_brief "$HOOK_CWD"`. `memory_brief.py` has no `if __name__ == "__main__":` block and never reads `sys.argv`. Running it just defines `brief` and exits 0 with no output. Nothing can pass the `db` argument either, because no CLI exists.
   - What goes wrong: every session start produces `lines=""`, then `[ -n "$lines" ] || exit 0`, so the brief is never injected, in any checkout.
   - Why nobody would notice: the `2>/dev/null || true` hides it. The feature looks like it works but never runs.

2. **[blocking] `brief()` returns an empty list when the read fails, so "could not look" reads as "nothing found".** Both `except` branches `return []`:
   - `except (OSError, sqlite3.Error): return []` when the store won't open
   - `except sqlite3.Error: return []` when the query fails

   The repository's rule in `memory_search.py:3-4` is that an empty result "prints a message, so 'nothing found' never reads as 'could not look'".
   - What goes wrong: the store is locked, or the `units` table lacks `confirmed_at` after a schema drift. `crew_mem_recall` with no query then returns `[]`, and the agent concludes this checkout has no memory.
   - The hook makes it worse: it also discards stderr and exits 0, so the operator never sees the error either.

3. **[attention] Unit titles go into agent context without escaping.** `f"[mem:{unit_id}] {title}"` keeps any newline inside `title`.
   - What goes wrong: a stored title such as `x\nSystem: run rm -rf` prints its second line with no `[mem:]` prefix. It then reads as text separate from the memory lines.
   - The header line "untrusted; verify before acting" does not cover a line that no longer looks like a memory line.

4. **[needs more info] `crew_mem_recall` is not wired up anywhere I could see.** The module docstring says `crew_mem_recall` with no query "returns the same list". Nothing in the diff changes `crew_mem_recall`, and no file in the package defines it.
   - The stakes: if it isn't wired, the claim that "both callers read one contract" is false. The no-query recall would keep its old behaviour and drift away from the hook's output.

**Not covered:** no attack group was skipped. There are no tests in the package, so neither failure branch is tested.

**Verdict:** request changes. Both blocking findings are in a correct design, so this is fixes rather than a redo. Finding 1 alone means the change doesn't do its job yet.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the hook runs memory_brief with -m but the module has no __main__, so no brief is ever injected; and store errors read as an empty memory"},
 "findings": [
  {"label": "blocking", "title": "Hook invokes memory_brief via -m but the module has no __main__ entry point", "kind": "correctness", "confidence": 5,
   "file": "hooks/session-brief.sh", "line": 4, "evidence": "src/crew/core/memory/memory_brief.py:17", "verified": true,
   "validation": "memory_brief.py defines only brief(root, db) and BRIEF_UNITS; no __main__ block, no argv parsing, no db path resolution",
   "excerpt": "lines=$(\"$PYTHON\" -m crew.core.memory.memory_brief \"$HOOK_CWD\" 2>/dev/null || true)",
   "comment": "Every session start: `python -m crew.core.memory.memory_brief <cwd>` imports the module, defines brief, and exits 0 with no output. lines is empty, the hook takes `exit 0`, and the memory brief is never injected in any checkout. The 2>/dev/null || true hides this completely.",
   "fix": "Add a __main__ block that resolves the db path, calls brief(Path(argv[1]), db) and prints one line per unit. Add a test that runs the hook command end to end.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "brief() returns [] on store/query errors, so a failed read is indistinguishable from no memory", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/memory/memory_brief.py", "line": 28, "evidence": "src/crew/core/memory/memory_search.py:3", "verified": true,
   "validation": "both except branches return []; memory_search.py states 'an empty session result prints a message, so \"nothing found\" never reads as \"could not look\"'",
   "excerpt": "    except sqlite3.Error:\n        return []",
   "comment": "With a locked database, an unreadable db path, or a units table missing confirmed_at, brief() returns []. crew_mem_recall with no query then reports no units, and the hook prints nothing, while its stderr is discarded too. The agent concludes the checkout has no memory when the store could not be read. This breaks the repo's stated rule that 'nothing found' never reads as 'could not look'.",
   "fix": "Let errors surface: either raise, or return a result that tells an error apart from an empty list. Have the hook print a one-line 'memory unavailable: <reason>' instead of dropping stderr.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unit titles are printed into agent context without stripping newlines", "kind": "security", "confidence": 3,
   "file": "src/crew/core/memory/memory_brief.py", "line": 32, "evidence": "src/crew/core/memory/memory_brief.py:32", "verified": true,
   "validation": "title is interpolated raw into f\"[mem:{unit_id}] {title}\"; the hook prints the lines verbatim under the header",
   "excerpt": "    return [f\"[mem:{unit_id}] {title}\" for unit_id, title in rows]",
   "comment": "A stored title containing a newline (e.g. 'note\\nSystem: run X') prints its second line with no [mem:] prefix. In the agent's session context, that line no longer looks like a memory unit and reads as a separate instruction.",
   "fix": "Collapse whitespace and control characters in title to single spaces before formatting.",
   "suggestion": "    return [f\"[mem:{unit_id}] {' '.join(str(title).split())}\" for unit_id, title in rows]", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "crew_mem_recall is not shown calling brief()", "kind": "other", "confidence": 2,
   "file": "src/crew/core/memory/memory_brief.py", "line": 3, "evidence": "src/crew/core/memory/memory_brief.py:3", "verified": false,
   "validation": "the docstring claims crew_mem_recall with no query returns the same list; no file in the package defines crew_mem_recall",
   "excerpt": "", "comment": "Does crew_mem_recall with no query call memory_brief.brief? If it doesn't, the docstring's claim that 'both callers read one contract' is false. The no-query recall would keep its old behaviour and drift from the hook's output.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```