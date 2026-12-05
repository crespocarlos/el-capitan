Read beyond the package: none. The package has only `install_blocks.py`, `install.sh` and `.agent/config.json`. I found no repository memory or guidance files, and no tests.

Approach: redirect. Keep a one-time copy for servers the user already has, but have install own its copies and refresh them on each run. It also needs to handle plugin servers, which `~/.claude.json` doesn't hold. As built, the copies go stale and code search through the plugin is never mirrored.

**Summary:** this needs changes before it lands. Mirroring into a second config dir's `.claude.json` is a reasonable way to get MCP servers there. As written, though, the copies never update after the first install, the plugin-based code-search server can't be copied at all, and the full rewrite of a file Claude Code is using can lose state.

## Findings

**[blocking] Mirrored copies are never updated; install treats its own earlier copy as the user's** (`install_blocks.py:47`)
The check `if name in into: continue` can't tell a server the user defined apart from one install copied last time.
- Scenario: the user rotates the token or changes the URL of `docs-internal` in `~/.claude.json`, then runs install again. `~/.claude-work/.claude.json` keeps the old definition, and its sessions fail to authenticate or reach the old endpoint.
- The same happens when a server is removed from `config.json` `mcp`: the copy stays and is never cleaned up.
- Root cause: the server definition now lives in two places, and nothing keeps them in sync.
- Fix: the manifest already records each copy under `mcp_mirror`. Before skipping, check whether the entry is one install recorded; if so, overwrite it. Drop recorded copies whose name is no longer configured.

**[blocking] The plugin-provided code-search server is never mirrored, and the miss is silent** (`install_blocks.py:42`)
- `config.json` lists `plugin_codeindex_codeindex` under `code_search`. That is the naming Claude Code gives a server that comes from a plugin.
- Plugin servers come from plugins enabled in `settings.json`, not from `mcpServers` in `~/.claude.json`. So the filter `n in servers` never matches this name.
- Result: a `~/.claude-work` session still has no code index, and crew agents fall back to text search, which is the problem this change set out to fix. Install prints nothing about the name it skipped.
- Fix: mirror the plugin enablement into the other config dir as well, or at least print each configured name that was found in no scope.

**[blocking] Unconditional, non-atomic rewrite of a live `.claude.json`** (`install_blocks.py:52`)
- `path.write_text(...)` runs for every config dir, even when nothing was copied. It writes back the whole file as it was read.
- Claude Code rewrites `.claude.json` often while a session runs (project state, counters, OAuth fields).
- Scenario: a session on `~/.claude-work` writes the file between this read and this write, and the session's changes are lost.
- A crash partway through the write leaves the file truncated.
- Fix: write only when something changed, and write to a temp file then rename it.

**[attention] Missing files crash install with a traceback** (`install_blocks.py:26`, `install_blocks.py:34`, `install_blocks.py:52`)
Each of these unguarded calls raises `FileNotFoundError`:
- `(home / ".agent" / "config.json").read_text()` when the user hasn't set up `~/.agent/config.json`.
- `(home / ".claude.json").read_text()` when `~/.claude.json` doesn't exist yet.
- `path.write_text` when the manifest records a config dir that has since been deleted.

Who sees it: an operator runs `install.sh` on a fresh machine, or one without MCP set up, and gets a Python traceback from the last step. Whether `run` then aborts the install can't be seen from the package. Either way, the error doesn't say what to do next.
- Fix: if a source file is missing, return early with a one-line note. Skip config dirs that don't exist.

**[attention] Secrets copied into more files** (`install_blocks.py:49`)
- `into[name] = servers[name]` copies the whole definition, including any `env` API keys and `headers` auth tokens, into every other config dir's `.claude.json`.
- Each extra copy is another file holding the secret and another place to rotate it. Combined with the stale-copy finding above, a rotated key keeps working only in `~/.claude`.
- The install output doesn't mention that this happens.

**[attention] `record` reads and writes the whole manifest once per copy** (`install_blocks.py:50`)
- With N servers × M dirs, that is N×M full rewrites of the manifest.
- An exception partway through leaves the manifest listing copies whose target `.claude.json` was never written, because the write only happens after the loop. Uninstall would then try to remove servers that aren't there.
- Fix: collect the entries and record them after the target write succeeds.

**[attention] No tests** (`install_blocks.py:30`)
Nothing exercises any of these cases:
- the skip-if-exists rule
- re-running install
- copies at project scope
- a missing source file

The stale-copy bug above would pass any test that runs install only once.

Attack groups skipped: Prompt text (the change has no prompt files).

```crew-reply
{"assessment": {"word": "request-changes", "clause": "mirrored copies are never refreshed once written, and the plugin-based code-search server cannot be mirrored from ~/.claude.json, so second-config-dir sessions still lack code search"},
 "findings": [
  {"label": "blocking", "title": "Mirrored server copies are never updated; install mistakes its own prior copy for a user definition", "kind": "correctness", "confidence": 4, "file": ".claude/install_blocks.py", "line": 47, "evidence": ".claude/install_blocks.py:47", "verified": true, "validation": "skip check is `if name in into: continue` with no lookup in the mcp_mirror manifest section", "excerpt": "                if name in into:\n                    continue", "comment": "The user rotates the token or changes the URL of `docs-internal` in ~/.claude.json and runs install again. The mirrored copy in ~/.claude-work/.claude.json already exists, so it is skipped and keeps the old definition; work sessions fail to authenticate or reach the old endpoint. Servers removed from config.json `mcp` keep their copies forever. The definition now lives in two places that drift apart.", "fix": "Treat entries recorded in the manifest's mcp_mirror as owned by install: overwrite them on re-run and prune recorded copies whose name is no longer configured; skip only entries the manifest does not record.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Plugin-provided code-search server is never mirrored, and the skip is silent", "kind": "correctness", "confidence": 3, "file": ".claude/install_blocks.py", "line": 42, "evidence": ".agent/config.json:4", "verified": true, "validation": "config lists `plugin_codeindex_codeindex`, Claude Code's naming for a plugin-provided server; plugin servers come from enabled plugins in settings.json, not from mcpServers in ~/.claude.json", "excerpt": "    \"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]", "comment": "With code search provided by the codeindex plugin, `n in servers` never matches `plugin_codeindex_codeindex`, so nothing is copied and nothing is printed. A ~/.claude-work session still has no code index, and crew agents fall back to text search, which is the problem this change exists to fix.", "fix": "Mirror the plugin enablement into the other config dirs, or at minimum print each configured name found in no scope so the operator knows it was not mirrored.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Unconditional, non-atomic rewrite of a live .claude.json can lose session state", "kind": "reliability", "confidence": 3, "file": ".claude/install_blocks.py", "line": 52, "evidence": ".claude/install_blocks.py:40", "verified": true, "validation": "file is read at line 40 and the whole thing written back at line 52 for every dir, even when nothing was copied", "excerpt": "        path.write_text(json.dumps(target, indent=2) + \"\\n\")", "comment": "Install runs while a Claude session on ~/.claude-work is open. The session writes .claude.json (project state, OAuth fields) between the read at line 40 and the write at line 52, and install overwrites those changes, even when it copied nothing. An interrupted write_text leaves the file truncated.", "fix": "Write only when something was copied, and write to a temp file in the same dir then os.replace it over the original.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Missing config.json, ~/.claude.json or a deleted config dir crashes install with a traceback", "kind": "reliability", "confidence": 4, "file": ".claude/install_blocks.py", "line": 34, "evidence": ".claude/install_blocks.py:26", "verified": true, "validation": "the read_text calls at lines 26 and 34 and the write_text at line 52 have no existence checks", "excerpt": "    mcp = json.loads((home / \".agent\" / \"config.json\").read_text()).get(\"mcp\") or {}", "comment": "On a machine with no ~/.agent/config.json or no ~/.claude.json, or where a recorded config dir has since been deleted, `install.sh mirror-mcp` raises FileNotFoundError. The operator sees a Python traceback as the last install step, with no hint about what to do next.", "fix": "Return early with a one-line note when a source file is missing, and skip config dirs that do not exist.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Server secrets copied into more files", "kind": "security", "confidence": 3, "file": ".claude/install_blocks.py", "line": 49, "evidence": ".claude/install_blocks.py:49", "verified": true, "validation": "the whole definition dict is copied, including any env/headers", "excerpt": "                into[name] = servers[name]", "comment": "A server defined with an `env` API key or an Authorization header is copied whole into every other config dir's .claude.json. Each copy is another file holding the secret and another place to rotate it. With the never-refresh skip, a rotated key is updated only in ~/.claude, and the install output does not say secrets were copied.", "fix": "Refresh owned copies (see the stale-copy finding) and say in the install output which files received server definitions.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Manifest is recorded before the target write succeeds", "kind": "reliability", "confidence": 3, "file": ".claude/install_blocks.py", "line": 50, "evidence": ".claude/install_blocks.py:17", "verified": true, "validation": "record() rewrites the whole manifest on every call, inside the copy loop, before path.write_text runs", "excerpt": "                record(\"mcp_mirror\", {\"dir\": str(directory), \"scope\": \"/\".join(keys) or \"user\", \"name\": name})", "comment": "If the write at line 52 fails (for example a missing dir), the manifest already lists copies that were never written, and uninstall then tries to remove servers that are not there. With N servers and M dirs, the manifest is also rewritten N×M times.", "fix": "Collect entries per dir and record them after that dir's write succeeds.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for mirror_mcp", "kind": "testing", "confidence": 3, "file": ".claude/install_blocks.py", "line": 30, "evidence": ".claude/install_blocks.py:30", "verified": false, "validation": "the case files contain only install_blocks.py, install.sh and config.json; no test file is present", "excerpt": "", "comment": "Nothing tests the skip-if-exists rule, a second install run, copies at project scope or a missing source file. The stale-copy bug would pass any test that runs install only once.", "fix": "Add tests with a temp home: first install, a re-run after the source changes, a server the user defined in the target, and missing files.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```