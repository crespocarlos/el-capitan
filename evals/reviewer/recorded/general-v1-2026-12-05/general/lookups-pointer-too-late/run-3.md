Read beyond the package: none (the working tree holds only the two changed files)
code search unreachable: used text search (no code index in this eval)

Approach: redirect. Moving the lookup rules into one shared file is the right move, but the contract's pointer only fires once the agent already "needs" a lookup, by which point it has already done the text search. The pointer also quietly widens the docs rule. Keep a one-line rule in the contract itself ("search the code index before any text search; details in lookups.md") and keep the docs check opt-in.

Attack groups skipped: Behaviour and User flow beyond the agent-as-reader journey. The change is only prompt text, with no runtime code.

**[blocking] The pointer fires after the decision it exists to govern** (`.cursor/agents/references/reviewer-contract.md:7`)
The old contract said up front: "Search the code index before reaching for a text search". The new line says: "follow `…lookups.md` when you need code you cannot locate". The index-first ordering now exists only inside lookups.md, and the agent only opens that file once it decides it "cannot locate" something.
Scenario: a reviewer wants the callers of `parseConfig`. It thinks it can guess the word, so it does not consider this "code you cannot locate". It runs `Grep` straight away and never opens lookups.md. Even when a grep comes back empty and the agent then follows the pointer, the text search has already happened.
So the summary's claim that "an agent searches the code index before a text search" no longer holds for any agent that reads the contract literally. Nothing would catch this: the output looks the same except for a missing `code search unreachable` line.

**[blocking] The docs rule silently changes from opt-in to always-on** (`.cursor/agents/references/lookups.md:23`)
The removed section was headed "opt-in: applies when the package says the artifact has content for the docs server's product". lookups.md now says: "Any claim about product, API, query-language or configuration behaviour that your work depends on … is checked on the docs server". It also says to mark anything unchecked "`unverified (docs server unreachable)` and leave it unsettled rather than deciding it from code".
Scenario: a reviewer looks at a diff that uses a standard-library or third-party API, with no product content flagged in the package. It must now search the docs server, which doesn't cover that API. It then marks the claim unverified and is barred from settling it from the code it just read. Reviews get slower and fill up with unsettled claims.
This contradicts "The intent is unchanged". The opt-in condition needs to survive the move, either in lookups.md or in the pointer.

**[attention] The pointer only covers the "code you cannot locate" trigger and drops the opt-in scope that decides when the docs rule applies** (`.cursor/agents/references/reviewer-contract.md:7`)
This is a separate defect from the two above. The pointer lists two triggers. Neither tells the reviewer to check the package's product-content flag. The only place that condition used to live was the contract, and it has now been deleted. A reviewer has no way to tell that docs lookups are scoped to some packages.

**[needs more info] The pointer path and the config path may not resolve** (`.cursor/agents/references/reviewer-contract.md:7`)
The new file lives in the repo at `.cursor/agents/references/lookups.md`, but the pointer cites `~/.cursor/agents/references/lookups.md`. lookups.md:7 also names servers from `~/.agent/config.json`, which doesn't match the `.cursor` harness.
- If these references are not installed into `$HOME`, the pointer leads nowhere and the agent loses all lookup guidance.
- If the harness reads `mcp` from somewhere else, the server names are unverifiable.

What is the install or sync path for `.cursor/agents/references`, and which config file actually holds `mcp`?

**[attention] Where the unreachable note goes is decided in two places** (`.cursor/agents/references/lookups.md:18`)
lookups.md says "Your own file says where that line goes; without such a place, put it at the end", and the contract pins it to "the line after your `Assessment:` line". The shared contract file itself defines no `Assessment:` line; that is left to each persona.
Scenario: a persona with no `Assessment:` line. One instruction says the line goes after a line that doesn't exist; the other says put it at the end. Agents will place it inconsistently, and a collector looking for it in a fixed spot will miss it.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the pointer only fires once the agent already needs a lookup, so the index-first ordering the change says it keeps is lost, and the docs rule went from opt-in to always-on"},
 "findings": [
  {"label": "blocking", "title": "Pointer fires after the text-search decision, so the index-first ordering is lost", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true,
   "validation": "The contract now only says to follow lookups.md 'when you need code you cannot locate'; the 'Search the code index before reaching for a text search' imperative was removed from the contract.",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
   "comment": "The index-first rule now lives only inside lookups.md, which an agent opens only once it decides it 'cannot locate' code. A reviewer that wants callers of a symbol it can name runs Grep straight away and never opens lookups.md. Even when it follows the pointer after an empty grep, the text search has already happened. The stated intent ('an agent searches the code index before a text search') no longer holds, and no check would notice.",
   "fix": "Keep the ordering rule itself in the contract as an unconditional line (search the code index before any text search) and point to lookups.md for the details and the fallback.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Docs-server rule silently changed from opt-in to always-on", "kind": "correctness", "confidence": 5,
   "file": ".cursor/agents/references/lookups.md", "line": 23, "evidence": ".cursor/agents/references/lookups.md:23", "verified": true,
   "validation": "The removed contract heading was '(opt-in: applies when the package says the artifact has content for the docs server's product)'; lookups.md says 'Any claim about product, API, query-language or configuration behaviour ... is checked on the docs server' and forbids deciding it from code.",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on\n(writing it, reviewing it, or answering a comment about it) is checked on the docs server and cited",
   "comment": "Take a diff that uses a third-party or standard-library API, with no product content flagged in the package. The reviewer must now query a docs server that doesn't cover that API, mark the claim 'unverified (docs server unreachable)' and leave it unsettled instead of deciding it from the code. That contradicts the summary's claim that the intent is unchanged.",
   "fix": "Carry the opt-in condition into lookups.md (applies only when the package says the artifact has content for the docs server's product), or state it in the contract's pointer.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Pointer drops the package-flag condition that scoped docs lookups", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true,
   "validation": "The pointer names only 'code you cannot locate or a product or API fact'; no remaining text mentions the package's product-content flag.",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
   "comment": "The contract was the only place that said docs lookups apply when the package flags product content. With that deleted, a reviewer has nothing telling it to check the flag, so it either looks up every API fact or guesses which ones count.",
   "fix": "Add the package-flag condition to the pointer's product-fact trigger.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Home-directory pointer and ~/.agent config path may not resolve", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "The file is added at repo path .cursor/agents/references/lookups.md, but the pointer cites ~/.cursor/...; lookups.md names ~/.agent/config.json under a .cursor harness.",
   "excerpt": "The servers are the ones named in `~/.agent/config.json` `mcp`: `code_search` for the code index,",
   "comment": "Are .cursor/agents/references files installed into $HOME, and does this harness read `mcp` from ~/.agent/config.json? If not, the pointer leads nowhere and the agent loses all lookup guidance, and the named servers cannot be checked.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Placement of the unreachable note is decided in two places", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 18, "evidence": ".cursor/agents/references/lookups.md:18", "verified": true,
   "validation": "lookups.md says 'without such a place, put it at the end'; the contract pins it to 'the line after your `Assessment:` line', which the shared contract file never defines.",
   "excerpt": "say so in one line of your output: `code search unreachable: used text search`. Your own file says\nwhere that line goes; without such a place, put it at the end.",
   "comment": "A persona with no `Assessment:` line gets two instructions: put the note after a line that doesn't exist, or put it at the end. Agents place it inconsistently, and a collector looking in a fixed spot misses it.",
   "fix": "Keep a single placement rule: either the contract names a line every reply has, or lookups.md's 'at the end' default is the only rule.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```