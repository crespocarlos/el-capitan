Read beyond the package: none. The package's two files are the whole working tree.

Approach: redirect. Moving the lookup rules into one shared reference is the right idea, but the contract's pointer should keep the actual rule inline ("search the code index before a text search"). As written, the agent only reaches that rule after it has already chosen how to search.

Attack groups skipped: Behaviour and Code, because the change has no executable code. Design and Prompt text were run in full. User flow was run with the agent reading the contract as its user.

**[blocking] The "index first" rule now sits behind a trigger that fires after the agent has already grepped** (reviewer-contract.md:7)
The old contract said this directly: "Search the code index before reaching for a text search." The new pointer only says to follow lookups.md "when you need code you cannot locate." Read literally, a reviewer that wants a caller of `foo` doesn't think of `foo` as "code I cannot locate". It runs `Grep foo`, gets hits, and never opens lookups.md. So the ranked index is never searched, which is the one behaviour the summary says is "unchanged". The condition that sends the agent to the rule ("cannot locate") is the result of a search, but the rule is about which search to run first, so the agent arrives too late. Fix: keep the rule itself in the pointer line, for example "Search the code index before a text search; lookups.md has the fallback and docs rules", and let lookups.md hold only the details.

**[blocking] The docs-server check went from opt-in to required for every claim, though the summary says intent is unchanged** (lookups.md:22)
The removed section was headed "(opt-in: applies when the package says the artifact has content for the docs server's product)". lookups.md now says "Any claim about product, API, query-language or configuration behaviour that your work depends on … is checked on the docs server", and the pointer sends the agent there for "a product or API fact". Example: a review of a diff that calls a Python stdlib or a third-party API. Before, the reviewer settled it from code. Now it must search the internal docs. When that fails, it must mark the claim "unverified (docs server unreachable)" and "leave it unsettled rather than deciding it from code". Reviews of any non-product code get slower, and they fill with unsettled claims. The "Never settle such a claim from memory" rule also makes reviewers stop trusting their reading of the code. Fix: restore the opt-in condition (only when the package says the artifact touches the docs server's product), or state the scope change as intended in the summary.

**[attention] The "unverified, leave it unsettled" instruction has no matching contract label** (lookups.md:28)
lookups.md says to mark the claim `unverified (docs server unreachable)` and "leave it unsettled". The contract allows "Exactly one label per finding: `[blocking]`, `[attention]`, `[needs more info]`, `[nit]`" and gives the marker no place in the output. Example: a reviewer with no docs server finds a config option it believes is wrong. It can't follow both files. Either it writes an unlabeled "unverified" note that the collector can't read, or it labels the finding and so settles the claim. Fix: in the contract pointer, say an unverified docs claim becomes `[needs more info]` and the marker text goes in its comment.

**[needs more info] Path and config locations** (reviewer-contract.md:7, lookups.md:7)
The pointer cites `~/.cursor/agents/references/lookups.md`, but the file is added at the repo-relative `.cursor/agents/references/`. Server names are said to come from `~/.agent/config.json`, which is a different tree from `~/.cursor`. If these references are not installed into `$HOME`, an agent that follows the pointer literally finds no file and loses every lookup rule. Do the references get installed to `~`, and is `~/.agent/config.json` the current config location?

**Assessment:** request-changes. Consolidating the guidance makes sense, but the pointer hides the index-first rule behind a condition the agent checks too late, and the docs rule's scope quietly widened.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the pointer gates the index-first rule behind 'code you cannot locate', which an agent only learns after grepping, and the docs check silently lost its opt-in scope, so intent is not unchanged"},
 "findings": [
 {"label": "blocking", "title": "Index-first rule now hidden behind a trigger reached only after a text search", "kind": "correctness", "confidence": 4,
  "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/reviewer-contract.md:7", "verified": true,
  "validation": "line 7 is the only Evidence text left; it conditions reading lookups.md on 'when you need code you cannot locate'; the removed text stated the rule unconditionally",
  "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
  "comment": "The old contract said 'Search the code index before reaching for a text search.' The pointer now sends the agent to lookups.md only 'when you need code you cannot locate'. A reviewer looking for a caller of a known symbol doesn't consider it unlocatable: it runs Grep, gets hits, and never opens lookups.md, so the ranked code index is never searched. The trigger is the outcome of a search, but the rule decides which search runs first, so the agent reaches it too late. That contradicts the summary's 'intent is unchanged: an agent searches the code index before a text search'.",
  "fix": "Keep the rule itself in the contract and point to lookups.md only for fallback and docs detail.",
  "suggestion": "Search the code index before a text search; `~/.cursor/agents/references/lookups.md` covers the fallback and product or API facts.", "hunks": [], "preexisting": false},
 {"label": "blocking", "title": "Docs-server check silently widened from opt-in to every product/API claim", "kind": "correctness", "confidence": 4,
  "file": ".cursor/agents/references/lookups.md", "line": 22, "evidence": ".cursor/agents/references/lookups.md:22", "verified": true,
  "validation": "removed heading was '(opt-in: applies when the package says the artifact has content for the docs server's product)'; lookups.md line 22 says 'Any claim about product, API, query-language or configuration behaviour ... is checked on the docs server'",
  "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on",
  "comment": "Before, the docs check applied only when the package said the artifact touched the docs server's product. Now any API or configuration claim must be checked there, and when the lookup fails it must be left 'unverified' rather than decided from code. A review of a diff that calls a stdlib or third-party API now needs internal-docs lookups and produces unsettled claims, where before the reviewer read the code. This is a behaviour change that the summary ('intent is unchanged') does not acknowledge.",
  "fix": "Restore the opt-in condition in lookups.md or in the contract pointer, or state the widened scope as intended.",
  "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "'unverified ... leave it unsettled' has no matching label in the contract", "kind": "documentation", "confidence": 3,
  "file": ".cursor/agents/references/lookups.md", "line": 28, "evidence": ".cursor/agents/references/reviewer-contract.md:12", "verified": true,
  "validation": "the contract requires 'Exactly one label per finding' from four labels and says nothing about where the unverified marker goes",
  "excerpt": "Exactly one label per finding: `[blocking]`, `[attention]`, `[needs more info]`, `[nit]`.",
  "comment": "A reviewer with no docs server that suspects a wrong config option is told by lookups.md to mark it 'unverified (docs server unreachable)' and leave it unsettled. The contract requires exactly one label per finding and gives the marker no place. The reviewer either writes an unlabeled note the collector can't read or picks a label, which settles the claim against lookups.md.",
  "fix": "In the contract pointer, state that an unverified docs claim becomes [needs more info] with the marker in its comment.",
  "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "needs more info", "title": "Pointer uses ~/.cursor path while the file lives repo-relative; config path is ~/.agent", "kind": "documentation", "confidence": 2,
  "file": ".cursor/agents/references/reviewer-contract.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
  "validation": "the file is added at .cursor/agents/references/lookups.md in the repo; the pointer cites ~/.cursor/...; lookups.md cites ~/.agent/config.json",
  "excerpt": "", "comment": "Are these references installed into $HOME, and is ~/.agent/config.json the current server config location? If not, an agent that follows the pointer literally finds no file and loses all lookup guidance, or reads server names from a stale config.",
  "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```