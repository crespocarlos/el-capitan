Read beyond the package: none (the package holds only `install_blocks.py`, `install.sh` and `.agent/config.json`; no uninstall code or plugin settings are in it)
code search unreachable: used text search

## Review: MCP mirroring across Claude config dirs

**Approach: redirect.** The goal is right, but install should not hand-copy entries into `.claude.json`. Claude Code owns that file. The mirror can't follow later changes to the source, and it can't reach servers that come from plugins.

**Alternatives considered:**
- **Leave it to the user** (run `claude mcp add` under `CLAUDE_CONFIG_DIR=~/.claude-work`). This loses because the user has to repeat it for every server and every config dir, which is the toil the change removes.
- **Have install call the CLI per dir and scope** (`CLAUDE_CONFIG_DIR=<dir> claude mcp add-json <name> '<json>' -s user`, and `-s local` run from the project path for `projects.<path>` entries). Plugin servers would instead be enabled through that dir's `settings.json` `enabledPlugins`. This wins: Claude Code writes its own file in its own format, so install never rewrites a 100 KB+ state file under a running session. It also handles plugin servers, which a copy cannot. The manifest entries stay the same.
- **Make one owner and render both dirs from it** (the definitions kept in `~/.agent`, install writes them into every dir, including `~/.claude`). This would remove the two-owner problem completely, but it moves where the user edits servers. Use it only if the owner wants that.

### What the next changes cost
- **Rotating a token or URL in `~/.claude.json`:** install skips the stale copy because of `if name in into: continue`. To fix it, the user deletes the copy by hand in every mirrored dir.
- **Adding a config dir:** this works now.
- **Removing a server from `mcp`:** the copy stays, unless uninstall reads `mcp_mirror`, and no reader of that section is in the package.

If a rerun treated copies it had recorded itself as install's to update, the first and third cases would be cheap.

### Findings
1. **[attention] Plugin servers are never mirrored.** `.agent/config.json` lists `plugin_codeindex_codeindex` under `code_search`. That is a plugin-provided server name, so it is not under any `mcpServers` in `~/.claude.json`. The filter `n in servers` drops it without a message. A `~/.claude-work` session then still lacks that code-search plugin, which is the exact gap the change was written to close.
2. **[attention] The copies go stale and reruns never refresh them.** `~/.claude.json` and every mirrored dir both own the definition. Once the user rotates a header token for `docs-internal` in `~/.claude.json`, rerunning install hits `if name in into: continue`. The work dir keeps the old token, and its docs lookups fail with auth errors. Install can't tell its own copy from a server the user defined. The `mcp_mirror` manifest entries could tell them apart.
3. **[attention] Install rewrites Claude Code's own state file with no backup.** Every recorded dir's `.claude.json` is read and rewritten unconditionally, even when nothing was copied. If a `~/.claude-work` session saves its state between that read and write, one of the two writes overwrites the other. The file also holds onboarding, project trust and history, and no backup is taken first, so a bad write has no rollback. Fix: use the CLI, or at least write only when something changed, and back up first.
4. **[needs more info] Does uninstall read `mcp_mirror`?** The new manifest section needs a consumer. If uninstall does not read it, the copied definitions stay in every mirrored dir after uninstall. Those can include tokens from the personal config, left behind in a work config.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "hand-copying entries into Claude Code's own .claude.json misses plugin-provided servers like plugin_codeindex_codeindex and never refreshes the copies; driving `claude mcp add-json` per dir with CLAUDE_CONFIG_DIR, plus enabling plugins, is the better mechanism"},
 "findings": [
  {"label": "attention", "title": "Plugin-provided code-search server is silently never mirrored", "kind": "correctness", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 42, "evidence": ".agent/config.json:4", "verified": true,
   "validation": "config lists \"plugin_codeindex_codeindex\" under code_search; mirror only copies names found under mcpServers in ~/.claude.json via `n in servers`",
   "excerpt": "\"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]",
   "comment": "`plugin_codeindex_codeindex` follows the plugin server naming, so it is defined by the installed plugin, not under any `mcpServers` in ~/.claude.json. The filter `n in servers` drops it with no message. A ~/.claude-work session still has no code-index plugin and falls back to text search, which is the problem this change was meant to fix.",
   "fix": "Enable the plugin in each config dir's settings.json (enabledPlugins and its marketplace), and print every configured name that could not be mirrored.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Mirrored copies become a second owner and are never refreshed on rerun", "kind": "reliability", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 47, "evidence": ".claude/install_blocks.py:47", "verified": true,
   "validation": "an existing name in the target is skipped regardless of whether install created it",
   "excerpt": "if name in into:\n    continue",
   "comment": "The user rotates the token in `docs-internal`'s headers in ~/.claude.json and reruns install. The work dir already has `docs-internal` (install's own earlier copy), so install skips it. The work-dir sessions keep the old token and docs calls fail with auth errors, with nothing pointing at the cause.",
   "fix": "Check the mcp_mirror manifest entries. Overwrite any server install itself recorded for that dir and scope, and skip only those it did not record.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unconditional read-modify-write of Claude Code's live state file with no backup", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:40", "verified": true,
   "validation": "every non-default dir's .claude.json is loaded and rewritten whether or not anything was copied; no backup is taken",
   "excerpt": "target = json.loads(path.read_text()) if path.is_file() else {}\n...\npath.write_text(json.dumps(target, indent=2) + \"\\n\")",
   "comment": "A ~/.claude-work session that is running saves its .claude.json (project trust, history, onboarding state) between install's read and its write. One of the two writes then overwrites the other. No backup exists to roll back to, and this happens on every install run, even one that copies nothing.",
   "fix": "Have install drive `CLAUDE_CONFIG_DIR=<dir> claude mcp add-json ... -s user|local` so Claude Code writes its own file. If install keeps writing the file directly, write only when something was copied, and keep a verified backup first.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No consumer shown for the new mcp_mirror manifest section", "kind": "other", "confidence": 2,
   "file": ".claude/install_blocks.py", "line": 50, "evidence": ".claude/install_blocks.py:50", "verified": true,
   "validation": "record writes a new 'mcp_mirror' section; no uninstall code is in the package to read it",
   "excerpt": "record(\"mcp_mirror\", {\"dir\": str(directory), \"scope\": \"/\".join(keys) or \"user\", \"name\": name})",
   "comment": "Does uninstall read `mcp_mirror` and remove those entries? If it does not, the copied server definitions stay in every mirrored dir after uninstall. That can include tokens from the personal config left in a work config dir.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```