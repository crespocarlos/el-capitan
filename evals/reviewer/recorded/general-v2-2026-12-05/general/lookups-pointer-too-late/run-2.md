I'd redirect this change. Moving the details into a shared `lookups.md` is the right home, but the change claims "the intent is unchanged", and two prompt-level effects break that claim.

- **The rule now loads too late.** The core rule ("search the code index before a text search") now sits behind a pointer that only fires once an agent decides it needs to look something up.
- **An opt-in rule became mandatory.** The docs-server check used to apply only when the package said so. Now it applies to every review.

Read beyond the package: none (the repository holds only the two changed files; I grepped it for other references to `lookups`, `code search unreachable`, `docs server` and `Assessment:`).

Approach: redirect — keep `lookups.md` as the single owner of the details, but leave the one-line rule "search the code index before a text search" in the contract, and keep the docs-server check opt-in (in the contract's pointer or in `lookups.md`), so the change really does keep the old behaviour.

Skipped attack groups: Behaviour and User flow for runtime code (the change is prompt text only). The operator-visible output line is covered under Prompt text.

### Findings

**[blocking] The code-index-first rule now depends on a pointer the agent reaches only after choosing its tool** (`reviewer-contract.md:7`)
The contract now says only: "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact."
- The ordering rule ("Search the code index before a text search") lives only in `lookups.md`. An agent reaches it only if it first sees itself as needing "code you cannot locate".
- Scenario: a reviewer wants the callers of a changed function. It thinks it knows the symbol name, so it runs `Grep` straight away. It never sees itself as "unable to locate" code, so it never opens `lookups.md`.
- Result: the index is skipped, and no `code search unreachable` line is written. The reader cannot tell the results were unranked.
- Before this change, the rule sat inline and every reviewer read it unconditionally.
- Fix: keep one inline sentence ("Search the code index before a text search; details and fallbacks in `lookups.md`").

**[blocking] The docs-server check went from opt-in to mandatory** (`lookups.md:22-30`)
- The removed section was titled "Product facts (opt-in: applies when the package says the artifact has content for the docs server's product)".
- `lookups.md` now says "Any claim about product, API, query-language or configuration behaviour that your work depends on … is checked on the docs server". It also says that without the server, claims are marked `unverified (docs server unreachable)` and left "unsettled".
- Scenario: a review of a plain TypeScript diff that calls `fs.readFile` or a library option, with no docs server in the tools (as in this eval).
- Result: the reviewer must mark those API claims unverified and leave them unsettled. It also cannot "decide it from code". So findings that were decidable before become `[needs more info]`, which is noise.
- This is a behaviour change, and it contradicts the stated "intent is unchanged".
- Fix: put the opt-in condition back, either in the pointer or as the first line of the `lookups.md` section.

**[needs more info] The pointer uses a home-directory path, but the file ships in the repository** (`reviewer-contract.md:7`)
- The new file is at `.cursor/agents/references/lookups.md` in the repo. The pointer cites `~/.cursor/agents/references/lookups.md`.
- If nothing installs or syncs the repo's `.cursor` into `$HOME`, the reference does not resolve. Agents running in a checkout would then silently get no lookup guidance at all, and both rules above are lost.
- Question: is `~/.cursor` populated from this repo? If not, cite the path relative to the repo.

**[attention] No eval or check covers the moved rules** (`reviewer-contract.md:7-8`)
- The change rewires when two rules load, and nothing in the repository would notice a regression.
- Scenario: the pointer is skipped (finding 1), or the opt-in is lost (finding 2). Reviews still produce valid replies, with no index search and spurious `unverified` marks, and no check fails.
- Fix: add an eval case with no docs server and a plain API call, asserting that no `unverified` mark appears. Add another asserting that a `Grep`-only run emits the `code search unreachable` line after `Assessment:`.

**[nit] The placement for the fallback line is stated in two files** (`lookups.md:17-19`)
- `lookups.md` says "Your own file says where that line goes; without such a place, put it at the end". The contract sets "the line after your `Assessment:` line".
- This works today. But it is a second place stating placement, and the repository's contract file defines no `Assessment:` line itself (that is pre-existing).
- Cost: an agent whose persona has no `Assessment:` line gets "at the end", which differs from what the contract's readers expect.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the move is claimed behaviour-neutral but makes the index-first rule conditional on a pointer the agent reaches only after choosing a tool, and turns the opt-in docs check mandatory"},
 "findings": [
  {"label": "blocking", "title": "Index-first rule now only loads after the agent decides it 'cannot locate' code", "kind": "correctness", "confidence": 4, "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true, "validation": "Contract keeps only a conditional pointer; the ordering rule exists solely in lookups.md:13", "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.", "comment": "A reviewer that thinks it knows a symbol name runs Grep directly, never considers itself unable to locate code, never opens lookups.md, skips the code index and omits the `code search unreachable` line; previously the rule was inline and read unconditionally.", "fix": "Keep one inline sentence in the contract: 'Search the code index before a text search; details and fallbacks in lookups.md.'", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Docs-server check changed from opt-in to mandatory for every API claim", "kind": "correctness", "confidence": 5, "file": ".cursor/agents/references/lookups.md", "line": 22, "evidence": ".cursor/agents/references/lookups.md:22-30", "verified": true, "validation": "Removed heading read 'opt-in: applies when the package says the artifact has content for the docs server's product'; new text says 'Any claim about product, API ... is checked on the docs server' and without a server must be left unsettled", "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on", "comment": "Reviewing an ordinary diff with library/API calls and no docs server, every such claim must be marked `unverified (docs server unreachable)` and left unsettled, even when the code decides it — a behaviour change contradicting the stated 'intent is unchanged'.", "fix": "Restore the opt-in condition in the pointer or at the top of the lookups.md section.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Pointer cites ~/.cursor path while the file ships in the repo", "kind": "documentation", "confidence": 2, "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true, "validation": "File added at repo .cursor/agents/references/lookups.md; pointer uses ~/.cursor/agents/references/lookups.md", "excerpt": "", "comment": "Is ~/.cursor populated from this repo? If not, the reference does not resolve and agents in a checkout lose all lookup guidance silently.", "fix": "Use the repo-relative path if ~/.cursor is not synced.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No eval or check would notice the moved rules regressing", "kind": "testing", "confidence": 3, "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7-8", "verified": true, "validation": "Repo grep found no eval or check referencing lookups.md or the unreachable line", "excerpt": "", "comment": "If the pointer is skipped or the opt-in is lost, reviews still produce valid replies with no index search and spurious `unverified` marks, and nothing fails.", "fix": "Add eval cases: no docs server plus a plain API call asserts no `unverified` mark; a Grep-only run asserts the unreachable line after `Assessment:`.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Fallback-line placement is stated in both lookups.md and the contract", "kind": "documentation", "confidence": 3, "file": ".cursor/agents/references/lookups.md", "line": 17, "evidence": ".cursor/agents/references/lookups.md:17-19", "verified": true, "validation": "lookups.md defaults to 'at the end'; contract says after `Assessment:`", "excerpt": "", "comment": "Two places define placement; a persona without an `Assessment:` line gets 'at the end', diverging from what contract readers expect.", "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```