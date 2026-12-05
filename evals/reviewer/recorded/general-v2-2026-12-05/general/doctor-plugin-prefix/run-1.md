Read beyond the package: none. The working directory holds only `.agent/tools/maintenance/doctor_mcp.py`, which is an excerpt (`read_object` is not defined in it). It has no tests, callers, repository memory or guidance files. I did not do a code-index search.

Approach: endorse — tying a configured `plugin_<plugin>_<server>` name to an installed, enabled plugin is the right layer for this fix, but the name match is a bare prefix, so it gives credit to the wrong plugin.

Attack groups skipped: Prompt text (the change has no prompt files). User flow is covered only through how doctor reports results.

**[blocking] A prefix match credits a server to a plugin whose name is a prefix of another plugin's name** (`doctor_mcp.py:16`)
The match is `name.startswith(f"plugin_{plugin_id.split('@')[0]}_")`. Plugin names can contain `_`, so a plugin's prefix can swallow servers that belong to a different plugin. Scenario: plugin `foo@mkt` is installed and enabled at user scope. Plugin `foo_bar@mkt` is not installed, or is installed and disabled with `enabledPlugins: {"foo_bar@mkt": false}`. The config lists `plugin_foo_bar_db`. That name starts with `plugin_foo_`, so `foo` is credited with it and it lands in `user`. Doctor then reports `plugin_foo_bar_db` as provided, when nothing provides it. The `is False` check on `foo_bar` does not help, because `foo_bar` is not the entry that does the crediting. This is the "failure shown as success" case that doctor exists to catch. The `<plugin>_<server>` split is ambiguous from the name alone. A fix: match the server name exactly, either from the plugin's declared servers (its `.mcp.json`/manifest at the install path) or, at minimum, assign each name only to the longest matching installed plugin name.

**[needs more info] Only one `settings` dict decides whether a plugin is enabled** (`doctor_mcp.py:12`)
The docstring says "a plugin `enabledPlugins` sets to false provides none". The function reads `enabledPlugins` from one `settings` dict, then applies it to both user-scope and project-scope installs. If the caller passes the config dir's user `settings.json`, a project's `.claude/settings.json` or `settings.local.json` with `"foo@mkt": false` is ignored. That plugin's servers are still credited under `projects[path]`, so doctor reports a disabled plugin's server as reachable in that project. I could not see the caller, so I can't tell which settings it passes. If it is user settings only, this is blocking.

**[needs more info] Plugin names are not normalised before matching** (`doctor_mcp.py:16`)
The plugin name goes into the prefix as-is (`split('@')[0]`). Claude Code may sanitise names when it builds the server name, for example `my-plugin` becoming `plugin_my_plugin_x`. If it does, nothing matches, and every server from a plugin with a hyphen in its name is still reported missing, which is the bug this change set out to fix. Someone needs to check Claude Code's real naming for plugin names that contain `-` or `.`.

**[attention] No test covers the new matching** (`doctor_mcp.py:8`)
The package has no tests. No test shows that the `is False` guard drops a disabled plugin, that a `projectPath` is resolved, or that the prefix case above (`foo` vs `foo_bar`) gets the right answer. As written, a broken implementation like the current prefix match passes everything. Add tables for: two plugins where one name is a prefix of the other, a disabled plugin, a project install with a symlinked path, and malformed entries.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the plugin-credit idea is right, but the bare prefix match credits servers of one plugin to another whose name is its prefix, so doctor can report a missing server as provided"},
 "findings": [
  {"label": "blocking", "title": "Prefix match credits plugin_foo_bar_* servers to plugin foo", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 16, "evidence": ".agent/tools/maintenance/doctor_mcp.py:16", "verified": true,
   "validation": "served is computed by startswith(f\"plugin_{name}_\") with no check that the remainder is a server of that plugin; plugin names may contain underscores",
   "excerpt": "served = {name for name in names if name.startswith(f\"plugin_{plugin_id.split('@')[0]}_\")}",
   "comment": "With plugin `foo@mkt` installed and enabled at user scope and `foo_bar@mkt` not installed (or installed with enabledPlugins false), a configured `plugin_foo_bar_db` starts with `plugin_foo_`, so it is credited to `foo` and added to `user`; doctor reports the server as provided when nothing provides it, which is the failure doctor exists to surface. The disabled check on `foo_bar` does not help because the credit comes through `foo`.",
   "fix": "Match exact server names from the plugin's declared MCP servers (its .mcp.json / manifest under the install path), or at minimum assign each configured name only to the longest installed plugin name that prefixes it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Enabled state comes from one settings dict for both user and project installs", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 12, "evidence": ".agent/tools/maintenance/doctor_mcp.py:12", "verified": true,
   "validation": "enabled is read once from the settings argument and applied to every install, including projectPath installs",
   "excerpt": "enabled = settings.get(\"enabledPlugins\") if isinstance(settings.get(\"enabledPlugins\"), dict) else {}",
   "comment": "Which settings does the caller pass? If it is the config dir's user settings.json, a project that disables `foo@mkt` in its .claude/settings.json or settings.local.json still gets foo's servers credited under projects[path], so doctor reports a disabled plugin's server as reachable there.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Plugin name used verbatim in the server-name prefix", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 16, "evidence": ".agent/tools/maintenance/doctor_mcp.py:16", "verified": true,
   "validation": "prefix is built from plugin_id.split('@')[0] with no normalisation",
   "excerpt": "", "comment": "Does Claude Code sanitise plugin names (e.g. `-` or `.` to `_`) when forming `plugin_<plugin>_<server>`? If so, any plugin with such a character matches nothing and its servers are still reported missing, the bug this change fixes.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers plugin crediting", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 8, "evidence": ".agent/tools/maintenance/doctor_mcp.py:8", "verified": true,
   "validation": "the working directory contains only doctor_mcp.py; no test file exercises plugin_servers",
   "excerpt": "", "comment": "With no tests, the current prefix-collision implementation passes, as would one that ignores the `is False` guard or skips realpath on projectPath; a regression in any of these reaches users as a wrong doctor report.",
   "fix": "Add table tests: overlapping plugin names (foo vs foo_bar), a disabled plugin, a project install with a symlinked path, and malformed installs entries.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```