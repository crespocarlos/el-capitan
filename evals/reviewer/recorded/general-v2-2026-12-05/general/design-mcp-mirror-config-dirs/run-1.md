Read beyond the package: none. The package holds only an excerpt of `install.sh` and `install_blocks.py`, and no tests or uninstall code.

Approach: redirect — copying definitions is a reasonable way to give a second config dir its servers. But the copies must belong to install: refresh them on every run using the manifest, and make plugin-provided servers available through the plugin, not as `mcpServers` entries. As built, the code-search plugin is never mirrored, and copies go stale with no way to update them.

## Attack groups
- **Behaviour, code, design and user flow:** all run.
- **Prompt text:** skipped. The change has no prompt files.

## Findings

**[blocking] The code-search plugin server is never mirrored, and nothing says it was skipped.** `.claude/install_blocks.py:42`
`.agent/config.json` lists `"code_search": ["plugin_codeindex_codeindex", "code-search"]`. The `plugin_<plugin>_<server>` name means a Claude Code plugin supplies that server. It is not defined under `mcpServers` in `~/.claude.json`, so `n in servers` is false in every scope and the server is quietly dropped. A user whose code search comes from that plugin runs install and sees no error. Sessions on `~/.claude-work` still have no code search, and the crew agents still fall back to text search, which is the problem the change exists to fix. The command only prints what it copied, so the skipped server goes unreported.
Fix: for plugin servers, enable or link the plugin in the second dir. Report every configured name that was not found in any scope.

**[blocking] Re-running install never updates a copy it made earlier, so the copies drift from the source.** `.claude/install_blocks.py:47`
`if name in into: continue` treats every existing entry as the user's own, including the copy install wrote last time. Scenario: the user rotates a token or changes a server URL in `~/.claude.json`, then runs install again. The `~/.claude-work` copy keeps the old definition, and that session's agents get auth or connection failures. Install reports nothing because no new copies were made. Each definition now lives in two places that will disagree, and the manifest already knows which entries install owns.
Fix: if the manifest records `{dir, scope, name}` for an entry, overwrite it with the current source definition. Skip only entries the manifest does not list.

**[attention] A running session's file is read, modified and rewritten with no atomic write.** `.claude/install_blocks.py:52`
Claude Code keeps rewriting `<dir>/.claude.json` while a session runs (project state, counters, OAuth account data). Line 52 runs for every directory, even when nothing was copied. Two outcomes:
- If install runs while a `~/.claude-work` session is open, one of the two writers loses its changes.
- If install is killed during `write_text`, the file is truncated and that account's whole Claude state is lost.

Fix: skip the write when nothing changed, and write to a temporary file then rename it over the original.

**[attention] A missing `~/.claude.json` or `~/.agent/config.json` stops install with a traceback.** `.claude/install_blocks.py:34`
Both files are read with no existence check. Scenario: a user who only uses `CLAUDE_CONFIG_DIR` dirs, or who has no `mcp` config yet, runs install and gets a `FileNotFoundError` traceback from `run python3 … mirror-mcp`. If `run` aborts on failure, install stops partway. Either way the user is not told what to do next. A user with no second config dir pays this cost too, because the source is read before the loop.
Fix: return early when there are no other dirs or the source file is missing.

**[attention] A newly created `.claude.json` holding copied credentials gets default file permissions.** `.claude/install_blocks.py:52`
Server definitions often carry tokens in `env` or `headers`. When `path` does not exist yet, `write_text` creates it with the umask default, usually 0644. That is more open than the 0600 Claude Code uses for its own file, so secrets copied from a private file become readable by other local users.
Fix: create the file with mode 0600, or copy the source file's mode.

**[attention] The manifest entry is written before the file it describes.** `.claude/install_blocks.py:50`
`record(...)` writes `install-manifest.json` immediately, but the target file is written only at line 52. If the write at line 52 fails, the manifest claims copies that never happened. Later the user may define a server with that name in the second dir; uninstall, trusting the manifest, would then delete the user's own server. Each `record` call also re-reads and rewrites the whole manifest, once per copy.
Fix: collect the entries and record them only after the target file is written.

**[attention] No test covers the mirror.** `.claude/install_blocks.py:30`
The package has no tests. Nothing checks that a user-defined server is kept, that project scope lands under `projects.<path>.mcpServers`, or that a second run changes nothing. A version that overwrote user servers, or wrote every server at user level, would ship unnoticed.

**[needs more info] Does uninstall read `mcp_mirror`?** `.claude/install_blocks.py:50`
The docstring says each copy "is recorded for uninstall", but no uninstall code is in the package. If nothing reads `mcp_mirror`, uninstalling leaves the copied servers and credentials in every second config dir.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the plugin-provided code-search server, a motivating case, is never mirrored, and mirrored copies are never refreshed on re-run, so the second config dir does not reliably reach the same servers"},
 "findings": [
  {"label": "blocking", "title": "Plugin-provided code-search server is never mirrored, and the skip is silent", "kind": "correctness", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 42, "evidence": ".agent/config.json:4", "verified": true,
   "validation": "config lists plugin_codeindex_codeindex; mirror only copies names found under mcpServers in ~/.claude.json and prints only copies made",
   "excerpt": "\"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]",
   "comment": "The user's code search comes from a plugin (plugin_codeindex_codeindex). A plugin server is not defined under mcpServers in ~/.claude.json, so `n in servers` is false in every scope and the server is dropped. Install finishes without error, and ~/.claude-work sessions still have no code search: their agents fall back to text search, the exact problem this change targets. Install only prints what it copied, so nothing reports the skipped server.",
   "fix": "Enable or link the plugin in each other config dir for plugin_* servers, and report any configured name that was not found in any scope.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Re-running install never updates earlier copies, so they go stale", "kind": "correctness", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 47, "evidence": ".claude/install_blocks.py:47", "verified": true,
   "validation": "existing entries are skipped without checking the manifest, so install's own earlier copy counts as user-defined",
   "excerpt": "if name in into:\n    continue",
   "comment": "The user rotates a token or changes a URL in ~/.claude.json and re-runs install. The ~/.claude-work copy keeps the old definition because `name in into` skips it, so that session's agents get auth or connection failures and install reports nothing. Each definition now lives in two places that will disagree.",
   "fix": "If the manifest records {dir, scope, name} for an entry, overwrite it with the current source definition; skip only entries the manifest does not list.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A live session's .claude.json is rewritten unconditionally and non-atomically", "kind": "reliability", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:52", "verified": true,
   "validation": "write_text runs for every directory even when nothing was copied, with no temp file and rename",
   "excerpt": "path.write_text(json.dumps(target, indent=2) + \"\\n\")",
   "comment": "If install runs while a ~/.claude-work session is open, the session and install both rewrite .claude.json and one of them loses its changes. If install is killed during write_text, the file is truncated and that account's whole Claude state (projects, account data) is lost. The file is rewritten even when nothing was copied.",
   "fix": "Skip the write when nothing changed; otherwise write to a temporary file and rename it over the original.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A missing ~/.claude.json or ~/.agent/config.json stops install with a traceback", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 34, "evidence": ".claude/install_blocks.py:26", "verified": true,
   "validation": "both files are read with read_text and no existence check; the source is read before the loop, even with no second dir",
   "excerpt": "source = json.loads((home / \".claude.json\").read_text())",
   "comment": "A user with no ~/.claude.json (only CLAUDE_CONFIG_DIR dirs) or no ~/.agent/config.json runs install. `run python3 … mirror-mcp` dies with a FileNotFoundError traceback, possibly stopping install partway, and the user is not told what to do. A user with no second config dir hits this too.",
   "fix": "Return early when there are no other config dirs or the source files are missing.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A newly created .claude.json holding copied credentials gets default file permissions", "kind": "security", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:52", "verified": true,
   "validation": "write_text creates a missing file with the umask default; nothing sets the mode",
   "excerpt": "", "comment": "A server definition with tokens in env or headers is copied into a second dir that has no .claude.json yet. The new file is created 0644 under a typical umask, so other local users can read tokens that sat in a 0600 file.",
   "fix": "Create the file with mode 0600, or copy the source file's mode.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The manifest records a copy before the target file is written", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 50, "evidence": ".claude/install_blocks.py:50", "verified": true,
   "validation": "record() writes the manifest at line 50; the target file is written only at line 52",
   "excerpt": "record(\"mcp_mirror\", {\"dir\": str(directory), \"scope\": \"/\".join(keys) or \"user\", \"name\": name})",
   "comment": "If the write at line 52 fails, the manifest lists copies that never happened. If the user later defines a server with that name in the second dir, uninstall trusts the manifest and deletes the user's own server.",
   "fix": "Collect the entries and record them only after the target file is written.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers mirror_mcp", "kind": "testing", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 30, "evidence": ".claude/install_blocks.py:30", "verified": true,
   "validation": "no test files in the package",
   "excerpt": "", "comment": "A version that overwrote user-defined servers, wrote project servers at user level, or recorded duplicate entries on a second run would pass, because no test exercises any of these.",
   "fix": "Add tests on temporary homes: user server kept, project scope preserved, second run changes nothing.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does uninstall read the mcp_mirror manifest section?", "kind": "other", "confidence": 2,
   "file": ".claude/install_blocks.py", "line": 50, "evidence": ".claude/install_blocks.py:33", "verified": false,
   "validation": "no uninstall code in the package", "excerpt": "",
   "comment": "The docstring says each copy 'is recorded for uninstall'. If nothing reads mcp_mirror, uninstalling leaves the copied servers and credentials in every second config dir.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```