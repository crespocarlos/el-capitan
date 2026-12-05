Read beyond the package: none. The working directory holds only `.agent/tools/maintenance/doctor_mcp.py`, so I could not find any tests or callers to read.

**Review: `plugin_servers` in `doctor_mcp.py`**

The function is small and readable, and its docstring matches what it does. It credits a configured `plugin_<plugin>_<server>` name to plugins that are installed and not disabled, at user scope and per project. I found three things:

1. **[attention] No test covers the new behaviour.** The diff adds new logic with five or so branches, and no test comes with it:
   - user scope versus a project path;
   - `enabledPlugins` set to `false`;
   - an `installed_plugins.json` that is malformed or missing;
   - a plugin that serves none of the configured names;
   - removing the `@marketplace` suffix.

   Two plausible mistakes would go unnoticed. Swapping `split('@')[0]` for the full `plugin_id` would credit nothing, so doctor would go back to reporting plugin servers as missing. Dropping `os.path.realpath` would make a project reached through a symlink miss its servers. One table-driven test would catch both. It would build a temporary config dir holding `installed_plugins.json`, then cover enabled, disabled and absent plugins, user and project scope, and a symlinked project path.

2. **[needs more info] Whether the name spelling matches what Claude Code generates.** The code builds the prefix as `f"plugin_{plugin_id.split('@')[0]}_"`, which keeps the plugin name exactly as installed. Plugin names are usually kebab-case. If Claude Code turns `my-plugin` into `plugin_my_plugin_<server>`, the prefix `plugin_my-plugin_` never matches. Every hyphenated plugin's server would then still be reported missing, which is the bug this change exists to fix. A quick check settles it: install a hyphenated plugin that ships an MCP server, run `claude mcp list` (or read the server names), and compare.

3. **[nit] Prefix matching can credit a server to the wrong plugin.** Take two plugins, `foo` and `foo_bar`, where `foo_bar` is disabled or uninstalled. `plugin_foo_bar_srv` still starts with `plugin_foo_`, so `foo` gets credit for it and doctor stops reporting it missing. This only happens when one plugin's name extends another's with an underscore, which is rare. The cost is that doctor gives a wrong all-clear in exactly the case it should flag. One fix is to prefer the longest matching plugin prefix for each name.

**Assessment:** the approach of crediting configured servers to installed, enabled plugins fits the problem. Whether it actually fixes the bug depends on question 2, and the change has no tests.

```crew-reply
{"assessment": {"word": "approve", "clause": "crediting plugin_<plugin>_ names to installed, enabled plugins addresses the false 'missing' report; tests and confirmation of the name spelling remain"},
 "findings": [
  {"label": "attention", "title": "plugin_servers adds branching logic with no test", "kind": "testing", "confidence": 4,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 8, "evidence": ".agent/tools/maintenance/doctor_mcp.py:8-24", "verified": true,
   "validation": "the working directory holds only doctor_mcp.py; the diff adds no test file or case",
   "excerpt": "served = {name for name in names if name.startswith(f\"plugin_{plugin_id.split('@')[0]}_\")}",
   "comment": "No test covers the new branches: user versus project scope, enabledPlugins set to false, a malformed installed_plugins.json, and removing the @marketplace suffix. Two plausible mistakes would pass unnoticed. Matching on the full plugin_id ('crew@market') instead of the split name credits nothing, so doctor goes back to reporting plugin servers missing. Dropping os.path.realpath makes a project opened through a symlink lose its servers.",
   "fix": "Add one parametrised test that builds a temporary config dir with installed_plugins.json and covers enabled, disabled and absent plugins, user and project scope, and a symlinked projectPath.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Prefix keeps the raw plugin name; does Claude Code turn hyphens into underscores in server names?", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 16, "evidence": ".agent/tools/maintenance/doctor_mcp.py:16", "verified": true,
   "validation": "the prefix is built from plugin_id.split('@')[0] with no normalisation",
   "excerpt": "served = {name for name in names if name.startswith(f\"plugin_{plugin_id.split('@')[0]}_\")}",
   "comment": "If Claude Code names a hyphenated plugin's server plugin_my_plugin_<server>, the prefix plugin_my-plugin_ never matches. Every kebab-case plugin's server would still be reported missing, which is the bug this change fixes. Check: install a hyphenated plugin that ships an MCP server and compare the server name `claude mcp list` shows with this prefix.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Prefix match credits plugin_foo_bar_x to plugin foo", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/maintenance/doctor_mcp.py", "line": 16, "evidence": ".agent/tools/maintenance/doctor_mcp.py:16", "verified": true,
   "validation": "startswith on plugin_<name>_ with no check that a longer installed plugin name matches better",
   "excerpt": "", "comment": "With plugins foo and foo_bar, where foo_bar is disabled or uninstalled, plugin_foo_bar_srv starts with plugin_foo_, so foo gets credit for it. Doctor then gives a wrong all-clear for a server it should report missing. This is rare, because it needs a plugin name that extends another with an underscore.",
   "fix": "Credit each configured name to the longest matching plugin prefix among installed plugins.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```