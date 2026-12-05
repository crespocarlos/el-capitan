Read beyond the package: none. All three changed files are the whole working tree, and I read each one.

Approach: redirect. Keep the shared `lookups.md` and the one-line pointers, but put the docs section back on the old scope: it should apply only to claims about the product the docs server indexes, and it should name that product. As written, the rule covers every API claim in every session, but the server can only answer for one vendor.

**[blocking] The docs rule now covers every product, API and query language, but the docs server indexes only one vendor** (`.cursor/agents/references/lookups.md:22-26`)
The old contract limited this rule: "(opt-in: applies when the package says the artifact has content for the docs server's product)". The new text drops that and says: "Any claim about product, API, query-language or configuration behaviour that your work depends on … is checked on the docs server and cited by URL … Never settle such a claim from memory". The router loads it in every main session, in every repository, builders included.

Failure scenario: a builder in an unrelated repository relies on how `Array.prototype.sort` or a Postgres `ON CONFLICT` clause behaves. It searches `search_internal_docs`, which only holds the vendor's pages. It then either cites an unrelated vendor page as if it verified the claim, or marks the claim `unverified (docs server unreachable)` and leaves it open. The second label is also wrong, because the server was reachable. Either way, routine API facts in every session end up miscited or unsettled.

Fix: say "a claim about <vendor product>'s API, query language or configuration" and keep the old opt-in condition.

**[blocking] The fallback says not to settle a claim from code, which no builder can follow and which is wrong for in-repo APIs** (`lookups.md:28-30`)
The text: "leave it unsettled rather than deciding it from code or memory." For an internal API, the repository's code is the authority. A builder's job is also to finish the change.

Failure scenario: `crew implement` needs to know what an internal config loader does when a key is missing. The docs server has no page for it, so the lookup fails. The rule forbids reading the loader to decide. The builder can't follow this rule and also finish the task, so it either stalls or breaks the rule silently.

Fix: forbid settling a claim from memory only, and allow code as evidence for code the repository owns.

**[needs more info] Is `~/.agent/config.json` `mcp` the real place these servers are configured?** (`lookups.md:7`)
Every other path in this change is under `~/.cursor/`. Cursor normally keeps MCP servers in `~/.cursor/mcp.json`. If this path is wrong, agents that try to find out whether `code_search` or `docs` exists will look in a file that isn't there. I couldn't check this because no config is in the package.

Skipped: there's no runtime code here, so I didn't run the edge-input and concurrency attacks. The pointer-line placement in `reviewer-contract.md:8` looks consistent with the reference.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "centralising lookups is right, but the docs rule lost its opt-in scope and now forces every session's API claims onto a single-vendor docs server, with a fallback that forbids settling from code"},
 "findings": [
  {"label": "blocking", "title": "Docs-server rule widened from the vendor's product to every API/product claim in every session", "kind": "correctness", "confidence": 5,
   "file": ".cursor/agents/references/lookups.md", "line": 23, "evidence": ".cursor/agents/references/lookups.md:23", "verified": true,
   "validation": "lookups.md applies to 'Any claim about product, API, query-language or configuration behaviour'; reviewer-contract.md removed the '(opt-in: applies when the package says the artifact has content for the docs server's product)' scope; crew-router.mdc loads the pointer in every main session",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on\n(writing it, reviewing it, or answering a comment about it) is checked on the docs server and cited",
   "comment": "The docs server indexes only one vendor's product docs, but this rule now applies to every API claim in every repository, builders included. A builder relying on Array.prototype.sort or Postgres ON CONFLICT semantics must check them on a server that has no such page. It then either cites an unrelated vendor URL as verification, or marks the claim 'unverified (docs server unreachable)' (also false, since the server was reachable) and leaves it unsettled. Routine API facts in every session end up miscited or unresolved.",
   "fix": "Scope the section to claims about the named vendor product the docs server indexes, keeping the old opt-in condition.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Fallback forbids settling a claim from code, which no builder can follow and which is wrong for in-repo APIs", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 29, "evidence": ".cursor/agents/references/lookups.md:28-30", "verified": true,
   "validation": "text says 'leave it unsettled rather than deciding it from code or memory' and applies to builders via the always-loaded router",
   "excerpt": "`unverified (docs server unreachable)` and leave it unsettled rather than deciding it from code or\nmemory.",
   "comment": "crew-implement needs to know how an internal config loader treats a missing key. The docs server has no page for it, so the lookup fails, and the rule forbids reading the loader to decide. The builder cannot both follow this rule and finish the change; it stalls or breaks the rule silently. For code the repository owns, the code is the authoritative source.",
   "fix": "Forbid settling from memory only, and allow repository code as evidence for repository-owned behaviour.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Is ~/.agent/config.json `mcp` the real MCP config location?", "kind": "documentation", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "every other path in the change is under ~/.cursor/; no config file is in the package to confirm this one",
   "excerpt": "", "comment": "Cursor normally reads MCP servers from ~/.cursor/mcp.json. If ~/.agent/config.json is not where code_search and docs are configured, agents checking whether a server exists will look in a missing file and misjudge whether the lookup can be made. Which file actually holds these servers?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```