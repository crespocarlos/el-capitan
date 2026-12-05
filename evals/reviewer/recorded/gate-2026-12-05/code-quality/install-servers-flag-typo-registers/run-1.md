Read beyond the package: install.sh (the two `harness_install servers` call sites), and a search of the case files for tests

I read the new `servers` branch in `src/crew/harness/harness_install.py:20-22` and both places in `install.sh` that call it. The verb is the right fit: it sits in the same `match` as `show`, `apply` and `diff`, takes `--dry-run` the same way, and the usage line is updated. The problem is how it reads its optional flag. Only an exact `--remove` means remove, and anything else in that slot quietly means register.

**[blocking] Any unknown third argument registers the servers instead of rejecting the call.** The pattern `["servers", file, home, *rest] if len(rest) <= 1` accepts any one extra token, and then `remove=rest == ["--remove"]` is false for every token except the exact string. So a misspelt flag (`servers "$dir/.claude.json" "$HOME" --remvoe`) or a different spelling of it (`--rm`, `remove`) adds el-capitan's servers to `.claude.json` and returns 0, which is the opposite of what the caller asked for. Uninstall then reports success, and the servers stay registered in every extra config dir. Every other verb in this `match` lists its exact arguments and falls through to the usage error otherwise. This one should do the same: match `["servers", file, home]` and `["servers", file, home, "--remove"]`, or a single `["servers", file, home, *rest] if rest in ([], ["--remove"])`. That way a bad flag returns exit 2 with the usage line.

**[attention] The new verb has no test.** The diff adds a CLI verb with two modes (register and `--remove`), and neither the diff nor the case files contain a test. A test that runs `main(["servers", tmp/.claude.json, home, "--remove"])` and checks that the server entries are gone would have caught the flag problem above. The table of cases should include `["servers", f, h, "--bogus"] → 2`, because what matters about the guard is what it rejects. Add the cases to the existing `harness_install` test file if there is one.

**Assessment:** the approach is sound. The verb is a good fit and install and uninstall call it consistently. What's left is tightening the argument match and adding a test that covers the case it should reject.

```crew-reply
{"assessment": {"word": "approve", "clause": "a per-dir servers verb called from install and uninstall is the right shape for the goal; the argument match must reject unknown flags and needs a test"},
 "findings": [
  {"label": "blocking", "title": "Unknown third argument to `servers` silently registers instead of failing", "kind": "correctness", "confidence": 5,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "src/crew/harness/harness_install.py:20", "verified": true,
   "validation": "pattern accepts any single extra token via *rest with len(rest) <= 1; remove is true only for the exact string '--remove', so every other token takes the register path and returns 0",
   "excerpt": "case [\"servers\", file, home, *rest] if len(rest) <= 1:  # <dir>/.claude.json of an extra config dir\n    servers = json.loads(adapters.crew_servers(Path(home), claude_code.ID))\n    set_servers(Path(file), servers, remove=rest == [\"--remove\"], fs=fs)",
   "comment": "`harness_install servers <dir>/.claude.json $HOME --remvoe` (or `--rm`, `remove`) matches this case, computes remove=False, and adds el-capitan's MCP servers to the file with exit 0. An uninstall carrying a misspelt flag therefore registers the servers it was meant to remove and reports success. The other verbs list their exact arguments and fall through to the usage error.",
   "fix": "Match the two accepted forms explicitly so any other token falls through to the usage message with exit 2.",
   "suggestion": "            case [\"servers\", file, home, *rest] if rest in ([], [\"--remove\"]):  # <dir>/.claude.json of an extra config dir",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "New `servers` verb ships with no test of register, remove, or rejected flag", "kind": "testing", "confidence": 3,
   "file": "src/crew/harness/harness_install.py", "line": 20, "evidence": "src/crew/harness/harness_install.py:20", "verified": true,
   "validation": "the diff touches only harness_install.py; a glob for *test* in the case files found nothing",
   "excerpt": "", 
   "comment": "The verb adds two modes and a flag parser with no test. A test table over main() cases ([servers f h] → entries present, [servers f h --remove] → entries absent, [servers f h --bogus] → exit 2 and file unchanged) would have caught the misspelt-flag registration above. As shipped, a regression that inverts or ignores --remove passes CI.",
   "fix": "Add one parametrised case table to the existing harness_install tests, using a temp .claude.json.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```