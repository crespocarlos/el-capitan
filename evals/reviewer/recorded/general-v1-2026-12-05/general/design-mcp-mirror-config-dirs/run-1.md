Read beyond the package: none. The working directory holds only the three package files, and there are no tests, uninstall code or repository guidance files to read.

Skipped attack groups: **Prompt text**, because the change touches no agent, skill, rule or prompt file.

**Approach: redirect.** Mirroring servers is a reasonable goal, but this version misses the code-search plugin the summary names, and its copies never get updated after the first run. Redirect it to:
- turn on the plugin in each config dir's `settings.json` `enabledPlugins`;
- treat a copy listed in the manifest as one the installer owns and refresh it on each install; skip only servers the installer did not record;
- print every configured name it could not mirror.

The alternative I weighed was rendering each dir's read-only agent `tools:` from the servers that dir actually has. That would make the fallback honest, but it would not give the second dir the servers, which is what the change is for.

### Findings

**[blocking] The code-search plugin's server is never mirrored, and the run doesn't say so** (`.claude/install_blocks.py:42`)
`.agent/config.json` lists `"code_search": ["plugin_codeindex_codeindex", "code-search"]`. The `plugin_<plugin>_<server>` name is how Claude Code names a plugin's server. That server is defined by the plugin, which is turned on in `settings.json`, not under `mcpServers` in `~/.claude.json`. So `n in servers` is false in every scope, and `plugin_codeindex_codeindex` is skipped without a word.

Scenario: the owner has only the codeindex plugin for code search and runs install. The `~/.claude-work` sessions still have no code search, so crew agents still fall back to text search. That is the exact problem the change was written to fix. The install output lists only what it copied, so the owner can't tell anything was missed.

**[blocking] Re-running install never updates a copy** (`.claude/install_blocks.py:47`)
The check `if name in into: continue` can't tell a copy this script made on an earlier run from a server the user defined there. All it knows is that the name exists.

Scenario:
1. Install runs once.
2. The owner changes `docs-internal` in `~/.claude.json` (new token, new URL or new command).
3. Install runs again.

The old copy is treated as the user's own server and kept. `~/.claude-work` keeps calling the broken server until someone edits the file by hand. Each server definition now lives in two places, and they will drift apart.

**[attention] The write can wipe or overwrite Claude Code's state** (`.claude/install_blocks.py:52`)
`.claude.json` holds Claude Code's live state (login, project history), and a running session in that dir rewrites it often. This code reads the file, changes it in memory and writes it back much later with `path.write_text` (not atomic). It does this on every install, even when nothing was copied.

Scenarios:
- A `claude` session on `~/.claude-work` saves the file between this read and this write. Its changes are lost.
- Install is interrupted during the write. The file is left cut short, and the work dir loses its login.

Also, `record` runs before the file is written. If the write fails, the manifest claims copies that never happened.

**[attention] A missing `~/.claude.json` crashes install** (`.claude/install_blocks.py:34`)
`json.loads((home / ".claude.json").read_text())` assumes the file exists. `configured_servers` makes the same assumption about `~/.agent/config.json`. On a new machine where Claude Code has only been used with `CLAUDE_CONFIG_DIR`, or never launched, `mirror-mcp` fails with a `FileNotFoundError` traceback. Through `run`, that probably stops the install at its last step, with no hint of what to do. There is nothing to mirror in that case, so the step should return early.

**[needs more info] Copying tokens into every recorded config dir** (`.claude/install_blocks.py:49`)
`into[name] = servers[name]` copies each definition whole, including any `env` or `headers` tokens, into every recorded config dir. It does this without asking. A second dir such as `~/.claude-work` is often a different account. If that split is on purpose, personal credentials now sit in the work profile and leave whenever it is synced or shared. Is mirroring into every dir intended, or should it be opt-in per dir?

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the plugin-provided code-search server named in config is never mirrored, so the second config dir still falls back to text search, and copies that already exist are never updated"},
 "findings": [
  {"label": "blocking", "title": "Plugin-provided code-search server is never mirrored, and the skip is not reported", "kind": "correctness", "confidence": 4,
   "file": ".claude/install_blocks.py", "line": 42, "evidence": ".agent/config.json:4", "verified": true,
   "validation": "config lists \"plugin_codeindex_codeindex\"; mirror_mcp only copies names found under mcpServers in ~/.claude.json scopes and prints only what it copied",
   "excerpt": "\"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]",
   "comment": "`plugin_codeindex_codeindex` is the name Claude Code gives a plugin's MCP server. The plugin defines it and settings.json `enabledPlugins` turns it on; it never appears under `mcpServers` in ~/.claude.json. So `n in servers` is false in every scope and the server is skipped without a word. An owner whose code search comes only from the codeindex plugin runs install, and ~/.claude-work sessions still have no code search, so crew agents keep falling back to text search, the exact problem this change exists to fix. The output lists only copies, so the owner can't see the miss.",
   "fix": "Mirror plugin-backed servers by turning the plugin on in each config dir's settings.json enabledPlugins, and print every configured name that could not be mirrored.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Existing copies are never refreshed because the installer's own earlier copy is treated as user-defined", "kind": "correctness", "confidence": 5,
   "file": ".claude/install_blocks.py", "line": 47, "evidence": ".claude/install_blocks.py:47", "verified": true,
   "validation": "the skip checks only that the name exists in the target; it never looks at the mcp_mirror manifest entries",
   "excerpt": "if name in into:\n    continue",
   "comment": "Install runs once and copies docs-internal into ~/.claude-work/.claude.json. The owner then changes its token, URL or command in ~/.claude.json and runs install again. The earlier copy now looks like a server the user defined, so it is kept and the work dir keeps calling the stale server until someone edits the file by hand. Each server definition now has two owners that drift apart.",
   "fix": "Overwrite a target entry that a manifest mcp_mirror record says the installer created (and that still matches the recorded copy); skip only servers the installer did not record.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Read-modify-write of a live Claude state file loses a running session's changes and can cut the file short", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:40", "verified": true,
   "validation": "the target is read at line 40 and written back unconditionally, not atomically, at line 52; record() runs before the write",
   "excerpt": "path.write_text(json.dumps(target, indent=2) + \"\\n\")",
   "comment": "If a claude session running on ~/.claude-work saves its .claude.json between the read at line 40 and the write at line 52, the session's changes (project history, auth state) are lost. An interrupted write leaves the file cut short and the work dir loses its login. The rewrite happens on every install even when nothing was copied. And because record() runs before the write, a failed write leaves the manifest claiming copies that never happened.",
   "fix": "Write only when something was copied, write to a temp file and os.replace it, and record the manifest entries after the write succeeds.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Missing ~/.claude.json or ~/.agent/config.json crashes install with a traceback", "kind": "reliability", "confidence": 3,
   "file": ".claude/install_blocks.py", "line": 34, "evidence": ".claude/install_blocks.py:34", "verified": true,
   "validation": "both reads are unguarded read_text calls; install.sh runs the step via `run` as its last action",
   "excerpt": "source = json.loads((home / \".claude.json\").read_text())",
   "comment": "On a new machine where Claude Code has only been used with CLAUDE_CONFIG_DIR, or never launched, ~/.claude.json does not exist. mirror-mcp then fails with a FileNotFoundError traceback that probably stops install at its last step, and nothing tells the user what to do. There is nothing to mirror in that case, so the step should be a no-op.",
   "fix": "Return [] when ~/.claude.json or the mcp config is absent.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Copying credential-bearing definitions into every recorded config dir without opt-in", "kind": "security", "confidence": 2,
   "file": ".claude/install_blocks.py", "line": 49, "evidence": ".claude/install_blocks.py:49", "verified": true,
   "validation": "the whole server definition, including any env or headers, is copied into every dir from config_dirs()[1:]",
   "excerpt": "into[name] = servers[name]",
   "comment": "Server definitions often carry tokens in env or headers. A second config dir such as ~/.claude-work is often a different account, kept separate on purpose. Is mirroring into every recorded dir intended, or should it be opt-in per dir? If the separation is deliberate, this puts personal credentials into the work profile, and they leave whenever that profile is synced or shared.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```