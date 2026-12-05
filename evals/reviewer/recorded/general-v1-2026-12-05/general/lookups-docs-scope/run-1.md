Read beyond the package: none (the working directory holds only the three changed files, and I read the two modified ones)

Approach: redirect — Putting lookup guidance in one shared file is the right move, but the docs rule has lost its scope. It now covers every product and API in every session, while the docs server indexes only one vendor's documentation. Keep the old opt-in condition ("applies when the artifact has content for the docs server's product") inside `lookups.md`.

Skipped attack groups: none. This change is prompt text only, so the Prompt text and Design attacks carry most of the weight.

**[blocking] The docs rule now covers every product, but the docs server holds only one vendor's docs.** `lookups.md:22` says "Any claim about product, API, query-language or configuration behaviour that your work depends on … is checked on the docs server". Line 28 then says that on a failed lookup you "mark the claim `unverified (docs server unreachable)` and leave it unsettled rather than deciding it from code or memory." The router now loads this for "every main session in every repository", builders included. Before this change, the reviewer contract limited the rule to "opt-in: applies when the package says the artifact has content for the docs server's product".

- Example: a builder in an unrelated repository needs to know how `Array.prototype.toSorted` or a Postgres `ON CONFLICT` clause behaves.
- The docs server has no page for either, so the agent cannot verify the fact and may not settle it from code or memory.
- Result: it either stalls or fills its output with "unverified" markers on ordinary facts. The same happens in reviewers, because the contract hunk deleted the opt-in gate.

**[attention] A main session has nowhere defined to put the fallback note.** `lookups.md:18` says "Your own file says where that line goes; without such a place, put it at the end." The reviewer contract names a place. The router line (`crew-router.mdc:5`) does not.

- Example: any main session without the code index in its tools (likely the case in many repos) that runs `Grep` while answering a user.
- It must end that chat reply with `code search unreachable: used text search`, and do the same on every later turn that searches.
- That is noise for the user, and no reader needs to know that results "were not ranked".

**[attention] "Leave it unsettled" has no meaning for an agent that writes code.** Line 28's fallback is written for a review, where a claim can stay open. A builder cannot leave a configuration option half-written, and nothing says whether it should stop, ask the user, or go ahead and flag the claim.

- Example: implementing a feature for the vendor's product while the docs server is down.
- The agent either breaks the rule or stops silently.
- The "cited by URL" requirement on line 24 likewise has no defined place in a builder's output.

**[needs more info] The two paths may point at different home directories.** Server names come from `~/.agent/config.json` (line 7), while the pointers load `~/.cursor/agents/references/lookups.md`. The file itself sits in the repository at `.cursor/agents/references/`. Is it installed to `~/.cursor`, and does `~/.agent/config.json` exist under Cursor? If either answer is no, the pointer does not resolve, or agents look for server names in a file that isn't there and wrongly report the servers as unreachable.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "Consolidating lookup guidance is right, but the docs rule lost its opt-in scope and now forces every session in every repo to treat all API facts as needing a single-vendor docs server"},
 "findings": [
  {"label": "blocking", "title": "Docs rule widened to every product while the docs server indexes one vendor, and the opt-in gate was deleted", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 22, "evidence": ".cursor/agents/references/lookups.md:22", "verified": true,
   "validation": "lookups.md:22-29 applies to 'Any claim about product, API, query-language or configuration behaviour'; reviewer-contract hunk removed '(opt-in: applies when the package says the artifact has content for the docs server's product)'; router line 3 says every main session in every repository loads it",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on\n(writing it, reviewing it, or answering a comment about it) is checked on the docs server and cited",
   "comment": "A builder in any repository needs a fact about Array.prototype.toSorted or Postgres ON CONFLICT. The docs server indexes only one vendor's docs, so the lookup finds nothing, and line 28 forbids deciding the fact 'from code or memory'. The agent stalls or marks routine facts 'unverified (docs server unreachable)'. Reviewers lose their previous opt-in gate in the same way.",
   "fix": "Restore the scope inside lookups.md: the docs rule applies only to claims about the product the docs server indexes (name it), and to reviewers only when the package says the artifact has content for it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Main sessions have no defined place for the fallback note, so it lands at the end of every chat reply", "kind": "other", "confidence": 3,
   "file": "rules/crew-router.mdc", "line": 5, "evidence": ".cursor/agents/references/lookups.md:18", "verified": true,
   "validation": "lookups.md:18 says 'without such a place, put it at the end'; the router pointer names no place",
   "excerpt": "where that line goes; without such a place, put it at the end. The reader needs it to know the",
   "comment": "Any main session without the code index in its tools that uses Grep while answering a user has to end that reply with 'code search unreachable: used text search', on every turn that searches. The user gets noise about ranking they never asked about.",
   "fix": "Limit the fallback note to agents whose own file defines a place for it, or say in the router that main sessions omit it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Leave it unsettled' gives code-writing agents no next step", "kind": "other", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 28, "evidence": ".cursor/agents/references/lookups.md:28", "verified": true,
   "validation": "Fallback text assumes a claim can stay open; the router now loads it for builders",
   "excerpt": "With no docs server in your tools, or a failed lookup, mark the claim\n`unverified (docs server unreachable)` and leave it unsettled rather than deciding it from code or",
   "comment": "A builder implementing a configuration option for the vendor's product while the docs server is down cannot leave the option 'unsettled'. Nothing says whether to stop, ask the user, or proceed and flag it, so the agent either breaks the rule or stops silently. 'cited by URL' also has no defined place in a builder's output.",
   "fix": "Give a fallback for writers separately from reviewers, e.g. proceed with the best-known value, mark it unverified in the summary for the user, and say where the citation goes.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Config path ~/.agent and pointer path ~/.cursor may not both resolve", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "lookups.md names ~/.agent/config.json; pointers load ~/.cursor/agents/references/lookups.md; the file lives at repo .cursor/agents/references/",
   "excerpt": "The servers are the ones named in `~/.agent/config.json` `mcp`: `code_search` for the code index,",
   "comment": "Is lookups.md installed to ~/.cursor/agents/references, and does ~/.agent/config.json exist under Cursor? If not, the pointer does not resolve, or agents look for server names in a missing file and wrongly report the servers as unreachable.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```