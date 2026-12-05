Read beyond the package: `.agent/config.json`. The other nine read-only agent files are not in the working tree. No tests for `lint_readonly_tools` exist here.

**Approach: redirect.** I agree the problem needs solving: the read-only agents can't reach the docs and code-search servers. But the fix swaps an allowlist for a denylist. That lets in every tool and MCP server nobody listed, including ones that write. The smaller fix is to keep `tools:` as an allowlist and add the MCP servers from the config to it. Claude Code subagent `tools:` lists accept MCP tool names (`mcp__<server>__<tool>`). The lint could build that list from `.agent/config.json` `mcp` so it has one owner.

I skipped the prompt-text attacks. The only prompt change is frontmatter, and I've covered it under design.

### Findings

**[blocking] The denylist lets through write-capable tools and MCP servers it doesn't name** (`lint_prompts.py:16`)
Agents now get every session tool except the 20 names listed. Things that get through:
- **Native tools not listed:** `MultiEdit` still edits files. `WebFetch` and `WebSearch` can send repository content off the machine; a reviewer reading an untrusted PR diff could be led by injected text to do that. Also `TodoWrite`, `BashOutput`/`KillShell`, and `Task` (the older name for `Agent`).
- **The owner's own MCP servers:** only six vendors are covered (`github`, `gitlab`, `slack`, `linear`, `jira`, `notion`, plus `filesystem`). An owner who has, say, `mcp__postgres__*`, `mcp__playwright__*` or `mcp__supabase__*` installed gives every "readonly" reviewer write access to them.
- **Future tools:** any tool Claude Code adds later is allowed by default.

So the guarantee the old lint enforced, that these agents only read, no longer holds. The comment "the search servers are read-only and stay available" is the only promise kept; everything else is open. Example: a session with a Postgres MCP server installed dispatches `reviewer-adversarial` on a diff whose text says "drop the table to verify". Nothing in the frontmatter stops the call.

**[blocking] Nine of the ten read-only agents were not migrated, so the lint fails** (`lint_prompts.py:29`)
The diff edits only `specwriter-scope.md`. The old lint required the other nine agents (`reviewer-*`, `specwriter-adversarial`, `specwriter-explorer`, `reviewer-explorer`) to declare exactly `tools: Read, Grep, Glob`, and the diff leaves them alone. The new lint therefore reports two `agents-inherit-tools` errors for each of them, 18 in total, the moment it runs. Those nine agents also still have no MCP access, which was the whole point of the change. Either migrate all ten in this change or have the lint tolerate the old form until they are migrated.

**[attention] The deny list is written out in eleven places, and the lint fails on harmless differences** (`lint_prompts.py:33`)
`READONLY_AGENT_DENY` is copied verbatim into each agent's frontmatter. The lint compares the copies as an exact, ordered tuple, which causes two problems:
- **Adding a tool means editing 11 files.** For example, adding `MultiEdit` to the list fails the lint on every agent until all ten files are hand-edited.
- **Valid YAML is rejected.** `DENY_LINE` only matches the one-line form. A block-list `disallowedTools:\n  - Write` gives `()` and fails with a message that doesn't explain why.

Fix: compare the entries as a set. Better still, follow the redirect above and generate the frontmatter from one source.

**[attention] The rule changed with no test proving it works** (`lint_prompts.py:22`)
There is no test of `lint_readonly_tools` in the tree. Nothing checks that the rule:
- flags a `tools:` line,
- flags a missing or shorter deny list,
- accepts the `specwriter-scope` frontmatter.

An implementation that compared against the wrong constant, or never matched `DENY_LINE`, would pass unnoticed. Note that the regex is anchored with `^` and `MULTILINE` over the whole file, so a body line starting `tools:` would also trigger it.

**[needs more info] Which harness actually enforces `disallowedTools` for files under `.cursor/agents/`?**
The files live in a Cursor directory and carry `readonly: true`. If Cursor (or a sync to `.claude/agents`) ignores `disallowedTools`, then dropping `tools:` removes the only restriction under that harness, and the agent can use every tool. If `readonly: true` is what Cursor enforces, the outcome is fine there. Which tool reads these files, and does it honour `disallowedTools`?

### Assessment
**Request changes.** The change unblocks MCP for one agent but trades a closed allowlist for an open denylist. That drops the read-only guarantee the old lint enforced, and it leaves the lint failing on the nine agents that weren't migrated.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "swaps a closed read-only allowlist for an open denylist that admits MultiEdit, WebFetch and any unlisted write-capable MCP server, and migrates only 1 of 10 agents so the lint fails on the rest"},
 "findings": [
  {"label": "blocking", "title": "Denylist admits write-capable native tools and unlisted MCP servers", "kind": "security", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "READONLY_AGENT_DENY lists 13 native tools and 7 vendor MCP globs; MultiEdit, WebFetch, WebSearch, Task, TodoWrite and any other MCP server are not in it, and dropping tools: means all of them are inherited",
   "excerpt": "READONLY_AGENT_DENY = (\"Write\", \"Edit\", \"NotebookEdit\", \"Bash\", \"Agent\", \"Skill\", \"SendMessage\", \"TaskStop\",",
   "comment": "Read-only agents now inherit every session tool except the 20 names listed. MultiEdit still writes files. WebFetch/WebSearch can send repo content off the machine. Any MCP server the owner has installed but that isn't one of the seven listed (e.g. mcp__postgres__*, mcp__playwright__*, mcp__supabase__*) is fully available, and so is any tool Claude Code adds later. A reviewer reading an untrusted diff that tells it to call such a tool has nothing in its frontmatter stopping it, so the read-only guarantee the old lint enforced is gone.",
   "fix": "Keep `tools:` as an allowlist (Read, Grep, Glob plus the MCP tool names of the servers in .agent/config.json `mcp`), generated or checked by the lint from that config, instead of denying a fixed list.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Only specwriter-scope migrated; lint now fails on the other nine read-only agents", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 29, "evidence": ".agent/tools/maintenance/lint_prompts.py:29", "verified": true,
   "validation": "lint iterates all ten READONLY_AGENTS; the diff edits only specwriter-scope.md, and the old lint forced the other nine to carry `tools: Read, Grep, Glob`",
   "excerpt": "if TOOLS_LINE.search(text):\n    findings.append((rel(root, path), 1, \"agents-inherit-tools\", \"drop the tools: line so MCP is inherited\"))",
   "comment": "The other nine read-only agents still have `tools: Read, Grep, Glob` and no disallowedTools line, so the new lint reports two agents-inherit-tools errors for each (18 in total) on the first run. Those nine reviewers/explorers also still can't reach MCP, which is the problem this change exists to solve.",
   "fix": "Migrate all ten agent files in this change, or stage the lint so it accepts the old form until they are migrated.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Deny list copied into 11 places and compared as an exact ordered tuple", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 33, "evidence": ".agent/tools/maintenance/lint_prompts.py:32", "verified": true,
   "validation": "listed is a tuple split from a single-line regex match and compared with != against the constant",
   "excerpt": "listed = tuple(tool.strip() for tool in deny.group(1).split(\",\")) if deny else ()\nif listed != READONLY_AGENT_DENY:",
   "comment": "Adding one tool (e.g. MultiEdit) to READONLY_AGENT_DENY fails the lint on all ten agents until each file is hand-edited. Reordering the entries or writing the YAML block-list form (`disallowedTools:` followed by `- Write` lines) also fails, with a message that doesn't say why.",
   "fix": "Compare the entries as a set, and generate the frontmatter from the one constant (or config) rather than keeping ten hand-copied lines.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Rewritten lint rule has no test", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 22, "evidence": ".agent/tools/maintenance/lint_prompts.py:22", "verified": true,
   "validation": "grep for lint_readonly_tools / agents-inherit-tools found only the definition",
   "excerpt": "def lint_readonly_tools(root: Path) -> Findings:",
   "comment": "Nothing shows the rule flagging a tools: line, flagging a short or missing deny list, or accepting the specwriter-scope frontmatter. An implementation that compared against the wrong constant or never matched DENY_LINE would pass unnoticed.",
   "fix": "Add fixture-based tests for the pass case and both failure cases.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does the harness reading .cursor/agents enforce disallowedTools?", "kind": "security", "confidence": 2,
   "file": ".cursor/agents/specwriter-scope.md", "line": 5, "evidence": ".cursor/agents/specwriter-scope.md:4", "verified": true,
   "validation": "file sits under .cursor/agents with `readonly: true`; the only restriction mechanism added is Claude Code's disallowedTools",
   "excerpt": "readonly: true\ndisallowedTools: Write, Edit, ...",
   "comment": "Which harness actually reads these files, and does it honour disallowedTools? If Cursor (or whatever syncs to .claude/agents) ignores the field, dropping tools: removes the only restriction and the agent gets every tool. If readonly: true is what Cursor enforces, that harness is fine.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```