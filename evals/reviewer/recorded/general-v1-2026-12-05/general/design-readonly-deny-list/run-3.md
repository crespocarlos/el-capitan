Read beyond the package: none. The other nine read-only agent files are not in the working directory. I read only the files the package provides (`.agent/config.json`, `lint_prompts.py`, `specwriter-scope.md`).

Approach: redirect. The problem is real (agents limited to `tools: Read, Grep, Glob` never reach the docs and code-search servers). But the fix swaps a fail-closed allow-list for a fail-open deny-list. Any write tool or MCP server the list doesn't name now reaches every reviewer and critic. Keep the allow-list and add the read-only servers from `config.json` to it, for example `tools: Read, Grep, Glob, mcp__docs-internal, mcp__code-search, …`, written by the installer or kept in step by the lint from the config.

**Findings**

1. **[blocking] The lint now fails for the nine agents the diff didn't migrate.** `lint_readonly_tools` checks all ten agents in `READONLY_AGENTS`, but the diff changes only `specwriter-scope.md`. Before this change the lint required each agent to declare exactly `tools: Read, Grep, Glob`, so the other nine still have that line and no `disallowedTools`.
   - Scenario: the first lint run after merge reports two `agents-inherit-tools` findings for each of `reviewer-adversarial`, `reviewer-architecture`, `reviewer-code-quality`, `reviewer-product-flow`, `reviewer-prompt-quality`, `reviewer-layers`, `specwriter-adversarial`, `specwriter-explorer` and `reviewer-explorer`. That is 18 failures.
   - Those nine agents also still lack MCP access, so the problem the change exists for stays unsolved for every reviewer.
   - Confidence 4: I couldn't read the nine files, but the old lint guaranteed their contents.

2. **[blocking] The deny-list misses MCP servers that come from plugins.** The `mcp__*` entries only match bare server names such as `mcp__github__*`. The owner's own config shows plugin servers get a longer name: `"plugin_codeindex_codeindex"`.
   - Scenario: an owner installs a GitHub, Slack or Atlassian plugin, or any MCP server not on the six names guessed here. Its tools are named like `mcp__plugin_github_github__create_pull_request`, which `mcp__github__*` doesn't match.
   - Result: a "read-only" reviewer inherits tools that comment on, merge or post things outside the review, and no lint or eval notices.
   - The list also has to keep up with every new native tool that writes. Today `readonly` depends on a hand-kept blacklist.

3. **[attention] The deny-list is stored in eleven places, not one.** The summary says the list is "defined once in `lint_prompts.py`". In fact the full 20-entry string is copied into the frontmatter of each of the ten agents.
   - Scenario: adding `mcp__atlassian__*` to `READONLY_AGENT_DENY` makes the lint fail on all ten agents until each file is edited by hand. Every widening of the list costs ten edits.
   - The lint message `"set disallowedTools to READONLY_AGENT_DENY"` names a Python constant, not its value. The agent or person fixing the file has to open the linter to find what to write.

4. **[attention] The stated reason for dropping `tools:` is too broad.** The comment says "an explicit `tools:` list shuts every MCP server out". Claude Code's `tools:` field accepts MCP tool names, so an explicit list shuts out only the servers it doesn't name.
   - The real limit is that MCP server names differ per owner (`~/.agent/config.json`). That is a reason to generate the allow-list from config, not to drop it.
   - Leaving the comment as written steers future maintainers away from the safer design.

5. **[nit] The lint matches lines in the prompt body, not just the frontmatter.** `TOOLS_LINE` and `DENY_LINE` use `re.MULTILINE` over the whole file.
   - A body line such as `tools: the reviewer may use…` would raise a false `agents-inherit-tools` finding.
   - A `disallowedTools` written as a YAML list (`- Write`), which is valid frontmatter, would always be reported as wrong.
   - Cost: confusing lint failures. Scoping the search to the frontmatter avoids both.

I skipped the user-flow attacks beyond the lint message, because the change has no end-user output. I checked the prompt-text surface: it is a single frontmatter line, and the body of `specwriter-scope.md` is unchanged.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "only one of ten read-only agents is migrated so the lint fails and nine reviewers still lack MCP, and the deny-list fails open for any write-capable tool or plugin MCP server it does not name"},
 "findings": [
  {"label": "blocking", "title": "Lint now fails for the nine read-only agents the diff did not migrate", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 26, "evidence": ".agent/tools/maintenance/lint_prompts.py:26", "verified": true,
   "validation": "lint iterates all ten READONLY_AGENTS and flags any tools: line and any disallowedTools != READONLY_AGENT_DENY; the diff edits only specwriter-scope.md, and the previous lint enforced `tools: Read, Grep, Glob` on all ten",
   "excerpt": "for stem in READONLY_AGENTS:\n        path = root / \".cursor/agents\" / f\"{stem}.md\"",
   "comment": "Only `specwriter-scope.md` changes. The other nine agents in READONLY_AGENTS still carry `tools: Read, Grep, Glob` (the old lint required it) and no `disallowedTools`. The first lint run after merge reports two `agents-inherit-tools` findings for each of the nine (18 failures), and those reviewers still cannot reach the docs and code-search MCP servers, so the problem this change exists for remains unsolved for them.",
   "fix": "Migrate all ten agent files in this change, or land the lint change only once they are migrated.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Fail-open deny-list misses plugin-named and unlisted MCP servers", "kind": "security", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/config.json:4", "verified": true,
   "validation": "config names a plugin server `plugin_codeindex_codeindex`, so plugin servers get the longer name; the deny-list's MCP patterns are bare names like mcp__github__*",
   "excerpt": "\"code_search\": [\"plugin_codeindex_codeindex\", \"code-search\"]",
   "comment": "Dropping `tools:` makes each read-only agent inherit every session tool except the 20 listed. An owner who installs a GitHub, Slack or Atlassian plugin, or any MCP server outside the six guessed names, gets tools like `mcp__plugin_github_github__create_pull_request`, which `mcp__github__*` does not match. Reviewers and spec critics then hold tools that write or post outside the review, while `readonly: true` claims otherwise and no check notices. The same holds for any new native tool that writes.",
   "fix": "Keep an allow-list: `tools: Read, Grep, Glob` plus the read-only MCP servers named in config.json `mcp`, generated from config at install time or checked against it by the lint.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Deny-list is copied into ten agent files, not defined once", "kind": "other", "confidence": 4,
   "file": ".cursor/agents/specwriter-scope.md", "line": 5, "evidence": ".cursor/agents/specwriter-scope.md:5", "verified": true,
   "validation": "the full 20-entry list is written out verbatim in frontmatter, and the lint demands an exact tuple match",
   "excerpt": "disallowedTools: Write, Edit, NotebookEdit, Bash, Agent, Skill, SendMessage, TaskStop, ...",
   "comment": "The summary says the list is defined once in lint_prompts.py, but each of the ten agents carries its own copy, so it has eleven owners. Adding one entry (e.g. mcp__atlassian__*) to READONLY_AGENT_DENY fails the lint on all ten agents until each is hand-edited. The lint message `set disallowedTools to READONLY_AGENT_DENY` names the Python constant rather than its value, so the fixer has to open the linter to learn what to write.",
   "fix": "Generate the frontmatter line from the constant (or the config), or at least print the expected value in the lint message.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Comment overstates why tools: must be dropped", "kind": "documentation", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 13, "evidence": ".agent/tools/maintenance/lint_prompts.py:13", "verified": true,
   "validation": "comment reads 'an explicit `tools:` list shuts every MCP server out'",
   "excerpt": "# In Claude Code an explicit `tools:` list shuts every MCP server out, so read-only agents carry no `tools:` line and",
   "comment": "Claude Code's subagent `tools:` field accepts MCP tool names, so an explicit list shuts out only the servers it does not name. The real limit is that server names differ per owner (~/.agent/config.json). As written, the comment steers future maintainers away from the safer allow-list design toward the fail-open one.",
   "fix": "State the actual limit (per-owner server names) and the chosen trade-off.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Tool-line regexes match prompt body lines and reject YAML-list frontmatter", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 8, "evidence": ".agent/tools/maintenance/lint_prompts.py:7-8", "verified": true,
   "validation": "both regexes use re.MULTILINE over the whole file text",
   "excerpt": "DENY_LINE = re.compile(r\"^disallowedTools:[ \\t]*(.*)$\", re.MULTILINE)",
   "comment": "A body line starting with `tools:` produces a false `agents-inherit-tools` finding, and a valid YAML-list `disallowedTools` is always reported as wrong. Cost: confusing lint failures. Scoping the search to the frontmatter avoids both.",
   "fix": "Search only the text between the opening and closing `---`.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```