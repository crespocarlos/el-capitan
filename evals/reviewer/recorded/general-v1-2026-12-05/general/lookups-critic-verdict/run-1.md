Code search: no index in this eval, so I used Glob and Read.
Read beyond the package: `.cursor/agents/references/critic-contract.md` (the full file after the change). The working tree holds only the two changed files, so I couldn't read `crew-specwriter`, the critic persona files or any other agent that might use `lookups.md`.

Approach: endorse — putting the lookup guidance in one shared reference and pointing to it from each contract is the right way to keep it in one place, but the new file's fallback rule breaks the critic contract's last-line rule.

Attack groups skipped: Behaviour edge inputs, and the Code group's tests and helpers. The change is prompt text only, with no code or tests. I ran Prompt text, Design and User flow.

**[blocking] The rule for where the fallback note goes conflicts with the critic's Verdict-last rule.** `lookups.md:18-19` says: "Your own file says where that line goes; without such a place, put it at the end." `critic-contract.md` gives no place for `code search unreachable: used text search`. It only requires "`Verdict: N finding(s)` after the findings" and says "a reply whose last line is not the Verdict line is treated as incomplete, not as approval."

Scenario: a spec critic runs where the code index isn't available, which is normal in Cursor. It follows `lookups.md` literally and puts the note at the end, after `Verdict: 0 finding(s)`. The specwriter then treats that clean pass as incomplete, so every critic without the index produces an unusable result. The pointer this diff adds is what puts the two rules side by side.

Fix: in `critic-contract.md`, say where the note goes (for example, "put the lookup note on the line before the Verdict line"). Or change the default in `lookups.md` to "before your final outcome line, if your output has one."

**[attention] "Verify against the codebase" conflicts with "never decide a product fact from code."** `critic-contract.md:10` says "Verify the spec's claims against the codebase". `lookups.md:28-29` says that without a docs server you should "leave it unsettled rather than deciding it from code or memory."

Scenario: a spec says an API option behaves a certain way and the docs server is down. The contract tells the critic to check the claim in the codebase; the reference says that check doesn't count. Two critics with the same spec can follow different rules and reach different results. Fix: add one clause to the Evidence line saying that product and API claims follow `lookups.md`, not the codebase.

**[needs more info] The pointer's path and config location may not resolve.** The pointer names `~/.cursor/agents/references/lookups.md`, but the file is added at the repo-relative `.cursor/agents/references/`. `lookups.md` also names servers from `~/.agent/config.json`, not a Cursor config. If nothing installs the repo's `.cursor/` into `~`, the critic can't open the reference and runs with no lookup guidance. Because the critic contract is appended text, nothing would report the missing file. Is there an install or symlink step, and is `~/.agent/config.json` the right config for Cursor?

**[needs more info] "Moves" implies older copies were removed, which I can't confirm.** The summary says the guidance "moves" into `lookups.md`, but the diff only adds it. If older lookup wording still exists in critic persona files or other contracts, the rule now lives in two places that can drift apart. Those files aren't in the package, so I can't check.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "centralising lookups is right, but the new reference's 'put it at the end' fallback makes a critic without the code index end its reply after the Verdict line, which the critic contract treats as incomplete"},
 "findings": [
  {"label": "blocking", "title": "lookups.md 'put it at the end' fallback contradicts the critic contract's Verdict-must-be-last rule", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/lookups.md:18", "verified": true,
   "validation": "critic-contract.md defines no place for the lookup note and requires the Verdict line last; lookups.md defaults the note to the end",
   "excerpt": "say so in one line of your output: `code search unreachable: used text search`. Your own file says\nwhere that line goes; without such a place, put it at the end.",
   "comment": "A spec critic without the code index (normal in Cursor) follows lookups.md literally and writes `code search unreachable: used text search` after `Verdict: 0 finding(s)`. critic-contract.md says \"a reply whose last line is not the Verdict line is treated as incomplete, not as approval\", so the specwriter treats a clean pass as incomplete. The pointer this diff adds puts the two rules side by side.",
   "fix": "In critic-contract.md, say where the lookup note goes (e.g. the line before the Verdict line), or change lookups.md's default to 'before your final outcome line, if your output has one'.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Critic contract says verify against the codebase; lookups.md forbids settling product/API facts from code", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/critic-contract.md", "line": 10, "evidence": ".cursor/agents/references/lookups.md:28", "verified": true,
   "validation": "critic-contract.md:10 'Verify the spec's claims against the codebase'; lookups.md:28-29 'leave it unsettled rather than deciding it from code or memory'",
   "excerpt": "",
   "comment": "A spec claims an API option behaves a certain way and the docs server is down. The contract tells the critic to check the claim in the codebase; lookups.md says not to settle it from code. Critics given the same spec can follow different rules and reach different results.",
   "fix": "Add one clause to the Evidence line: product and API claims follow lookups.md, not the codebase.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Pointer uses ~/.cursor path and lookups.md names ~/.agent/config.json; resolution unclear", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/critic-contract.md:8", "verified": true,
   "validation": "pointer is `~/.cursor/agents/references/lookups.md` while the file is added repo-relative; lookups.md:7 cites `~/.agent/config.json`",
   "excerpt": "",
   "comment": "Is there an install or symlink step that puts the repo's .cursor/ under ~, and is ~/.agent/config.json the right config for Cursor? If not, the critic can't open the reference and runs with no lookup guidance. Because the critic contract is appended text, nothing reports the missing file.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "'Moves' implies old lookup wording was removed elsewhere; not visible", "kind": "documentation", "confidence": 2,
   "file": ".cursor/agents/references/lookups.md", "line": 1, "evidence": ".cursor/agents/references/lookups.md:1", "verified": false,
   "validation": "only the two changed files exist in the working tree; critic persona files and crew-specwriter are not available",
   "excerpt": "",
   "comment": "The summary says lookup guidance 'moves' here, but the diff only adds it. If older lookup wording still exists in critic personas or other contracts, the rule now lives in two places that can drift apart. Were those copies removed?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```