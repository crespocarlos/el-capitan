Read beyond the package: install.sh (its install and uninstall loops); searched for `set_servers`/`crew_servers` definitions and for tests that mention `servers` (none found).

Approach: endorse — using the existing `harness_install` CLI to write each extra config dir's `.claude.json` is the right place, and it reuses `adapters.crew_servers` as the one source of the server list. The bugs are in how the arguments are parsed.

Attack groups skipped: Prompt text, because the change has no prompt files.

**[blocking] Any unknown fourth argument registers the servers instead of failing.** The pattern `case ["servers", file, home, *rest] if len(rest) <= 1` accepts any single extra token, and `remove=rest == ["--remove"]` treats every token other than the exact `--remove` as "install".
- **Scenario:** an uninstall script or an operator runs `harness_install servers ~/.claude-work/.claude.json ~ --remov`. It could also be `-r` or `--uninstall`. The command writes el-capitan's MCP servers into that `.claude.json` and exits 0. The user asked for removal, got the opposite, and was told it worked.
- **Fix:** match the two valid forms explicitly, `case ["servers", file, home]` and `case ["servers", file, home, "--remove"]`. Anything else then falls through to the usage message and exit 2.

**[attention] Uninstall ignores a failed removal.** On install, a failure prints `|| warn "MCP servers not registered in $dir"`. The uninstall loop (`install.sh:8`) has no such handler.
- **Scenario:** a recorded config dir has a malformed `.claude.json`. `harness_install` exits 2 with only `harness_install: <error>`. If the script runs under `set -e`, uninstall aborts partway with the remaining dirs untouched. If it doesn't, uninstall finishes and doesn't say that dir still has the servers registered.
- **Fix:** add `|| warn "MCP servers not removed from $dir"` so the operator knows which file to clean up by hand.

**[attention] No test covers the new verb.** Nothing under tests mentions `servers`, so nothing checks that `--remove` removes or that an unknown flag is rejected. A test that passes `--remove` and checks the servers are gone, plus one that passes a misspelt flag and expects exit 2, would have caught the first finding.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "right mechanism and owner, but the argument match treats any unrecognised fourth token as install, so a mistyped --remove silently registers servers and reports success"},
 "findings": [
  {"label": "blocking", "title": "servers verb treats any unknown fourth argument as install", "kind": "correctness", "confidence": 5,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "src/crew/harness/harness_install.py:20", "verified": true,
   "validation": "pattern `[\"servers\", file, home, *rest] if len(rest) <= 1` with `remove=rest == [\"--remove\"]` accepts any single extra token and maps it to remove=False",
   "excerpt": "case [\"servers\", file, home, *rest] if len(rest) <= 1:\n    servers = json.loads(adapters.crew_servers(Path(home), claude_code.ID))\n    set_servers(Path(file), servers, remove=rest == [\"--remove\"], fs=fs)",
   "comment": "Running `harness_install servers <dir>/.claude.json ~ --remov` (or `-r`, `--uninstall`) matches this case, sets remove=False, writes el-capitan's MCP servers into the file and exits 0. The caller asked for removal, got registration, and was told it worked.",
   "fix": "Match the two valid forms explicitly so any other token falls through to the usage message and exit 2.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "uninstall loop does not report a failed server removal", "kind": "reliability", "confidence": 3,
   "file": "install.sh", "line": 8, "evidence": "install.sh:8", "verified": true,
   "validation": "install line 3 has `|| warn \"MCP servers not registered in $dir\"`; uninstall line 8 has no handler",
   "excerpt": "", "comment": "When a recorded dir's .claude.json is malformed, harness_install exits 2 with only `harness_install: <error>`. Under set -e the uninstall aborts with the remaining dirs untouched. Without set -e it finishes and never says that dir still has the servers registered.",
   "fix": "Append `|| warn \"MCP servers not removed from $dir\"` to match the install loop.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "no test exercises the servers verb or its --remove flag", "kind": "testing", "confidence": 3,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "Grep for `servers` in **/test* returned no files", "verified": true,
   "validation": "no test file mentions servers", "excerpt": "",
   "comment": "Because nothing tests the verb, the misspelt-flag bug (any unknown token treated as install) passes unnoticed. A test that runs `--remove` and checks the servers are gone, plus one that passes a misspelt flag and expects exit 2, would catch it.",
   "fix": "Add CLI tests for install, --remove, and a rejected unknown flag.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```