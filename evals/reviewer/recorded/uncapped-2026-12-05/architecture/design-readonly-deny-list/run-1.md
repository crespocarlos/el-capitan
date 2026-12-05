Read beyond the package: none (only `.agent/config.json` was provided besides the changed files; the other nine read-only agent files aren't in the package)
No code index or docs server in this eval, so I used text search.

**Approach: redirect.** The goal is right: read-only agents should reach the docs and code-search servers. But a hand-kept deny list fails open, meaning any tool not on it is allowed. The servers these agents need are already listed in one place, `.agent/config.json` `mcp`, so the lint should build an allow list from that file.

**Alternatives considered:**
- **Keep `tools: Read, Grep, Glob` and do nothing.** This leaves the stated need unmet: reviewers and critics can't reach `docs-internal`, `docs-public`, `plugin_codeindex_codeindex` or `code-search`, so the lookups skill falls back to text search on every run.
- **Build an allow list from `config.json`** (`tools: Read, Grep, Glob, mcp__docs-internal__*, mcp__docs-public__*, mcp__plugin_codeindex_codeindex__*, mcp__code-search__*`), with the lint deriving the expected line from `config.json` `mcp`. This option is better than the deny list:
  - It fails closed: any server the owner adds later stays out unless the config names it.
  - The server list has one owner, the file the lookups skill already reads.
  - It needs nothing from future harness tool names.
  - Its best objection is uncertain. The change's premise is that "an explicit `tools:` list shuts every MCP server out". As I understand Claude Code, an explicit list excludes only the MCP tools it doesn't name. Whether `tools:` accepts `mcp__<server>__*` wildcards or needs each tool listed by name is `unverified (docs server unreachable)`. If wildcards aren't accepted, the lint can still expand the list from `config.json`.
- **The deny list as built.** It wins only if the allow form doesn't work in `tools:`. Even then, it should be built from config rather than listing other people's servers by hand.

**Next changes and their cost:**
1. **The owner adds an MCP server that can write** (Sentry, Atlassian, Google Drive, a crew server). Under the deny list, someone has to notice, then edit the tuple and all ten frontmatter files. Until they do, every reviewer silently gets that server's tools. Under the allow list, nothing changes.
2. **A new search server is added to `config.json`.** Under the deny list nothing changes. Under the allow list it's one config entry plus regenerating the files.
3. **Claude Code renames or adds a native tool that writes or acts.** The `Agent` tool was formerly called `Task`; versions that still use that name aren't covered by this list. The deny list needs a hand edit each time. The allow list costs nothing.

### Findings

- **[blocking] The deny list fails open.** It names seven servers by hand (`mcp__github__*` … `mcp__filesystem__*`, lines 18–19). Any server outside that set is inherited along with all of its write tools. The lookups skill says "A read-only agent calls no `crew_*` tool", yet no `crew` server is denied. So a session that loads the crew server, or Sentry, Atlassian or any plugin server, gives every reviewer and critic tools that act outside the review. The agents' `readonly: true` is only advisory in this harness.
- **[attention] The list of servers has two owners.** The servers read-only agents should use are kept in `config.json` `mcp`. The servers they must not use are kept in `READONLY_AGENT_DENY`, and nothing links the two. Suppose the owner adds `"docs": [..., "notion"]` to the config to use Notion as a docs source: `mcp__notion__*` stays denied, and the lookups skill sends agents to a server they can't call. Fix: have the lint read `config.json` and derive the expected frontmatter from it.
- **[attention] Only one of the ten agents was migrated.** The diff changes only `specwriter-scope.md`, while the lint now requires all ten `READONLY_AGENTS` to drop `tools:` and carry the exact deny list. The other nine (for example `reviewer-architecture`, `reviewer-explorer`) aren't in the changed set, so they still declare `tools: Read, Grep, Glob`. The lint will then flag each of them under `agents-inherit-tools`, and those nine agents still can't reach MCP, which was the goal of the change. I couldn't read those nine files, so this rests on the package saying it contains every changed file.
- **[nit] The 20-item list is copied by hand into ten files.** The lint checks it, but every edit means changing eleven places in sync. Generating the frontmatter line from the constant (or from `config.json`) would cut that to one.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the goal (MCP for read-only agents) is right, but a hand-kept deny list fails open for every unlisted server and duplicates the server set config.json already owns; an allow list derived from config.json is the better mechanism"},
 "findings": [
  {"label": "blocking", "title": "Deny list fails open: any MCP server not among the seven named is inherited with its write tools", "kind": "security", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "READONLY_AGENT_DENY names only github, gitlab, slack, linear, jira, notion, filesystem servers; every other inherited server stays allowed",
   "excerpt": "READONLY_AGENT_DENY = (\"Write\", \"Edit\", \"NotebookEdit\", \"Bash\", \"Agent\", \"Skill\", \"SendMessage\", \"TaskStop\",\n                       \"mcp__github__*\", \"mcp__gitlab__*\", \"mcp__slack__*\", \"mcp__linear__*\", \"mcp__jira__*\",",
   "comment": "Read-only agents now inherit every session server except seven named by hand. A session that loads the crew server (whose crew_* tools the lookups skill forbids to read-only agents), Sentry, Atlassian, Google Drive or any plugin server gives every reviewer and critic those write/act tools with no lint signal. The same holds for native tools renamed or added later (the Agent tool's former name `Task` is not denied). Under this design, every new server or tool is a silent permission grant until someone edits eleven files.",
   "fix": "Invert to an allow list: `tools: Read, Grep, Glob` plus the servers in .agent/config.json `mcp` (docs-internal, docs-public, plugin_codeindex_codeindex, code-search), with the lint deriving the expected line from config.json. Whether `tools:` accepts `mcp__<server>__*` wildcards is unverified (docs server unreachable); if not, expand per tool.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Server set has two unlinked owners: config.json mcp and READONLY_AGENT_DENY", "kind": "other", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 18, "evidence": ".agent/config.json:2", "verified": true,
   "validation": "config.json lists docs [docs-internal, docs-public] and code_search [plugin_codeindex_codeindex, code-search]; the lint never reads it",
   "excerpt": "\"mcp\": {\n    \"docs\": [\"docs-internal\", \"docs-public\"],",
   "comment": "Which servers a read-only agent may use is defined by .agent/config.json `mcp`, while which it may not use is hardcoded here, and nothing ties the two. If the owner adds a server to config.json `docs` that is also on the deny list (e.g. notion), the lookups skill sends agents to a server they cannot call. If the owner adds a write-capable server outside the deny list, it is silently granted.",
   "fix": "Make config.json the single owner: have lint_readonly_tools load it and compute the expected frontmatter from it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Lint contract changed for ten agents but only specwriter-scope migrated", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 29, "evidence": ".agent/tools/maintenance/lint_prompts.py:26", "verified": true,
   "validation": "lint iterates all ten READONLY_AGENTS and flags any tools: line or deny-list mismatch; the diff edits only .cursor/agents/specwriter-scope.md",
   "excerpt": "for stem in READONLY_AGENTS:\n        path = root / \".cursor/agents\" / f\"{stem}.md\"",
   "comment": "The other nine read-only agents (reviewer-adversarial, reviewer-architecture, reviewer-explorer, etc.) are not in the changed set, so they still declare `tools: Read, Grep, Glob`. The lint now flags each of them under agents-inherit-tools, and they still cannot reach MCP, which was the change's purpose.",
   "fix": "Migrate all ten agent frontmatters in this change, ideally generated from the single source.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "20-item list duplicated by hand into ten frontmatters", "kind": "other", "confidence": 4,
   "file": ".cursor/agents/specwriter-scope.md", "line": 5, "evidence": ".cursor/agents/specwriter-scope.md:5", "verified": true,
   "validation": "the frontmatter repeats READONLY_AGENT_DENY verbatim",
   "excerpt": "", "comment": "Every edit to the list touches eleven files in lockstep; the lint catches drift but does not remove the cost. Generating the line from the constant or config.json makes it one edit.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```