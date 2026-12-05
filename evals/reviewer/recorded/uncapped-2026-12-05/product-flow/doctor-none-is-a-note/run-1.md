I read beyond the package: nothing. The working directory holds only the changed file, so I couldn't read `claude_files`, `available` or `claude_capability`. My findings rely on the behaviour the package describes for them.

**The person affected:** the owner, who runs `crew doctor` after install to find out whether agents will have code search and docs. The exit code is their signal: WARN means non-zero, a note means 0.

Assessment: as built, this doesn't solve the problem. It's reasonable to quiet a secondary config dir that nobody has set up. But the new branch also applies to the primary config dir. If the owner's main config dir reaches none of the configured servers, agents get no code search and no docs, and `crew doctor` now reports that as a note and exits 0.

Criteria: 0 satisfied, 0 partially satisfied, 1 contradicted, 0 unverified. The criterion is that doctor tells the owner whether agents will have the configured MCP tools. When no server is reachable at all, that fails.

1. **[blocking] A primary config dir with no reachable server now passes.** `doctor_mcp.py:17-19` turns "none reachable" into `Line("note", ...)` and `continue`s for every directory that `claude_files` yields, including the first one (`~/.claude` or `CLAUDE_CONFIG_DIR`). Scenario: the owner configures code search and docs, but neither server is set up in `~/.claude`. Before this change, doctor printed two WARN lines and exited non-zero. Now it prints one note and exits 0, so a script or the owner reads "healthy" while agents have neither tool. Fix: only downgrade to a note for directories after the first (`enumerate(claude_files(...))`, index > 0). For the primary dir, keep the per-capability WARNs or emit the single combined line as a WARN.

2. **[attention] The note drops what's missing and what to do next.** `NONE_IN_DIR` says only "no configured MCP server is reachable from this config dir". The per-capability lines it replaces named each capability and its servers (`{label} ({names})`). Scenario: the owner sees the note for a secondary dir they do use. They can't tell which servers to add, and nothing tells them how. Fix: list the configured server names in the line and point to the setup how-to (`MCP_HOWTO`) or the config file to edit.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the none-reachable downgrade also covers the primary config dir, so the worst case (agents get no code search or docs) becomes a note and doctor exits 0"},
 "findings": [
  {"label": "blocking", "title": "Primary config dir reaching no MCP server is downgraded to a note, so doctor exits 0", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 17, "evidence": ".agent/tools/maintenance/doctor_mcp.py:17", "verified": true,
   "validation": "the branch applies to every directory from claude_files, with no check for the primary dir; it appends a note and continues, skipping the WARN-producing claude_capability lines",
   "excerpt": "        if not (user | set().union(*reach.values())) & configured:\n            lines.append(Line(\"note\", \"mcp\", NONE_IN_DIR.format(tilde(directory, home))))\n            continue",
   "comment": "The owner configures code search and docs, but neither server is reachable from ~/.claude (the primary dir). Before this change doctor printed two WARN lines and exited non-zero. Now it prints one note and exits 0, so the owner or a script sees a pass while agents will have neither tool. That is the exact case doctor exists to catch.",
   "fix": "Apply the note only to config dirs after the first one claude_files yields. For the primary dir, keep the per-capability WARNs or make the single combined line a WARN.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The none-reachable note drops which servers are missing and gives no next step", "kind": "other", "confidence": 3,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 1, "evidence": ".agent/tools/maintenance/doctor_mcp.py:1", "verified": true,
   "validation": "NONE_IN_DIR names only the directory; the per-capability lines it replaces named each capability and its server names",
   "excerpt": "NONE_IN_DIR = \"Claude Code {}: no configured MCP server is reachable from this config dir\"",
   "comment": "An owner who does use a secondary config dir sees this note and can't tell which servers to add there or how. The replaced lines at least named each capability and its servers.",
   "fix": "Include the sorted configured server names in the message and point to MCP_HOWTO or the config file to edit.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```