Read beyond the package: none. The working tree holds only the two changed files, and I read `critic-contract.md` in full.

Approach: endorse. Putting lookup guidance in one shared reference, with a pointer in each contract, is the right way to stop the same rule from drifting across agent files. One problem: the new reference's default placement rule conflicts with the critic contract's last-line rule.

Attack groups skipped: Behaviour (code) and User flow beyond the dispatch path. This change is prompt text only, so the Prompt text, Design and Code (convention) groups applied.

**[blocking] The `lookups.md` note placement conflicts with the critic contract's Verdict-last rule.**
`lookups.md:17-18` says: "Your own file says where that line goes; without such a place, put it at the end." The critic contract never says where that note goes. It does say: "a reply whose last line is not the Verdict line is treated as incomplete, not as approval" (`critic-contract.md:18-20`).

Failure scenario: a critic is dispatched without the code index, or a `code_search` call fails. It follows `lookups.md` and puts `code search unreachable: used text search` at the end, after `Verdict: 0 finding(s)`. `crew-specwriter` then sees a last line that isn't the Verdict line, treats a clean pass as incomplete, and re-dispatches or stalls.

The critic contract is the only consumer this diff wires up, so the first real fallback hits this. Fix: give the note a place in the critic contract, for example "put any lookup note immediately before the Verdict line". Or change the `lookups.md` default to "at the end, before any closing outcome line your file requires".

**[attention] The "moves into one shared reference" claim can't be checked, so the guidance may now live in two places.**
The summary says the guidance *moves*, but the diff only adds it. No other agent or critic file is in the package, so I can't see whether the older copies were removed. If any persona still has its own code-search or docs-lookup wording (a different note string, or "settle from code"), that agent gets two rules, and they will drift apart. Fix: delete the old wording in the same change, or state that none existed.

**[needs more info] Two different config roots are used.**
The pointer is `~/.cursor/agents/references/lookups.md`, but the server list is read from `~/.agent/config.json` `mcp` (`lookups.md:7`). If Cursor-dispatched critics don't have `~/.agent/config.json`, or the servers are named differently there, the critic can't tell which servers count as "the code index" or "the docs server". It would then mark every product claim `unverified`. Which harness owns that file, and is it present wherever critics run?

**[needs more info] The pointer uses a home-directory path, but the file is added under the repo's `.cursor/`.**
`critic-contract.md:8` points to `~/.cursor/...`, while the diff creates `.cursor/agents/references/lookups.md` in the repository. If no install step copies it to `~`, the critic follows a reference that doesn't resolve and falls back to unguided lookups.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the shared reference is the right mechanism, but its default 'put it at the end' placement collides with the critic contract's rule that the last line must be the Verdict line, so the first critic fallback is read as incomplete"},
 "findings": [
  {"label": "blocking", "title": "lookups.md default 'put it at the end' breaks the critic contract's Verdict-last rule", "kind": "correctness", "confidence": 5,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/lookups.md:17", "verified": true,
   "validation": "lookups.md says 'Your own file says where that line goes; without such a place, put it at the end.' critic-contract.md names no place for the note and says 'a reply whose last line is not the Verdict line is treated as incomplete, not as approval'.",
   "excerpt": "say so in one line of your output: `code search unreachable: used text search`. Your own file says\nwhere that line goes; without such a place, put it at the end.",
   "comment": "A spec critic dispatched without the code index (or with a failing code_search call) follows lookups.md and writes `code search unreachable: used text search` at the end of its reply, after `Verdict: 0 finding(s)`. The critic contract makes crew-specwriter treat any reply whose last line is not the Verdict line as incomplete, so a clean pass is read as a budget stop. The critic contract is the only consumer this diff wires up, so every critic that falls back to text search hits this.",
   "fix": "Name a place for the lookup note in the critic contract (for example immediately before the Verdict line), or change the lookups.md default to 'at the end, before any closing outcome line your file requires'.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Moves' into lookups.md, but no removal of prior lookup guidance is shown", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 1, "evidence": ".cursor/agents/references/lookups.md:1", "verified": true,
   "validation": "The diff only adds lookups.md and a pointer; the package holds no other agent files, so any older copies of the lookup rules are not shown as deleted.",
   "excerpt": "", "comment": "The change summary says lookup guidance moves into one shared reference, but the diff only adds it. Any persona that still has its own code-search or docs rule (a different fallback note, or permission to settle a fact from code) now gives that agent two rules that disagree, and they will drift further apart with each edit.",
   "fix": "Delete the superseded wording in the same change, or state in the summary that no earlier copy exists.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Server list read from ~/.agent/config.json while the reference lives under ~/.cursor", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7", "verified": true,
   "validation": "lookups.md names `~/.agent/config.json` `mcp`; the pointer uses `~/.cursor/agents/references/`.",
   "excerpt": "", "comment": "Which harness owns ~/.agent/config.json, and is it present wherever spec critics run under Cursor? If it is not, or the servers there are not named code_search/docs, the critic cannot identify its servers and will mark every product claim 'unverified (docs server unreachable)'.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Pointer targets ~/.cursor while the file is added to the repo's .cursor", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/critic-contract.md:8", "verified": true,
   "validation": "The pointer is `~/.cursor/agents/references/lookups.md`; the diff creates `.cursor/agents/references/lookups.md` in the repository.",
   "excerpt": "", "comment": "Does an install step copy repo .cursor/agents into ~/.cursor/agents? If not, every critic follows a reference that does not resolve and does its lookups with no guidance.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```