Code search: none available; I used Read, Grep and Glob on the case files.
Read beyond the package: install.sh (the excerpt that calls the new command), and a search for uninstall and plugin code (none found).

**Summary:** The copy does reach ordinary servers, but it misses one of the two server kinds it was built for. The code-search plugin is never copied, and no line in the output says so. Copied servers also go stale, because a later install never updates its own copies. I'm requesting changes.

Approach: redirect — Mirroring is the right fix, but it should use the CLI's own commands (`CLAUDE_CONFIG_DIR=<dir> claude mcp add-json -s user|local`, and `claude plugin install` for plugin-provided servers) and follow its own copies through the manifest, rather than rewriting each `.claude.json` by hand.

The alternative of "use what exists": Claude Code's own `claude mcp add-json` already writes a server into whichever config dir `CLAUDE_CONFIG_DIR` names, and it handles the file safely. It doesn't read `~/.agent/config.json`, so install still has to choose which servers to copy. That selection is the only part worth building here.

**Findings**

1. **[blocking] The code-search plugin's server is never mirrored, and the output doesn't say so.** `.agent/config.json:4` lists `"plugin_codeindex_codeindex"`. That name has the form a plugin-provided server takes. Its definition comes from the plugin installed under `~/.claude/plugins`, not from the `mcpServers` sections of `~/.claude.json`. So `for name in (n for n in names if n in servers)` (install_blocks.py:42) never matches it.
   - Scenario: the owner runs install with `~/.claude-work` recorded. `docs-*` and `code-search` get copied, but the plugin server doesn't. The output lists only what was copied, so it looks like everything worked. Yet the read-only agents' `tools:` lists still name the plugin's tools, and work sessions can't reach it. That is exactly the fallback this change exists to remove.
   - Fix: install or enable the plugin in each config dir (`claude plugin install` with `CLAUDE_CONFIG_DIR` set), and print a line for every configured name that wasn't found in any scope.

2. **[attention] Copies never update after the first install.** `if name in into: continue` (line 47) can't tell a copy install made earlier from a server the user defined. The manifest records every copy, but it is never read back.
   - Scenario: the owner rotates the docs server's token or URL in `~/.claude.json` and runs install again. The old copy in `~/.claude-work/.claude.json` is kept. Work sessions keep sending the old credentials and fail, with nothing in the output.
   - The server definition now has two owners that will drift apart. Fix: treat entries listed in `mcp_mirror` as install's own, and overwrite them when the source changes.

3. **[attention] The whole file is rewritten unsafely, and every time.** `path.write_text(...)` (line 52) reads the full file, changes it and writes it back without locking. It also isn't atomic: it doesn't write a temp file and then rename it. It runs for every config dir, even when nothing was copied.
   - Scenario: a session on `~/.claude-work` is open during install, and Claude Code saves its state in between this script's read and write. That save is lost.
   - Scenario: install is interrupted mid-write. The file, which holds the account login and per-project state, is left cut off partway.
   - Fix: use `claude mcp add-json`, or at least skip the write when nothing was copied and write via a temp file plus rename.

4. **[attention] Install crashes when either source file is missing.** Line 34 reads `~/.claude.json`, and `configured_servers` reads `~/.agent/config.json`. Both reads happen before the loop over config dirs, and neither checks that the file exists.
   - Scenario: a user with only `~/.claude` and no `mcp` config (or a machine where Claude Code has never run) runs install. The new step fails with a `FileNotFoundError` traceback, so install fails for people this feature doesn't even apply to.
   - Fix: return early when there are no other config dirs or no configured names, and treat a missing file as "nothing to mirror".

5. **[needs more info] Copying credentials across accounts, and undoing it.**
   - Server definitions often carry API keys in `env` or `headers`. A second config dir like `~/.claude-work` is usually a different account, and this step copies personal credentials into it without asking. If that isn't what the owner wants, a secret leaks into the work setup.
   - The docstring says each copy is "recorded for uninstall", but I found nothing that reads `mcp_mirror`. If uninstall doesn't handle it, the copies can never be removed.

Skipped checks:
- **Prompt text:** the change edits no prompt files.
- **Tests:** no test files were in the package, so I make no claim about missing tests.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the code-search plugin server, one of the two kinds the change exists to mirror, is never copied and the omission is silent; copies also never refresh"},
 "findings": [
  {"label": "blocking", "title": "Plugin-provided code-search server is never mirrored, silently", "kind": "correctness", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 42, "evidence": ".agent/config.json:4", "verified": true,
   "validation": "config lists \"plugin_codeindex_codeindex\"; mirror_mcp only looks for names inside ~/.claude.json mcpServers scopes",
   "excerpt": "\"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]",
   "comment": "`plugin_codeindex_codeindex` names a plugin-provided server. Its definition comes from the plugin under ~/.claude/plugins, not from any `mcpServers` section of ~/.claude.json, so `n in servers` never matches it. Running install with ~/.claude-work recorded copies the docs servers and `code-search` but not the plugin server, and the output lists only what was copied, so it looks complete. The read-only agents' tools: lists still name the plugin's tools, which work sessions cannot reach. That is the fallback this change was meant to remove.",
   "fix": "Install or enable the plugin in each config dir (CLAUDE_CONFIG_DIR=<dir> claude plugin install ...), and print a line for every configured name not found in any scope.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Mirrored copies are never refreshed when the source definition changes", "kind": "reliability", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 47, "evidence": ".claude/install_blocks.py:47", "verified": true,
   "validation": "skip on any existing name; the mcp_mirror manifest entries are never read back",
   "excerpt": "if name in into:\n    continue",
   "comment": "Install cannot tell a copy it made earlier from a server the user defined. If the owner rotates a docs server token or URL in ~/.claude.json and runs install again, the old copy in ~/.claude-work/.claude.json is kept. Work sessions keep sending stale credentials and fail, with no message.",
   "fix": "Treat names recorded in the mcp_mirror manifest section for that dir and scope as install-owned, and overwrite them when they differ from the source.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unlocked, non-atomic rewrite of an app-owned state file, even when nothing changed", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:40-52", "verified": true,
   "validation": "reads the full file, edits it in memory and writes it back with write_text for every dir, unconditionally",
   "excerpt": "path.write_text(json.dumps(target, indent=2) + \"\\n\")",
   "comment": "If a Claude Code session on ~/.claude-work saves .claude.json between this script's read and write, that session's change is lost. If install is interrupted during write_text, the file holding the account login and per-project state is left truncated. The write runs even when nothing was copied.",
   "fix": "Use `claude mcp add-json` with CLAUDE_CONFIG_DIR set, or at least skip the write when nothing was copied and write to a temp file then rename it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Missing ~/.claude.json or ~/.agent/config.json crashes install", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 34, "evidence": ".claude/install_blocks.py:26,34", "verified": true,
   "validation": "both files are read without an existence check, before the config-dir loop",
   "excerpt": "source = json.loads((home / \".claude.json\").read_text())",
   "comment": "A user with only ~/.claude and no mcp config (or with Claude Code never run) runs install. mirror-mcp raises FileNotFoundError with a traceback, so install fails for users this feature does not apply to.",
   "fix": "Return early when there are no other config dirs or no configured names, and treat a missing file as nothing to mirror.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Credentials copied into another account's config dir; no uninstall consumer found", "kind": "security", "confidence": 2,
   "file": ".claude/install_blocks.py", "line": 49, "evidence": ".claude/install_blocks.py:49-50", "verified": true,
   "validation": "the full server definition is copied verbatim; a grep for mcp_mirror found only this writer",
   "excerpt": "into[name] = servers[name]",
   "comment": "Server definitions often carry API keys in env or headers. A second config dir like ~/.claude-work is usually a different account, and this copies personal credentials into it without asking. Is that intended? Also, nothing reads the mcp_mirror section. If uninstall does not handle it, the docstring's promise of undo does not hold and the copies are permanent.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```