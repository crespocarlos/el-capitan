Read beyond the package: src/crew/harness/harness_install.py (unchanged `set_servers`). `install_blocks.config_dirs` isn't in the package, so I couldn't read it.

**Review: unregistering the MCP servers from extra config dirs during uninstall**

Approach: endorse. Uninstall should undo the extra-dir registrations by calling the same `set_servers(remove=True)` that install uses, and this change does that. But it puts a call that can raise in the middle of a teardown that cannot roll back, and there's no error handling around it.

Attack groups skipped: Prompt text (the change has no prompt files).

**Findings**

1. **[blocking] A bad `.claude.json` in any extra config dir stops uninstall partway, and every rerun stops at the same place.** `set_servers` raises `ValueError` when it can't parse the file, or when `mcpServers` is not an object (harness_install.py:16-20). Its docstring says this is on purpose. `remove_rendered` doesn't catch the error.
   - **Scenario:** a user installs with `--claude-config-dir ~/work-claude`. Later that dir's `.claude.json` is truncated (Claude Code writes it while running), or the user deletes the `mcpServers` key. They then run `install.sh --uninstall`.
   - **What goes wrong:** lines 23-25 have already deleted every link and rendered file. Line 30 then raises for `~/work-claude/.claude.json`. So:
     - entries later in the loop are never unregistered;
     - the empty-directory cleanup (lines 33-37) never runs;
     - `uninstall` never reaches `manifest_path(home).unlink` (line 45) and never prints "el-capitan uninstalled".
   - **Result:** the user gets a traceback and is left half-uninstalled. Every rerun hits the same file and raises again, so the only way out is to fix a config file they may not know uninstall reads.
   - **Why this change makes it worse:** the same risk already existed for `~/.claude.json`, but this change multiplies the files that can trigger it. Those extra dirs are also less looked-after, and one may now belong to a profile the user has abandoned.

2. **[attention] No test covers the new extra-dir path.** The package has no test showing that uninstall:
   - removes the servers from `<extra>/.claude.json`;
   - leaves the user's other `mcpServers` entries alone;
   - skips a recorded dir that no longer exists. This works today because `is_file()` returns False, but nothing pins it.

   A regression that dropped `[1:]`, or computed `extra` against the wrong `rel`, would go unnoticed.

3. **[needs more info] Is `config_dirs(home)[0]` always the default dir?** `install_blocks.config_dirs(home)[1:]` assumes the first entry is the default `~/.claude` and the rest are the extra dirs. I couldn't read `install_blocks`.
   - If index 0 can be an extra dir (for example, when install ran with only `--claude-config-dir`), that dir's `.claude.json` is never cleaned.
   - If the list also includes `home` itself, `~/.claude.json` is processed twice. That second pass is harmless, since it returns False.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the extra-dir unregistration is right, but an unparseable extra .claude.json makes set_servers raise mid-teardown, leaving uninstall half-done with the manifest kept and every retry failing the same way"},
 "findings": [
  {"label": "blocking", "title": "ValueError from an extra dir's .claude.json aborts uninstall midway and every retry fails", "kind": "reliability", "confidence": 4,
   "file": "src/crew/harness/uninstall.py", "line": 30, "evidence": "src/crew/harness/harness_install.py:14-20", "verified": true,
   "validation": "set_servers raises ValueError for invalid JSON or non-object mcpServers; remove_rendered/uninstall have no try/except, and the manifest unlink at uninstall.py:45 runs only after remove_rendered returns",
   "excerpt": "    except ValueError as error:\n        raise ValueError(f\"{path} is not valid JSON ({error})\") from error",
   "comment": "Install with `--claude-config-dir ~/work-claude`, then let that dir's `.claude.json` become unparseable (truncated by a Claude Code crash) or lose its `mcpServers` key, then run `install.sh --uninstall`. Links and rendered files are already deleted (lines 23-25). Then line 30 raises, so the remaining server entries are never unregistered, empty dirs are not removed, the manifest is not deleted, and the user sees a traceback. Each retry hits the same file and aborts again, so uninstall cannot finish until the user repairs a config file they may not know it reads.",
   "fix": "Catch ValueError around each set_servers call in the uninstall loop, print a warning naming the file and telling the user to remove the el-capitan servers by hand, and continue so the rest of uninstall and the manifest removal still happen; optionally return a non-zero exit code to report the partial cleanup.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers unregistering servers from extra config dirs", "kind": "testing", "confidence": 3,
   "file": "src/crew/harness/uninstall.py", "line": 28, "evidence": "src/crew/harness/uninstall.py:27-31", "verified": true,
   "validation": "the package contains no test file; the new extra-dir loop has no test showing it removes servers from <dir>/.claude.json, keeps other entries, or skips a missing dir",
   "excerpt": "",
   "comment": "A regression that dropped `[1:]`, built `extra` for the wrong `rel`, or removed the user's own mcpServers entries from an extra dir would pass the existing tests unnoticed, because nothing exercises uninstall with a recorded `--claude-config-dir`.",
   "fix": "Add a test that installs with one extra config dir that has its own .claude.json containing el-capitan's servers plus one user server, runs uninstall, and checks that only el-capitan's servers are gone. Add a case for a recorded dir that no longer exists, and one for a malformed file.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "config_dirs(home)[1:] assumes index 0 is always the default dir", "kind": "correctness", "confidence": 2,
   "file": "src/crew/harness/uninstall.py", "line": 28, "evidence": "src/crew/harness/uninstall.py:28", "verified": false,
   "validation": "install_blocks is not in the package, so I could not read what config_dirs returns or in what order",
   "excerpt": "",
   "comment": "Does `install_blocks.config_dirs(home)` always return the default `~/.claude` first, even when install ran only with `--claude-config-dir`? If an extra dir can be at index 0, `[1:]` skips it and its `.claude.json` keeps el-capitan's servers after uninstall, pointing at a checkout that may be gone.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```