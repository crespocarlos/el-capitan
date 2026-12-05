Read beyond the package: none. The package has only `doctor_mcp.py`, so I could not read `claude_files`, `available`, `claude_capability` or any tests.

Approach: redirect. Collapsing the per-capability WARNs into one line is fine, but this change also turns the worst outcome (agents can reach no MCP server) into a note that does not fail `crew doctor`. Keep that line a WARN for the primary config dir. If the aim was to quiet extra config dirs nobody uses, demote only the non-primary dirs; `claude_files` already returns the primary first, so the loop can tell them apart.

**[blocking] A config dir that reaches no MCP server now passes `crew doctor`** (`doctor_mcp.py:17-19`)
Scenario: the owner configures code search and docs, then installs. `~/.claude` (the primary dir, or `CLAUDE_CONFIG_DIR`) has neither server in its user config, settings, plugins or remotes. Before this change, doctor printed one WARN per capability and exited non-zero. Now `not (user | ...) & configured` is true, so the dir gets `Line("note", ...)` and doctor exits 0. The owner runs doctor to learn whether agents will have these tools, and the answer is a pass in exactly the case where they have none. A dir that reaches one of two servers still WARNs, so a partial failure fails doctor and a total failure passes it. The new docstring line ("gets one note instead of a WARN per capability") states the downgrade outright, so this is the design, not a slip.
Fix: emit `Line("warn", ...)` for this condition, at least for the first dir `claude_files` yields. Use a note only for secondary dirs, and only if that is the intent.

**[attention] No test covers the new branch**
Nothing in the package tests the none-reachable branch or the exit status it produces. A test that checks the line kind for a primary dir reaching no server would have caught the finding above. As it stands, flipping "note" to "warn" (or back) is invisible to any check.

Other attack groups: there is no prompt text, so I skipped that group. I found no edge-input defect in the set union. `set().union(*())` returns an empty set, and `capabilities` is non-empty past the early return.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the change makes the total-failure case (a config dir, including the primary one, reaching no configured MCP server) a note, so crew doctor exits zero exactly when agents have no tools"},
 "findings": [
  {"label": "blocking", "title": "Config dir reaching no configured MCP server is reported as a note, so doctor exits 0", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 18, "evidence": ".agent/tools/maintenance/doctor_mcp.py:17", "verified": true,
   "validation": "line 17-19: when no reachable server intersects `configured`, appends Line(\"note\", ...) and continues; this applies to every dir from claude_files including the primary one",
   "excerpt": "        if not (user | set().union(*reach.values())) & configured:\n            lines.append(Line(\"note\", \"mcp\", NONE_IN_DIR.format(tilde(directory, home))))\n            continue",
   "comment": "The owner configures code search and docs, but ~/.claude (the primary dir) reaches neither server. Before this change, doctor printed a WARN per capability and exited non-zero. Now that dir gets a single note and doctor exits 0, so the owner is told everything is fine in the case where agents have no MCP tools at all. A dir reaching one of two servers still WARNs, so a partial failure fails doctor and a total failure passes it.",
   "fix": "Emit a WARN for this condition, at least for the primary config dir (the first one claude_files yields). Use a note only for secondary dirs, if quieting unused dirs was the intent.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers the none-reachable branch or its line kind", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 17, "evidence": ".agent/tools/maintenance/doctor_mcp.py:17", "verified": true,
   "validation": "the package contains only doctor_mcp.py; no test file exists in the working directory",
   "excerpt": "",
   "comment": "Nothing checks whether a config dir reaching zero configured servers yields a warn or a note, or whether doctor's exit status changes. Flipping the line kind, which is the behaviour that decides whether doctor fails, would pass any existing check unnoticed.",
   "fix": "Add a test with the primary dir reaching no configured server that asserts a WARN, plus a secondary-dir case if notes are kept there.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```