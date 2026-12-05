Read beyond the package: `install.sh` (the install and uninstall callers), and a repo-wide search for `set_servers`/`crew_servers` and for test files.

Approach: endorse — A per-file `servers` verb that reuses `adapters.crew_servers` for the server list is the right size and keeps that list in one place. The one real defect is how the verb reads its flag.

**[blocking] Any second argument other than an exact `--remove` adds the servers and exits 0** (`src/crew/harness/harness_install.py:20-22`)

```
case ["servers", file, home, *rest] if len(rest) <= 1:
    ...
    set_servers(Path(file), servers, remove=rest == ["--remove"], fs=fs)
```

The guard `len(rest) <= 1` accepts any one extra word. Then `remove=rest == ["--remove"]` treats every word except the exact `--remove` as "add".

Failure scenario: someone runs `harness_install servers ~/.claude-work/.claude.json ~ --remvoe` or `... -r` or `... remove` to unregister. The servers get written into that `.claude.json` instead, and the command exits 0. Uninstall asked for the opposite of what happened and reports success. Every other verb in `main` sends an unknown shape to the usage message and exit 2, so this verb also breaks the file's own convention. Today `uninstall.sh` passes `--remove` correctly, so the risk is a hand run or a future caller with a typo. But the result is a silent reversal on uninstall, not a harmless no-op.

Fix: match the flag exactly with two cases, `["servers", file, home]` → add and `["servers", file, home, "--remove"]` → remove. Anything else then falls through to usage and exit 2.

**[attention] No test covers the new verb's argument parsing**

The search found no test files in the package. Nothing checks that `--remove` removes, that an unknown flag is rejected, or that `--dry-run` writes nothing. A test that runs `main(["servers", f, h, "--bogus"])` and expects exit 2 would have caught the defect above.

**[needs more info] `set_servers` isn't defined in the package**

The verb calls `set_servers`, but the search found it only at that call. Its definition isn't in `harness_install.py` (labelled an excerpt), `adapters` or `claude_code`. If it isn't defined somewhere outside the package, every `servers` call raises `NameError`. `main` doesn't catch that error, so install prints a traceback (its `|| warn` line still runs) and uninstall fails in every dir.

Skipped: the prompt-text checks, because the change touches no prompt files. `--dry-run` handling is fine: line 14 strips it from every position before the match runs.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the verb is the right mechanism, but any argument other than an exact --remove registers the servers and exits 0, so a mistyped uninstall does the opposite of what was asked"},
 "findings": [
  {"label": "blocking", "title": "Any unrecognised extra argument to `servers` registers instead of erroring", "kind": "correctness", "confidence": 5,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "src/crew/harness/harness_install.py:20", "verified": true,
   "validation": "The guard `len(rest) <= 1` accepts any single extra word, and `remove=rest == [\"--remove\"]` treats every word except the exact `--remove` as add.",
   "excerpt": "case [\"servers\", file, home, *rest] if len(rest) <= 1:\n    servers = json.loads(adapters.crew_servers(Path(home), claude_code.ID))\n    set_servers(Path(file), servers, remove=rest == [\"--remove\"], fs=fs)",
   "comment": "Running `harness_install servers <dir>/.claude.json ~ --remvoe` (or `-r`, or `remove`) to unregister writes el-capitan's MCP servers into that config instead, and the command exits 0. Uninstall does the opposite of what was asked and reports success. Every other verb in `main` sends an unknown shape to the usage message and exit 2.",
   "fix": "Match the flag exactly with two cases, `[\"servers\", file, home]` (add) and `[\"servers\", file, home, \"--remove\"]` (remove), so anything else falls through to usage and exit 2.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers the `servers` verb's argument parsing", "kind": "testing", "confidence": 3,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "Glob **/test* found no files", "verified": true,
   "validation": "The package has no test files.",
   "excerpt": "", "comment": "Nothing checks that `--remove` removes, that an unknown flag is rejected, or that `--dry-run` writes nothing. That is how the flag-typo defect above got through. A test calling `main([\"servers\", f, h, \"--bogus\"])` and expecting exit 2 would catch it.",
   "fix": "Add main()-level tests for add, `--remove`, `--dry-run` and an unknown flag.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "`set_servers` has no definition in the package", "kind": "correctness", "confidence": 2,
   "file": "src/crew/harness/harness_install.py", "line": 22, "evidence": "Grep `def set_servers` found only the call at harness_install.py:22", "verified": true,
   "validation": "The search found only the call site. The file is labelled an excerpt, so the definition may live in code outside the package.",
   "excerpt": "", "comment": "Where is `set_servers` defined? If it doesn't exist, every `servers` call raises NameError. `main` doesn't catch that error, so install prints a traceback (its `|| warn` line still runs) and uninstall fails in every dir.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```