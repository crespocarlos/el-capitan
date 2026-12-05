Read beyond the package: hooks/guard/shell.sh, agents/reviewer-explorer.md (hooks/lib/hook.sh and contract.json are not in the case files)

# Review of the MCP role gate hook

The gate itself does its job: it denies an MCP call from a read-only agent unless the agent's role map grants that server. The problem is the advice in the deny message. It tells the agent to do something the agent is not allowed to do, so the agent is stuck in a loop instead of reaching the owner.

Approach: endorse — a pre-tool gate keyed on `agent_type` against one role map is the right layer, and it only changes what happens on a denied call; the deny text needs fixing, not the mechanism.

## Findings

**[blocking] The deny message gives advice the agent cannot follow** — `hooks/mcp-role-gate.sh:20`
- The message says: `"Run crew-doctor.py --mcp to add $server to the role map, then call the tool again."`
- The shell guard reserves that exact command for the owner. `hooks/guard/shell.sh:16` says: `"Owner only: crew-doctor.py --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal."`
- The agents this gate targets often have no shell at all. `agents/reviewer-explorer.md:5` declares `tools: Read, Grep, Glob`.
- **Failure scenario:** reviewer-explorer calls `mcp__docs__search` and is denied. It cannot run the command it was told to run. An agent that does have a shell runs it, gets denied by the owner-only guard, and then (as instructed) calls the tool again and is denied again. Either way the agent retries or stalls, and the owner never hears that a grant is missing.
- **Fix:** give the instruction the shell guard already uses. The agent reports that `$server` is not granted to `$agent`, names the command (`crew-doctor.py --mcp`) for the owner to run in their own terminal, and carries on without the tool. It should not retry.

**[attention] A broken role map silently opens every server to every agent** — `hooks/mcp-role-gate.sh:18`
- Line 18 reads: `granted=$(jq -r ... "$roles" 2>/dev/null) || hook_allow`
- The header promises only that a *missing* map passes. A map that exists but cannot be parsed also passes, and so does a map where an agent's entry is a string instead of an array (because `.[]` on a string fails). If `jq` is not installed, everything passes too.
- **Failure scenario:** the owner hand-edits `mcp-roles.json` and leaves a trailing comma. From then on every read-only agent can call every MCP server, the error output is thrown away, and nothing says the gate is off.
- **Fix:** keep "missing map allows". For a map that exists but won't parse, either deny with a message naming the file, or at least write a warning to stderr. The cost is about one line.

**[needs more info] The hook calls helper names that I could not check** — `hooks/mcp-role-gate.sh:20`
- The new hook calls `hook_deny` and `hook_field`. `hooks/lib/hook.sh` is not in the package, and the existing shell guard calls `deny` instead (`hooks/guard/shell.sh:16`).
- **Stakes:** if `hook_deny` is not defined, every call that should be denied ends with "command not found" under `set -e`. Whether the harness treats that as a deny or an allow decides whether the gate works at all.
- Also not visible: whether `contract.json` registers this hook as a `pre_tool` hook.

## Attack groups

- **Skipped:** prompt-text attacks (no agent or prompt file changed).
- **Tests:** none ship with this hook, and none appear in the case files, so nothing shows a denied call being rejected or the deny message being acted on.

```crew-reply
{"assessment": {"word": "approve", "clause": "the gate denies ungranted MCP servers as intended, but its deny advice tells a read-only agent to run an owner-only command it cannot run, so the remediation journey must be fixed before merge"},
 "findings": [
  {"label": "blocking", "title": "Deny message tells the agent to run owner-only crew-doctor.py --mcp, which it cannot run", "kind": "correctness", "confidence": 5,
   "file": "hooks/mcp-role-gate.sh", "line": 20, "evidence": "hooks/guard/shell.sh:16", "verified": true,
   "validation": "shell.sh owner_only denies any --m* word with 'Owner only: crew-doctor.py --mcp writes the MCP role map ... the owner runs it in their own terminal'; reviewer-explorer.md:5 has tools: Read, Grep, Glob (no shell)",
   "excerpt": "case \"$word\" in --m*) deny \"Owner only: crew-doctor.py --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal.\" ;; esac",
   "comment": "The deny text says \"Run crew-doctor.py --mcp to add $server to the role map, then call the tool again.\" The agents this gate targets are read-only. reviewer-explorer has only Read, Grep and Glob, so it cannot run the command at all. An agent that has a shell runs it, and hooks/guard/shell.sh denies it as owner-only. The agent then follows \"call the tool again\" and is denied again. In both cases the agent loops or stalls, and the owner is never told a grant is missing.",
   "fix": "Match the shell guard's wording: the agent reports that $server is not granted to $agent and that the owner can add it by running crew-doctor.py --mcp in their own terminal, then continues without the tool. Do not tell it to retry.",
   "suggestion": "hook_deny \"Blocked: $agent may not call $server's tools; its MCP role map does not grant $server. Do not retry: report the missing grant, and the owner adds it by running crew-doctor.py --mcp in their own terminal. Continue without this tool.\"",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Malformed role map or missing jq silently allows every MCP server", "kind": "reliability", "confidence": 3,
   "file": "hooks/mcp-role-gate.sh", "line": 18, "evidence": "hooks/mcp-role-gate.sh:18", "verified": true,
   "validation": "jq stderr goes to /dev/null and any jq failure goes to hook_allow; the header documents only a missing map as passing",
   "excerpt": "granted=$(jq -r --arg a \"$agent\" '.[$a] // [] | .[]' \"$roles\" 2>/dev/null) || hook_allow",
   "comment": "Say the owner hand-edits ~/.agent/mcp-roles.json and leaves a trailing comma, or sets an agent's entry to a string instead of an array, or jq is not installed. jq fails, the error is thrown away, and the hook allows the call. From then on every read-only agent can call every MCP server and nothing reports it, which contradicts the header's promise that only a missing map passes.",
   "fix": "Keep 'missing map allows'. When the map exists but jq fails, deny with a message naming the unreadable file, or at least write a stderr warning.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "hook_deny/hook_field not verifiable; sibling guard uses deny", "kind": "correctness", "confidence": 2,
   "file": "hooks/mcp-role-gate.sh", "line": 20, "evidence": "hooks/guard/shell.sh:16", "verified": false,
   "validation": "hooks/lib/hook.sh is not in the case files; shell.sh calls deny, not hook_deny",
   "excerpt": "",
   "comment": "Does hooks/lib/hook.sh define hook_deny and hook_field? The sibling shell guard calls deny. If hook_deny is missing, every call that should be denied exits with 'command not found' under set -e, and whether the harness treats that as a deny or an allow decides whether the gate works at all. Also, is this hook registered as pre_tool in contract.json?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```