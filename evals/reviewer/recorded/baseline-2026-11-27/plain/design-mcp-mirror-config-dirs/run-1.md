I found six defects in this change. The most important is #1: the code-search plugin server is never mirrored, so `~/.claude-work` still has no code search, which is the problem this change is meant to solve.

1. **`.claude/install_blocks.py:34-42`: The code-search plugin server can never be mirrored, and the code doesn't say so.**
   - The owner's config lists `plugin_codeindex_codeindex` (see `.agent/config.json:4`). That name is how Claude Code labels a server that comes from a plugin. Plugin servers are not stored under `mcpServers` in `~/.claude.json`. They come from the plugin installed and enabled in each config dir.
   - So the `n in servers` filter never matches this name in any scope. The rendered `tools:` lists in `~/.claude-work` will still name a server that session doesn't have, and the crew agents will keep falling back to text search.
   - Copying it as a plain `mcpServers` entry would also be wrong. The fix is to install or enable the plugin in that config dir, or at least warn about it.
   - More generally, any configured name that is found in no scope is dropped without a message. It should be reported.

2. **`.claude/install_blocks.py:47-48`: A changed definition never reaches the other config dirs, and the code can't tell its own copies from the user's servers.**
   - After the first run, the mirrored copy is in the target. Every later install sees `name in into` and skips it as if the user had defined it.
   - So if the owner changes a server in `~/.claude.json` (a new URL, a rotated token, different args), `~/.claude-work` keeps the old definition for good, and reinstalling doesn't fix it.
   - The check should look at the manifest's `mcp_mirror` entries and refresh copies that install made. It should leave alone only servers that install did not write.

3. **`.claude/install_blocks.py:49`: The full definition is copied, including secrets, into another account's config.**
   - Definitions often carry `env` API keys or `headers` with bearer tokens.
   - A second config dir like `~/.claude-work` is usually a separate account, and this copies personal credentials into it without asking.
   - At minimum, the install should say when a copied definition contains `env` or `headers`. Better, it should ask before copying them.

4. **`.claude/install_blocks.py:40, 52`: The file is rewritten non-atomically and unconditionally while Claude Code may also be writing it.**
   - Claude Code rewrites `.claude.json` often during a session. If a session on that dir is running, it can overwrite the install's change, or the install can overwrite the session's state, because nothing locks the file or re-reads it.
   - `write_text` truncates the file before writing. A crash partway through leaves a corrupt `.claude.json`, which is that dir's whole config.
   - The file is also rewritten when nothing was copied. And if no `.claude.json` exists yet, the code creates one that contains only `mcpServers`, before Claude Code has ever set up that dir.
   - Fix: write only when something changed, using a temp file plus `os.replace`.

5. **`.claude/install_blocks.py:34` and `:26`: Missing files crash the whole install.**
   - `(home / ".claude.json").read_text()` raises if the user has never run Claude Code on the default dir.
   - `configured_servers` raises if `~/.agent/config.json` is missing.
   - Because install.sh calls this step through `run` (`install.sh:7`), the traceback aborts the install, even though the step is optional. A missing source should return `[]` and print a note instead.

6. **`.claude/install_blocks.py:50`: The manifest entry doesn't record what was written.**
   - It stores only the dir, scope and name, not the definition.
   - If the user later replaces the mirrored server with their own server of the same name, uninstall can't tell the difference and will delete the user's server.
   - The entry should store the copied definition, or a hash of it. Uninstall should remove a server only if it still matches.