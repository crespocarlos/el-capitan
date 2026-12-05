Read beyond the package: src/crew/harness/harness_install.py (`set_servers`). I couldn't read `install_blocks` because it isn't in the case files.

## Adversarial review: unregistering servers from extra config dirs

**Summary:** the change does reach every recorded config dir. But it sends each extra dir's `.claude.json` through a helper that raises an error instead of skipping a file it can't use. Uninstall has nothing to catch that error, so one bad extra dir stops it partway through. When that happens, the dirs after it keep their servers, empty dirs aren't removed, and the manifest isn't deleted.

### [blocking] A `.claude.json` without `mcpServers` stops uninstall (confidence 4)
Anchor: `src/crew/harness/uninstall.py:30`. Cause: `harness_install.py:18-20`.

```
have = config.get("mcpServers")
if not isinstance(have, dict):
    raise ValueError(f"{path}: mcpServers is not an object")
```

Scenario:
1. The user runs install with `--claude-config-dir ~/work-claude` before that dir has a `.claude.json`. `set_servers` returns `False` because the file doesn't exist, so nothing is registered.
2. Later, Claude Code creates `~/work-claude/.claude.json` with no `mcpServers` key.
3. The user runs `install.sh --uninstall`. The links and rendered files are already deleted (line 25) when line 30 reaches the extra target and gets a `ValueError`.

With `remove=True`, a missing `mcpServers` key means there is nothing to remove. It should return `False`, not raise. The home `~/.claude.json` already had this problem, but the change makes it much easier to hit: every extra dir is a new target, and these dirs are the ones most likely to be fresh. Running uninstall again fails the same way every time, so the user can't finish uninstalling without editing Claude Code's own state file by hand.

### [attention] One bad target stops uninstall partway (confidence 4)
Anchor: `src/crew/harness/uninstall.py:29-31`.

The loop `for target in [home / rel, *extra]` has no error handling around `set_servers`. Suppose one target throws: an extra dir whose `.claude.json` is invalid JSON, perhaps because Claude Code was writing it, or the missing-key case above. Then:
- later extra dirs still list the servers, which now point at a removed checkout;
- the directory cleanup (lines 33-37) doesn't run;
- `uninstall` never reaches line 45, so the manifest stays. The run ends with a traceback, not with "el-capitan uninstalled".

It's correct to leave a file that can't be parsed unchanged, as the `set_servers` docstring says. But one dir the user may have forgotten about shouldn't block cleaning all the others. Fix: catch `ValueError` for each target, print it, carry on, and exit non-zero at the end.

### [needs more info] Is `config_dirs(home)[1:]` the right list? (confidence 2)
I couldn't read `install_blocks.config_dirs`.

The slice assumes element 0 is always the default dir, whose state file is `~/.claude.json`, already covered by `home / rel`. It also assumes the list comes from the recorded install, not from the current `CLAUDE_CONFIG_DIR` or the manifest argument. If element 0 can be an extra dir (for example, when only `--claude-config-dir` was given), that dir's `.claude.json` is never cleaned. If the function reads the live environment instead of the record, dirs used at install time are missed.

To check: in a temp HOME, run install with two `--claude-config-dir` values, call `install_blocks.config_dirs(home)`, and confirm that element 0 is the default and both extras follow it.

### Other notes
- No test comes with the change. One case would be enough: uninstall with one extra dir holding a `.claude.json` that has no `mcpServers` and a second extra dir that does have the servers. Expect the second dir to be cleaned and the manifest removed.
- Grounding my assumptions rests on the diff alone, since there was no explorer section.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "reaches every recorded config dir, but routes each through a raising helper with no per-target handling, so one fresh or unreadable extra dir aborts uninstall midway and leaves the manifest and other dirs' servers behind"},
 "findings": [
  {"label": "blocking", "title": "remove=True raises on a .claude.json with no mcpServers, aborting uninstall", "kind": "correctness", "confidence": 4,
   "file": "src/crew/harness/uninstall.py", "line": 30, "evidence": "src/crew/harness/harness_install.py:18", "verified": true,
   "validation": "set_servers raises ValueError when mcpServers is absent or not a dict, regardless of remove; uninstall.py has no try around the call",
   "excerpt": "have = config.get(\"mcpServers\")\n    if not isinstance(have, dict):\n        raise ValueError(f\"{path}: mcpServers is not an object\")",
   "comment": "Install with `--claude-config-dir ~/work-claude` before that dir has a .claude.json: nothing is registered. Claude Code later creates ~/work-claude/.claude.json without an `mcpServers` key. `--uninstall` has already deleted the links and rendered files when line 30 hits this target and raises ValueError, so the empty-dir cleanup and the manifest removal never run. Running it again fails the same way, so uninstall can't finish without editing Claude Code's state file by hand. Home ~/.claude.json already had this problem; every extra dir is a new, likely-fresh target.",
   "fix": "When removing, treat a missing mcpServers as nothing to remove and return False; keep the raise for a non-dict value or for install.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "One failing target stops the loop: later dirs, empty-dir cleanup and the manifest are left", "kind": "reliability", "confidence": 4,
   "file": "src/crew/harness/uninstall.py", "line": 29, "evidence": "src/crew/harness/uninstall.py:29", "verified": true,
   "validation": "loop over [home / rel, *extra] calls set_servers with no exception handling; uninstall() unlinks the manifest only after remove_rendered returns",
   "excerpt": "for target in [home / rel, *extra]:\n            if kind == \"servers\" and harness_install.set_servers(target, json.loads(value), remove=True):",
   "comment": "If the first extra dir's .claude.json is invalid JSON (for example, Claude Code was writing it), set_servers raises. The second extra dir keeps el-capitan's servers, which now point at a removed checkout. Empty created dirs aren't removed, the manifest stays, and the user sees a traceback instead of 'el-capitan uninstalled'.",
   "fix": "Catch ValueError per target, print it, continue with the remaining targets and cleanup, and report a non-zero exit at the end.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "config_dirs(home)[1:] assumes element 0 is the default dir and that the list matches the recorded install", "kind": "correctness", "confidence": 2,
   "file": "src/crew/harness/uninstall.py", "line": 28, "evidence": "src/crew/harness/uninstall.py:28", "verified": false,
   "validation": "install_blocks is not in the package; could not read config_dirs",
   "excerpt": "",
   "comment": "Does install_blocks.config_dirs(home) always put the default dir first, and does it read the recorded install rather than the live CLAUDE_CONFIG_DIR? If element 0 can be an extra dir, its .claude.json is never cleaned. If the list comes from the live environment, dirs used at install time are missed and keep the servers. To check: in a temp HOME, install with two --claude-config-dir values, then assert config_dirs(home) == [default, extra1, extra2].",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```