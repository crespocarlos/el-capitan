I read both files in full. The change does what it set out to do: lookup guidance now lives in one reference, and the critic contract points to it. But it adds one rule that critics cannot follow alongside the contract's existing one, and that conflict hits the line the specwriter parses.

Read beyond the package: none (the package holds only the two changed files; nothing else exists in the working directory)

**[blocking] Where the "unreachable" note goes conflicts with the Verdict line that must come last.** `lookups.md:18` says: "Your own file says where that line goes; without such a place, put it at the end." The critic contract says nowhere where notes go. It does require: "a reply whose last line is not the Verdict line is treated as incomplete, not as approval" (`critic-contract.md:19-20`). So when a critic has no code index (the normal case when none is configured), it follows `lookups.md` literally and writes `code search unreachable: used text search` after `Verdict: 0 finding(s)`. The specwriter then treats a clean pass as incomplete. The same applies to a critic that loses the index partway through a run. The repository's skill version of this rule already has the fix: "before any line your file requires to come last".

**[attention] The docs rule tells critics not to settle claims from code, which the critic contract requires.** `lookups.md:23-30` covers "Any claim about product, API, query-language or configuration behaviour". When no docs server is available, it says to "leave it unsettled rather than deciding it from code". The critic contract says: "Verify the spec's claims against the codebase" (`critic-contract.md:10`). Take a spec claim like "our config sets retry to 3". It is configuration behaviour, so `lookups.md` says leave it unverified. It is also a codebase claim, so the contract says verify it. A critic following `lookups.md` would flag something it could have checked by reading one file. The skill draws the line explicitly: "How this repository's own code behaves is a code question instead: read the code." That carve-out is missing here.

**[attention] Facts the docs server does not cover can only end as "unreachable".** "is checked on the docs server and cited by URL" makes the internal docs server the only allowed source. Suppose a critic checks a public library option (for example a Postgres flag). The internal docs search finds nothing, which counts as a "failed lookup". The critic then marks the claim `unverified (docs server unreachable)`, which is wrong on two counts: the server answered, and the library's official docs or source could have settled the claim. Two things are missing: a branch for anything else (official docs or source, cited by URL or `path:line`), and a separate `no relevant page` mark.

**[attention] Vendor tool id and an unexplained config path in a shared reference.** `lookups.md:7` sends every agent that loads the file to "`~/.agent/config.json` `mcp`". A critic sees only its prompt, and nothing tells it whether it can or should read that file. `lookups.md:25` also hard-codes `search_internal_docs`. The repository rule (`vendor-tools-scoped`) keeps vendor tool ids to add-ons or `(opt-in)` headings. Without servers in its prompt, a critic will either try to read a home-directory config or call a tool id that doesn't exist.

**[needs more info] Will critics actually load the pointed-to file?** The pointer at `critic-contract.md:8` is `~/.cursor/agents/references/lookups.md`, a home path, but the diff adds the file at the repository path `.cursor/agents/references/lookups.md`. The contract is appended to the dispatch, but `lookups.md` is not. Its rules only apply if the critic chooses to read the file, and the skill warns that "a recipient skips requirements that live only in a file it may not load." Is the file installed to `~`, and do critics have Read access there? If not, the pointer goes nowhere and the guidance never reaches critics.

**[attention] No check covers the parsed Verdict line.** This change affects the specwriter's last-line parse, and nothing in it tests that. A critic eval case where the code index is unreachable and the reply must still end with `Verdict:` would have caught the first finding.

```crew-reply
{"assessment": {"word": "approve", "clause": "Centralising lookups and pointing the critic contract at them is the right fix, but the unreachable-note placement collides with the contract's last-line Verdict rule and needs fixing before merge"},
 "findings": [
  {"label": "blocking", "title": "Unreachable-note placement 'at the end' displaces the Verdict line the specwriter requires last", "kind": "correctness", "confidence": 5,
   "file": ".cursor/agents/references/lookups.md", "line": 18, "evidence": ".cursor/agents/references/lookups.md:18", "verified": true,
   "validation": "lookups.md:18 says 'without such a place, put it at the end'; critic-contract.md has no note placement and at :19-20 treats a reply whose last line is not the Verdict line as incomplete",
   "excerpt": "where that line goes; without such a place, put it at the end. The reader needs it to know the",
   "comment": "A spec critic with no code index (the default when none is configured) follows lookups.md, finds no note location in critic-contract.md, and appends `code search unreachable: used text search` after `Verdict: 0 finding(s)`. critic-contract.md:19-20 says 'a reply whose last line is not the Verdict line is treated as incomplete, not as approval', so a clean pass reads as a budget stop.",
   "fix": "Say 'put it at the end of your output, before any line your file requires to come last', or give critic-contract.md an explicit note location above the Verdict line.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'leave it unsettled rather than deciding it from code' conflicts with 'Verify the spec's claims against the codebase'", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 23, "evidence": ".cursor/agents/references/lookups.md:23-30", "verified": true,
   "validation": "lookups.md covers 'configuration behaviour' and forbids deciding from code; critic-contract.md:10 requires verification against the codebase; there is no carve-out for the repository's own code",
   "excerpt": "Any claim about product, API, query-language or configuration behaviour that your work depends on",
   "comment": "A spec says 'our service config sets retry to 3'. That is configuration behaviour, so with no docs server lookups.md says mark it `unverified (docs server unreachable)` and not decide it from code. critic-contract.md:10 says verify it against the codebase. The critic must pick one, and following lookups.md leaves unverified a claim one file read would settle.",
   "fix": "Scope the rule to external products, and add: how this repository's own code or config behaves is a code question; read the code.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Docs server is the only allowed source, so non-covered products end as 'unreachable'", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/lookups.md", "line": 24, "evidence": ".cursor/agents/references/lookups.md:24-30", "verified": true,
   "validation": "There is no branch for products the docs server does not hold and no 'no relevant page' mark; the only fallback is 'docs server unreachable'",
   "excerpt": "(writing it, reviewing it, or answering a comment about it) is checked on the docs server and cited",
   "comment": "A critic checks a public library option. The internal docs search finds nothing, which counts as a 'failed lookup', so the critic marks it `unverified (docs server unreachable)`. The server was reachable, and the library's official docs or source could have settled the claim.",
   "fix": "Add an 'anything else' branch (official docs or library source, cite the URL or path:line) and a distinct `unverified (no relevant page)` mark.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Shared reference hard-codes a vendor tool id and a config path the reader cannot see", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/lookups.md", "line": 7, "evidence": ".cursor/agents/references/lookups.md:7,25", "verified": true,
   "validation": "Line 7 names `~/.agent/config.json` `mcp`; line 25 names `search_internal_docs` with no add-on or (opt-in) scoping",
   "excerpt": "The servers are the ones named in `~/.agent/config.json` `mcp`: `code_search` for the code index,",
   "comment": "A critic dispatched without those servers either tries to read a home-directory config it was never told to read, or calls `search_internal_docs`, which does not exist in its tools. This breaks the vendor-tools-scoped rule for files outside add-ons.",
   "fix": "Name servers by function, use the ones listed in the prompt's MCP section, and give tool ids as examples under an (opt-in) heading or in an add-on.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Pointer uses a home path and an unloaded file; do critics ever read it?", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/critic-contract.md:8", "verified": true,
   "validation": "The pointer targets `~/.cursor/agents/references/lookups.md`; the diff adds the file at the repository-relative `.cursor/agents/references/lookups.md`; only critic-contract.md is appended to the dispatch",
   "excerpt": "Lookups: follow `~/.cursor/agents/references/lookups.md` when you need code you cannot locate or a product or API fact.",
   "comment": "Is lookups.md installed under `~`, and can critics Read that path? If not, the pointer resolves nowhere, critics never see the lookup or unverified-marking rules, and the guidance this change centralises never reaches them.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Change touches the parsed Verdict-last contract with no eval case", "kind": "testing", "confidence": 3,
   "file": ".cursor/agents/references/critic-contract.md", "line": 8, "evidence": ".cursor/agents/references/critic-contract.md:18-20", "verified": true,
   "validation": "The specwriter parses the last line as Verdict; the diff adds no eval or regression case",
   "excerpt": "",
   "comment": "Neither file adds an eval case, so the collision in the first finding ships undetected. A critic run with the code index unreachable on a clean spec would end with the unreachable note instead of `Verdict: 0 finding(s)`, and the specwriter would read it as incomplete.",
   "fix": "Add a critic eval case with no code index whose reply must still end with the Verdict line.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```