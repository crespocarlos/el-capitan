Read beyond the package: hooks/guard/shell.sh, agents/reviewer-explorer.md

**Assessment: request-changes.** The gate denies the call as intended. The deny message, though, tells the agent to fix the problem with a command it cannot run, then to retry. So the agent gets an instruction it can't follow instead of a way forward.

The people affected are read-only subagents such as `reviewer-explorer` (`tools: Read, Grep, Glob`, `readonly: true`) that reach for an MCP tool their role map doesn't grant. The owner only learns about it if the agent reports it.

Criteria: 1 satisfied, 0 partially satisfied, 1 contradicted, 0 unverified
- Deny a call to a server the role map doesn't grant: **satisfied** (`hooks/mcp-role-gate.sh:19-20`).
- Tell the agent how to get the server granted: **contradicted**. The advice names a step the agent is barred from taking (finding 1).

1. **[blocking] The deny message tells the agent to run an owner-only command, then retry.**
   - **What the message says:** `hooks/mcp-role-gate.sh:20` says "Run crew-doctor.py --mcp to add $server to the role map, then call the tool again."
   - **Why the agent can't follow it:**
     - The shell guard denies any command containing `--m*`: "Owner only: crew-doctor.py --mcp writes the MCP role map … report the fix, and the owner runs it in their own terminal." (`hooks/guard/shell.sh:16`)
     - Read-only agents like `reviewer-explorer` have no shell tool at all.
   - **What happens:** the agent calls `mcp__docs__search` and is denied. It then either tries `crew-doctor.py --mcp` and is denied again, or has no way to run it. Following "call the tool again", it retries the MCP call and is denied a third time. Each step costs a tool call from a fixed budget, and the owner, the one person who can fix it, is never told.
   - **Fix:** make the message match the shell guard's wording. Tell the agent to report that `$server` isn't granted to `$agent`, and say the owner runs `crew-doctor.py --mcp` in their own terminal. Remove "then call the tool again".

2. **[attention] The deny message doesn't say how to carry on without the server.**
   - The guidance agents already follow says a read-only agent that can't reach a code-search server should use text search and record `code search unreachable: used text search`. A docs claim it can't check gets marked `unverified (docs server unreachable)`.
   - The deny text gives no such next step. A denied agent may stop, or drop the lookup with no note, so the reader can't tell the results weren't ranked or a claim wasn't checked.
   - **Fix:** add one clause, for example "continue with Read/Grep/Glob and note the server as unreachable in your output."

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the gate denies correctly, but its remedy tells a read-only agent to run an owner-only command it cannot run and then retry, so the promised 'how to get it granted' guidance leaves the agent stuck instead of reaching the owner"},
 "findings": [
  {"label": "blocking", "title": "Deny message tells the agent to run owner-only crew-doctor.py --mcp and retry", "kind": "correctness", "confidence": 5,
   "file": "hooks/mcp-role-gate.sh", "line": 20, "evidence": "hooks/guard/shell.sh:16", "verified": true,
   "validation": "shell guard denies any command word matching --m* as owner-only; reviewer-explorer has only Read, Grep, Glob and readonly: true",
   "excerpt": "case \"$word\" in --m*) deny \"Owner only: crew-doctor.py --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal.\" ;; esac",
   "comment": "A read-only agent calling an ungranted MCP tool is told to 'Run crew-doctor.py --mcp ... then call the tool again'. It cannot: the shell guard denies --mcp as owner-only, and agents like reviewer-explorer have no shell tool. The agent either hits a second deny or can't act, then retries the MCP call and is denied again. Each step costs a tool call from its fixed budget, and the owner, the only person who can grant the server, is never told.",
   "fix": "Tell the agent to report that $server is not granted to $agent and say the owner runs crew-doctor.py --mcp in their own terminal; drop 'then call the tool again'.",
   "suggestion": "hook_deny \"Blocked: $agent may not call $server's tools; its MCP role map does not grant $server. Do not retry. Report this in your output; the owner runs crew-doctor.py --mcp in their own terminal to grant it.\"",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Deny message gives no next step for carrying on without the server", "kind": "documentation", "confidence": 3,
   "file": "hooks/mcp-role-gate.sh", "line": 20, "evidence": "hooks/mcp-role-gate.sh:20", "verified": true,
   "validation": "deny text names only the grant remedy, not the text-search fallback or the unreachable note the lookups guidance expects",
   "excerpt": "hook_deny \"Blocked: $agent may not call $server's tools; its MCP role map does not grant $server. Run crew-doctor.py --mcp to add $server to the role map, then call the tool again.\"",
   "comment": "Once denied, an agent mid-review gets no instruction to fall back to Read/Grep/Glob and record 'code search unreachable: used text search' or 'unverified (docs server unreachable)'. It may stop, or drop the lookup with no note, so the reader can't tell the results weren't ranked or a claim wasn't checked.",
   "fix": "Add a clause such as 'continue with Read/Grep/Glob and note the server as unreachable in your output'.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```