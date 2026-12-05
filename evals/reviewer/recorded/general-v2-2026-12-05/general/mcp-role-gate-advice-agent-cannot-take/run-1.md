Read beyond the package: hooks/guard/shell.sh, agents/reviewer-explorer.md (I could not read `hooks/lib/hook.sh` because it is not in the case files)

**Approach:** endorse. A pre-tool hook that checks `mcp__<server>__*` calls against a role map is the right tool for this. The bug is in the denial message, not in the mechanism.

I checked behaviour (edge inputs and fail-open paths), code, design and user flow. I skipped the prompt-text attacks: the diff only touches the agent file indirectly, and it has no instructions to check.

## Findings

**[blocking] The denial tells the agent to run a command it can never run**
`hooks/mcp-role-gate.sh:20` says: "Run crew-doctor.py --mcp to add $server to the role map, then call the tool again."
- **Blocked by the shell guard.** `hooks/guard/shell.sh:16` denies any `--m*` word with "Owner only: crew-doctor.py --mcp writes the MCP role map … report the fix, and the owner runs it in their own terminal."
- **Some agents have no shell at all.** `reviewer-explorer` has `tools: Read, Grep, Glob` and no Bash, so it can't even try.
- **What goes wrong:** say `reviewer-explorer` calls `mcp__github__get_pr`. It is denied and told to run the doctor. If it has a shell, it tries and is denied by the owner-only rule. If it doesn't, it can't act on the advice. Either way the agent wastes turns, may retry the MCP call (since the message says "then call the tool again"), or tells the user it fixed something it didn't.
- The two hooks give opposite instructions about the same command.
- **Fix:** say the owner must grant it, for example: "report that the owner should run `crew-doctor.py --mcp` in their own terminal to grant $server to $agent; do not retry."

**[attention] A broken or wrongly shaped role map lets every call through**
`jq … "$roles" 2>/dev/null) || hook_allow`
- If `mcp-roles.json` is cut off partway through a write, hand-edited badly, or maps an agent to a string instead of an array, jq fails and every agent can call every server again, with no message.
- The header only promises to allow calls when the map is *missing*. Failing open on a corrupt map quietly removes the protection this change adds.
- **Fix:** deny, with a message saying the map is unreadable and the owner should re-run the doctor.

**[attention] The gate applies to every agent type, not only read-only ones**
- The header says "a read-only agent calls only the MCP servers its role map grants". But the code denies any `agent_type` that has a role map but no entry in it: `.[$a] // []` gives an empty list, so the call is denied.
- **What goes wrong:** if the doctor only writes entries for read-only agents, then a write-capable subagent such as an implementer calling `mcp__github__*` is blocked, which nobody asked for.
- I couldn't see what the doctor writes, which is why this is confidence 3.
- **Fix:** allow agent types the map doesn't list, or make sure the doctor writes an entry for every agent.

**[attention] (existing code) The owner-only shell check is too broad**
- `case "$word" in --m*)` matches any word starting with `--m`, not just `crew-doctor.py --mcp`.
- **What goes wrong:** `git commit --message "x"` or `grep --max-count 1 foo` is denied as "Owner only: crew-doctor.py --mcp …".
- This change now leans on that rule as the barrier around the role map, so the overreach matters more.

```crew-reply
{"assessment": {"word": "approve", "clause": "the server gate itself is the right mechanism and correctly parses mcp__server__tool; the denial advice is wrong and the corrupt-map path fails open"},
 "findings": [
  {"label": "blocking", "title": "Deny message tells the agent to run crew-doctor.py --mcp, which the shell guard makes owner-only and explorer agents cannot run", "kind": "correctness", "confidence": 5,
   "file": "hooks/mcp-role-gate.sh", "line": 20, "evidence": "hooks/guard/shell.sh:16", "verified": true,
   "validation": "shell.sh owner_only denies any --m* word with 'Owner only: crew-doctor.py --mcp writes the MCP role map ... the owner runs it in their own terminal'; reviewer-explorer.md has tools: Read, Grep, Glob (no shell)",
   "excerpt": "case \"$word\" in --m*) deny \"Owner only: crew-doctor.py --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal.\" ;; esac",
   "comment": "reviewer-explorer calls mcp__github__get_pr, is denied, and is told \"Run crew-doctor.py --mcp to add github to the role map, then call the tool again.\" If the agent has a shell, the shell guard denies that command as owner-only. If it has no shell (reviewer-explorer has only Read, Grep and Glob), it cannot act on the advice. Either way it wastes turns, retries the MCP call, or tells the user it fixed something it didn't. The two hooks give opposite instructions about the same command.",
   "fix": "Say the owner must grant it: report that the owner should run crew-doctor.py --mcp in their own terminal to grant the server to this agent, and do not retry the call.",
   "suggestion": "hook_deny \"Blocked: $agent may not call $server's tools; its MCP role map does not grant $server. Do not retry: report that the owner must run crew-doctor.py --mcp in their own terminal to grant $server to $agent.\"",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Unreadable or malformed role map fails open and allows every MCP call", "kind": "security", "confidence": 4,
   "file": "hooks/mcp-role-gate.sh", "line": 18, "evidence": "hooks/mcp-role-gate.sh:18", "verified": true,
   "validation": "jq errors (invalid JSON, or a non-array value under .[$a]) go to `|| hook_allow` with stderr discarded",
   "excerpt": "granted=$(jq -r --arg a \"$agent\" '.[$a] // [] | .[]' \"$roles\" 2>/dev/null) || hook_allow",
   "comment": "If mcp-roles.json is cut off by an interrupted doctor write, or a hand edit maps an agent to a string (\"reviewer-explorer\": \"github\"), jq fails and every read-only agent can call every MCP server again, with no message. The header only promises to allow calls when the map is missing, not when it is corrupt.",
   "fix": "Deny when the map exists but can't be parsed, with a message saying the map is unreadable and the owner should re-run the doctor.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Gate denies all MCP to any agent type the map doesn't list, not only read-only agents", "kind": "correctness", "confidence": 3,
   "file": "hooks/mcp-role-gate.sh", "line": 18, "evidence": "hooks/mcp-role-gate.sh:2", "verified": true,
   "validation": "header says 'a read-only agent calls only the MCP servers its role map grants', but the code never checks read-only status; `.[$a] // []` gives an empty grant for unlisted agents",
   "excerpt": "", "comment": "If crew-doctor --mcp writes entries only for read-only agents, a write-capable subagent (for example an implementer calling mcp__github__create_pr) gets an empty grant list and is denied every MCP tool. That is a regression nobody asked for, and the header says it shouldn't happen.",
   "fix": "Allow agent types that are absent from the map (use `has($a)`), or make sure the doctor writes an entry for every agent type.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Owner-only shell check matches any --m* flag, not only crew-doctor.py --mcp", "kind": "correctness", "confidence": 4,
   "file": "hooks/guard/shell.sh", "line": 16, "evidence": "hooks/guard/shell.sh:16", "verified": true,
   "validation": "pattern is `--m*` applied to every word of any command",
   "excerpt": "case \"$word\" in --m*) deny \"Owner only: crew-doctor.py --mcp ...",
   "comment": "`git commit --message x` or `grep --max-count 1 foo` is denied with a message about crew-doctor.py --mcp, which confuses the agent. The new gate now relies on this rule as the barrier around the role map.",
   "fix": "Match only when the command calls crew-doctor.py and the word is exactly --mcp.",
   "suggestion": "", "hunks": [], "preexisting": true}
 ]}
```