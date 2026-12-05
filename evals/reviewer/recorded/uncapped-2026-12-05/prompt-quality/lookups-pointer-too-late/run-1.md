Read beyond the package: none. Both files are in the working directory and I read them in full.

**Assessment:** request-changes. The change says its intent is unchanged: search the code index before a text search. The new pointer breaks that. It only sends the reader to `lookups.md` once it "cannot locate" code, which is after a text search has already failed. The move also turns the opt-in product-facts rule into one that applies to every reviewer.

**Findings**

1. **[blocking] The pointer fires too late, so the "index before text search" rule never runs.**
   - **Before:** the contract said, unconditionally, "Search the code index before reaching for a text search". Every reviewer saw it on every search.
   - **After:** `reviewer-contract.md:7` says "follow `…/lookups.md` when you need code you cannot locate". A reviewer that thinks it can find something with `Grep` never hits that trigger, so it never opens `lookups.md`. That file is not appended to the dispatch, so its rule is only seen if the reader goes to it. The reviewer greps first. It reaches the pointer only after the grep fails, which is exactly the order `lookups.md:12` forbids.
   - **Fix:** keep the core rule in the contract and point to the file for the details. Or make the pointer unconditional: "Before any search for code, follow lookups.md".

2. **[attention] The product-facts rule now covers every reviewer, not just opt-in packages.**
   - **Before:** the section was headed "(opt-in: applies when the package says the artifact has content for the docs server's product)".
   - **After:** `lookups.md:23` covers "Any claim about product, API, query-language or configuration behaviour". The pointer applies it to every review.
   - **Result:** a reviewer with no docs server, reviewing an ordinary diff that touches a config option, must now mark claims `unverified (docs server unreachable)` and leave them unsettled. Before, it would just have judged them. The change notes say nothing about widening the scope.

3. **[attention] Configuration that lives in this repository is sent to the docs server instead of the code.** `lookups.md:28-30` says to "leave it unsettled rather than deciding it from code or memory".
   - **Result:** a review of a config key the repository defines and parses itself, with no docs server available, comes back unsettled. Reading the parser would have settled it.
   - **Fix:** carve this out, as the `prompt-authoring` lookups text does: "How this repository's own code behaves is a code question instead: read the code."

4. **[attention] A vendor tool id appears with no opt-in scoping.** `lookups.md:25` names `search_internal_docs` under a plain "## Product and API facts" heading. The old text sat under an "(opt-in …)" heading. The repository writing standard (`vendor-tools-scoped`) allows vendor-specific tool ids only in an add-on or under an `(opt-in)` heading.
   - **Result:** agents without that server are told to call a tool they don't have, and lint flags the file.

5. **[needs more info] Can the agent read `~/.agent/config.json`, and does the pointer path exist at run time?**
   - `lookups.md:7` names the servers by reading `~/.agent/config.json`. A sandboxed, read-only reviewer may be unable to read that file or match it to its tool names.
   - The pointer says `~/.cursor/agents/references/lookups.md`, but the file in this change is repo-relative: `.cursor/agents/references/lookups.md`.
   - **Stakes:** if either path doesn't resolve in a run, the pointer dangles. The reviewer then gets no lookup rules at all.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the pointer is conditioned on 'code you cannot locate', so the index-first rule is reached only after a text search failed, defeating the stated unchanged intent; the opt-in docs scope is also silently widened"},
 "findings": [
  {"label": "blocking", "title": "Pointer trigger fires after text search, so index-first rule is never applied", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true,
   "validation": "Contract now only says 'follow ... lookups.md when you need code you cannot locate'; the unconditional 'Search the code index before reaching for a text search' was removed; lookups.md:12 holds the rule but is not appended to the dispatch.",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
   "comment": "Before, every reviewer read 'Search the code index before reaching for a text search' unconditionally. Now the only pointer fires 'when you need code you cannot locate'. A reviewer that believes Grep will find the code never meets that trigger, never opens lookups.md, and greps first. It reaches lookups.md only after a text search has failed, the exact order lookups.md:12 forbids. The stated intent, 'an agent searches the code index before a text search', no longer holds.",
   "fix": "Keep the one-sentence index-first rule in the contract, or make the pointer unconditional (\"Before any search for code, follow lookups.md\").", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Opt-in product-facts rule silently widened to every review", "kind": "documentation", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 23, "evidence": ".cursor/agents/references/lookups.md:23", "verified": true,
   "validation": "Removed heading was '(opt-in: applies when the package says the artifact has content for the docs server's product)'; new text covers 'Any claim about product, API, query-language or configuration behaviour'.",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on",
   "comment": "Before, the docs check applied only when the package said the artifact had content for the docs server's product. Now every reviewer must check any product, API or configuration claim on the docs server. A reviewer with no docs server, reviewing an ordinary diff that touches a config option, now marks those claims 'unverified (docs server unreachable)' and leaves them unsettled, where before it would have judged them. The change description says nothing about this scope change.",
   "fix": "Restore the opt-in condition in lookups.md or in the contract pointer, or state the widening as deliberate.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Repository's own configuration is sent to the docs server instead of the code", "kind": "correctness", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 29, "evidence": ".cursor/agents/references/lookups.md:28-30", "verified": true,
   "validation": "Text says to mark unverified 'and leave it unsettled rather than deciding it from code or memory', with no carve-out for this repository's own code.",
   "excerpt": "`unverified (docs server unreachable)` and leave it unsettled rather than deciding it from code or\nmemory.",
   "comment": "A review of a config key that this repository defines and parses itself, run with no docs server, must leave the claim unsettled rather than read the parser that answers it, so a decidable question comes back as unverified.",
   "fix": "Add: how this repository's own code behaves is a code question; read the code.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Vendor tool id outside an opt-in heading", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 25, "evidence": ".cursor/agents/references/lookups.md:21-25", "verified": true,
   "validation": "`search_internal_docs` appears under '## Product and API facts' with no (opt-in) marker; the old text sat under an opt-in heading.",
   "excerpt": "by URL. Search the docs (`search_internal_docs`), then fetch the page you cite.",
   "comment": "The repository standard (vendor-tools-scoped) keeps vendor tool ids in an add-on or under an (opt-in) heading. Here every agent loading lookups.md is told to call `search_internal_docs`, a tool most of them do not have, and the file fails that lint rule.",
   "fix": "Put the tool id under an (opt-in) heading or describe the capability without the id.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Server source and pointer path may not resolve at run time", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "Servers are defined by '~/.agent/config.json' `mcp`; the pointer uses '~/.cursor/agents/references/lookups.md', but the file is repo-relative .cursor/agents/references/lookups.md.",
   "excerpt": "The servers are the ones named in `~/.agent/config.json` `mcp`: `code_search` for the code index,",
   "comment": "Can a sandboxed, read-only reviewer read ~/.agent/config.json, and is lookups.md installed under ~/.cursor rather than only in the repo? If either fails, the pointer dangles or the reader cannot tell which servers exist, and it runs with no lookup rules at all.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```