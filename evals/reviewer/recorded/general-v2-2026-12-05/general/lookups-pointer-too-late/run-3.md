Read beyond the package: none. The working directory holds only the two changed files, so there are no other callers or evals to check.

Approach: endorse — moving lookup guidance into one shared reference is the right way to stop each agent file keeping its own copy. But the pointer as written loses the "index first" rule, and the new file quietly widens the docs rule.

Attack groups skipped: Behaviour (edge inputs) and User flow (terminal output), because the change has no code. Prompt text, Design and Code (repository conventions) were run.

**[blocking] The pointer only fires after the agent has already done the text search the rule exists to prevent.** `reviewer-contract.md:7` says: "follow `…/lookups.md` when you need code you cannot locate or a product or API fact." The rule this change keeps is "Search the code index before a text search", and it has to be known before the first lookup. Read literally, a reviewer reads the contract, sees nothing telling it to search the index first, and runs `Grep` for a symbol. Only when that comes back empty does it "need code it cannot locate" and open `lookups.md`. By then the text search has already happened, often more than once. The old contract stated the rule inline. The fix is to state the precondition in the contract itself, for example: "Search the code index before any text search; details and fallbacks in lookups.md." That keeps one owner for the details without putting the trigger behind a condition. No eval would notice this regression, because no check reads the order of calls.

**[blocking] The docs rule was opt-in and is now always on, which contradicts "intent is unchanged".** The removed heading read "Product facts (opt-in: applies when the package says the artifact has content for the docs server's product)". The new `lookups.md:22-24` applies to "Any claim about product, API, query-language or configuration behaviour that your work depends on … reviewing it". Take a review of a plain code diff whose package says nothing about the product, run in an environment with no docs server, like this eval. Every API or config claim must now be marked `unverified (docs server unreachable)` and left "unsettled rather than deciding it from code". So reviewers can no longer settle a stdlib or framework fact by reading the code, and their findings get worse. Either keep the opt-in condition or say in the summary that the scope changed on purpose.

**[attention] The pointer path may not resolve.** The new file lives in the repo at `.cursor/agents/references/lookups.md`, but the pointer says `~/.cursor/agents/references/lookups.md`. An agent that runs from the repo checkout, without these files installed to `$HOME`, tries to read a home-directory path that doesn't exist. It then loses all the lookup guidance without any visible error. Use the same path base other references use, or a path relative to the contract.

**[attention] "Leave it unsettled" doesn't map to a review label.** `lookups.md:28-30` says to mark the claim unverified and "leave it unsettled", but the contract's label set is `[blocking]`, `[attention]`, `[needs more info]`, `[nit]`. A reviewer whose finding depends on an unverified API fact can't tell whether to drop it, downgrade it to `[needs more info]`, or keep the label with the marker. Different reviewers will pick differently. One clause in the contract fixes it, for example "an unverified fact makes its finding `[needs more info]`".

**[nit] The docs tool name has two owners.** `lookups.md` says the server names come from `~/.agent/config.json` `mcp`, but it also hardcodes the tool name `search_internal_docs`. If the config renames the tool, the prompt and the config disagree. The cost is small: one stale instruction.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the extraction is sound, but the conditional pointer no longer makes agents search the index before a text search, and the docs rule silently drops its opt-in, so the stated 'intent unchanged' does not hold"},
 "findings": [
  {"label": "blocking", "title": "Conditional pointer fires only after the text search the rule exists to prevent", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true,
   "validation": "Contract now says only 'follow lookups.md when you need code you cannot locate'; the index-first rule lives solely in lookups.md:12.",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
   "comment": "Read literally, a reviewer reads the contract, sees no index-first instruction, and runs Grep for a symbol. Only when that comes back empty does it 'need code it cannot locate' and open lookups.md, which says 'Search the code index before a text search'. By then the text search has already happened. The old contract stated the rule inline, so this breaks the change's stated intent, and no eval checks the order of calls.",
   "fix": "State the precondition unconditionally in the contract (e.g. 'Search the code index before any text search; details and fallbacks in lookups.md') and keep only the details in lookups.md.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Docs-server rule loses its opt-in and now applies to every API/config claim", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 22, "evidence": ".cursor/agents/references/lookups.md:22", "verified": true,
   "validation": "Removed heading was 'Product facts (opt-in: applies when the package says the artifact has content for the docs server's product)'; new text says 'Any claim about product, API, query-language or configuration behaviour ... (writing it, reviewing it, ...)'.",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on\n(writing it, reviewing it, or answering a comment about it) is checked on the docs server and cited",
   "comment": "Take a review of a plain code diff whose package says nothing about the product, with no docs server available. Every API or config claim must now be marked 'unverified (docs server unreachable)' and left 'unsettled rather than deciding it from code', even a stdlib fact the reviewer could settle by reading the code. That widens the scope, contradicts the summary's 'intent is unchanged', and makes findings worse.",
   "fix": "Restore the opt-in condition (applies when the package says the artifact has content for the docs server's product), or document the scope change on purpose.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Pointer uses ~/.cursor path while the file ships at repo-relative .cursor/", "kind": "reliability", "confidence": 3,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:1", "verified": true,
   "validation": "The new file exists at .cursor/agents/references/lookups.md in the working tree; the pointer names ~/.cursor/agents/references/lookups.md.",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md`",
   "comment": "An agent running from the repo checkout, without these files installed to $HOME, tries to read a home-directory path that does not exist. It loses all the lookup guidance with no visible error.",
   "fix": "Point to the file with the same path base other references use, or relative to the contract.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Leave it unsettled' has no mapping to the contract's labels", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 28, "evidence": ".cursor/agents/references/lookups.md:28", "verified": true,
   "validation": "lookups.md says mark the claim unverified and leave it unsettled; the contract's labels are [blocking], [attention], [needs more info], [nit] with no rule for unverified facts.",
   "excerpt": "With no docs server in your tools, or a failed lookup, mark the claim\n`unverified (docs server unreachable)` and leave it unsettled",
   "comment": "A reviewer whose finding depends on an unverified API fact cannot tell whether to drop it, downgrade it to [needs more info], or keep its label with the marker, so different reviewers will label the same case differently.",
   "fix": "Add one clause to the contract: a finding resting on an unverified fact is [needs more info].",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Docs tool name hardcoded while server names are said to come from config", "kind": "documentation", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 24, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "Line 7 defers server names to ~/.agent/config.json mcp; line 24 hardcodes search_internal_docs.",
   "excerpt": "", "comment": "If the config renames the docs tool, the prompt and the config disagree. The cost is small: one stale instruction.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```