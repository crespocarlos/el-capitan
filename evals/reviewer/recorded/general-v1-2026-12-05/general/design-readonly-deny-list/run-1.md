Read beyond the package: none. The package holds only `lint_prompts.py`, `specwriter-scope.md` and `.agent/config.json`.

Approach: redirect — switching to a deny list makes "read-only" a list that must name every tool that writes. Keep an allow list instead (`Read, Grep, Glob` plus the docs and code-search MCP servers named in `.agent/config.json`), and have the lint build it from that config.

## Findings

**[blocking] Read-only agents now get every tool the deny list doesn't name** (`lint_prompts.py:16`, confidence 4)
Before this change, the 10 agents in `READONLY_AGENTS` could use only `Read, Grep, Glob`. Now they inherit every tool in the session except the 20 entries in `READONLY_AGENT_DENY`. The only servers the change sets out to add are the four in `.agent/config.json`: `"docs": ["docs-internal", "docs-public"]` and `"code_search": ["plugin_codeindex_codeindex", "code-search"]`.

Scenario: an owner adds an MCP server that can write (`mcp__postgres__*`, a browser or deploy server, any plugin server), or Claude Code ships a new built-in tool. Every reviewer, explorer and spec critic gets it without anyone touching these files. The lint still passes, because it checks the deny list against itself, not against what the session actually provides. Built-in tools the list already misses: `WebFetch`/`WebSearch` can send repository content out, and `TodoWrite` changes session state.

The reason given in the code, "an explicit `tools:` list shuts every MCP server out", overstates the problem. A subagent's `tools:` list can name MCP tools (`mcp__<server>__...`), so it only shuts out servers it doesn't list.

Fix: keep the `tools:` allow list and add the MCP servers from `config.json` `mcp.docs` and `mcp.code_search`. Have the lint read that config so the allowed servers have one owner.

**[needs more info] Only 1 of the 10 agents the lint checks was changed** (`.cursor/agents/specwriter-scope.md:5`, confidence 3)
`lint_readonly_tools` checks all 10 stems in `READONLY_AGENTS`, but the diff changes only `specwriter-scope.md`. The summary says the agents "now drop `tools:`", yet the other nine files are neither in the diff nor in the package.

Question: were the other nine changed in a separate commit? If they weren't, each one still has `tools: Read, Grep, Glob` and no `disallowedTools`, so the lint reports two `agents-inherit-tools` errors per file (18 in total) and fails as soon as this lands.

**[nit] Both checks search the whole file, not just the frontmatter** (`lint_prompts.py:29`, confidence 4)
`TOOLS_LINE` and `DENY_LINE` use `re.MULTILINE` across the whole prompt. If an agent's body has a line that starts with `tools:` (for example, an instruction that shows frontmatter), the new rule rejects it. Likewise, a `disallowedTools:` line in the body can satisfy the check while the real frontmatter has none. The cost is a lint result that is wrong in either direction. Limiting the search to the text between the `---` markers fixes it.

**Groups skipped:**
- User flow: this changes agent configuration only, and nobody sees new output.
- Prompt text: the only change to the agent file is in the frontmatter, and the body ("never edit") is unchanged.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "Switching from an allow list to a deny list makes the read-only guarantee depend on listing every tool that writes; an allow list built from the MCP servers in config.json would add docs and code search without that risk."},
 "findings": [
  {"label": "blocking", "title": "Read-only agents now get every tool the deny list doesn't name", "kind": "security", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "READONLY_AGENT_DENY names 13 built-in tools and 7 MCP server wildcards; the lint only compares each agent against this tuple, and .agent/config.json lists the four servers that are meant to be added (docs-internal, docs-public, plugin_codeindex_codeindex, code-search).",
   "excerpt": "READONLY_AGENT_DENY = (\"Write\", \"Edit\", \"NotebookEdit\", \"Bash\", \"Agent\", \"Skill\", \"SendMessage\", \"TaskStop\",",
   "comment": "Before this change the 10 read-only agents could use only Read, Grep and Glob; now they inherit every session tool except these 20 entries. If an owner adds an MCP server that can write (mcp__postgres__*, a browser or deploy server, a plugin server), or Claude Code ships a new built-in tool, every reviewer, explorer and spec critic gets it and the lint still passes, because it checks the list against itself, not against what the session provides. WebFetch/WebSearch (can send repository content out) and TodoWrite are already missing from the list. A subagent's tools: list can name MCP tools, so it only shuts out servers it doesn't list.",
   "fix": "Keep a tools: allow list of Read, Grep, Glob plus the MCP servers in .agent/config.json mcp.docs and mcp.code_search, and have the lint build the expected list from that config so the allowed servers have one owner.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Only 1 of the 10 agents the lint checks was changed", "kind": "correctness", "confidence": 3,
   "file": ".cursor/agents/specwriter-scope.md", "line": 5, "evidence": ".agent/tools/maintenance/lint_prompts.py:10", "verified": true,
   "validation": "READONLY_AGENTS lists 10 stems; the diff and the package contain only specwriter-scope.md.",
   "excerpt": "READONLY_AGENTS = (\"reviewer-adversarial\", \"reviewer-architecture\", \"reviewer-code-quality\", \"reviewer-product-flow\",",
   "comment": "Were the other nine agent files (reviewer-adversarial, reviewer-architecture, ..., reviewer-explorer) changed in a separate commit? If they weren't, each still has tools: Read, Grep, Glob and no disallowedTools, so lint_readonly_tools reports two agents-inherit-tools errors per file (18 in total) and fails as soon as this lands.",
   "fix": "Apply the same frontmatter to all agents in READONLY_AGENTS in this change.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Both checks search the whole file, not just the frontmatter", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 29, "evidence": ".agent/tools/maintenance/lint_prompts.py:7", "verified": true,
   "validation": "TOOLS_LINE and DENY_LINE use re.MULTILINE across the whole prompt text.",
   "excerpt": "TOOLS_LINE = re.compile(r\"^tools:[ \\t]*(.*)$\", re.MULTILINE)",
   "comment": "A body line that starts with tools: (for example, an instruction that shows frontmatter) is rejected by the new rule, and a disallowedTools: line in the body can satisfy the check while the real frontmatter has none. The cost is a lint result that is wrong in either direction.",
   "fix": "Limit the search to the text between the opening and closing --- markers.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```