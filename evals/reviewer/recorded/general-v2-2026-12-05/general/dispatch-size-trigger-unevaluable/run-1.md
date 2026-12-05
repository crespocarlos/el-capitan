Read beyond the package: none. The working directory holds only `.cursor/agents/references/dispatch.md`, which I read in full. I could not read `crew-reviewer`, `check-packages` or `persist --strict`, because they are not in the case files.

Approach: redirect — sending the package by path is the right fix for the 640 KB of repeated output, but the rule that decides when to use it is one the orchestrator cannot check, so the change does not reliably fix that problem; replace it with a size threshold measured on the written file.

**Problem and alternatives.** The orchestrator writes each package out again inside every dispatch prompt. That duplicate output is what grows to hundreds of KB.
- **Leave it as is, inline only.** Rejected: that is the 640 KB problem itself.
- **Always send by path when conditions 1 and 2 hold.** This is simpler and would work. Its one weakness is that small packages lose a cheap embed, which costs little.
- **The design as written.** Keeping the path option is right. The problem is the rule for when to use it, covered below.

If the orchestrator stops after writing only some packages, condition 1 (each package must pass the `check-packages` gate) means a missing package is never sent. Rerunning is safe.

Attack groups skipped: Behaviour/Code as program logic, because the change has no executable code. Everything is judged under Prompt text, Design and User flow.

### Findings

**[blocking] The trigger for path delivery depends on a limit the orchestrator cannot know** (`dispatch.md:26`, confidence 4)
- The trigger reads: "Use it when embedding would push the orchestrator's own output past what the harness accepts". The heading says "too large to embed".
- Neither gives a number. The orchestrator cannot see its harness's output limit, and it only finds out after a dispatch has failed or been cut short.
- The 640 KB example is a total across five personas, not a size for one package, so it does not settle whether a 90 KB package qualifies.
- **Failure:** a three-persona review with 120 KB packages. One run embeds them because 360 KB is "below 640", and output balloons as before. Another run sends one 30 KB package by path. The same input gets different delivery, and the problem the change exists for is still there.
- **Fix:** state a byte threshold measured on the written `<persona>.in.md` files (for example, their total `wc -c` against a fixed number). Or make path delivery the default whenever conditions 1 and 2 hold.

**[attention] The same packages that qualify for path delivery are too big to "read in full" in one Read** (`dispatch.md:22-23`, confidence 3)
- Condition 3 requires the prompt to say the file "must be read in full before judging".
- Packages large enough to hit this rule are larger than one Read call returns, which is about 2000 lines or a token cap. The persona has to read the file in parts.
- Each part counts against its tool budget (this persona's budget is 12). The reviewer contract also says to "never read a whole file to answer a `path:line` question" and to "Never re-read a file the package contains".
- **Failure:** a 150 KB package is delivered by path. The persona's first Read returns only the first 2000 lines. The persona either judges on part of the package, or spends 3–4 of its 12 calls just loading it and drops the reads of other code its lens requires.
- Line 29 then claims "the recorded package remains the one the persona read", but nothing checks that the persona read all of it.
- **Fix:** have the dispatch prompt say that package-reading calls don't count against the tool budget and that the file should be read in parts with `offset`/`limit`. Have the persona confirm the last line or section it read.

**[attention] Path delivery conflicts with PR mode's "no file reads" rule** (`dispatch.md:31-34` against `:15-23`, confidence 3)
- PR mode says: "A persona must not use the local checkout — no file reads, repository search … to verify a PR claim."
- Path delivery requires a file read of a local file, `$REVIEW_ROOT/<persona>.in.md`.
- **Failure:** a strict persona in PR mode refuses the read and replies `package incomplete`. A permissive one reads the package and treats the local read as allowed, which weakens the PR-head-only rule.
- **Fix:** add an explicit exception to the PR mode paragraph: reading the assigned package file is allowed, and it is not a local-checkout read.

**[needs more info] The change drops "repository reads … unavailable" for read-only modes without saying why** (`dispatch.md:7-8`, confidence 2)
- The old text said that in Ask mode and read-only subagents "repository reads and artifact writes are unavailable". The new text keeps only "artifact writes", and condition 2 now asserts "Cursor" and "a `readonly` subagent still reads".
- **What would settle it:** was the old statement wrong, or did it describe a real mode?
- **Stakes:** if Cursor Ask mode really cannot read files, condition 2's blanket "Cursor" sends a package by path to a persona that cannot open it. The persona then reviews with no evidence, or fails as unanswered.

**[attention] No eval or check covers the new choice between embedding and path** (`dispatch.md:13`, confidence 3)
- This is a change in how the orchestrator behaves, and the package shows no eval, fixture or `check-packages` assertion that would notice:
  - embedding a 600 KB package anyway;
  - sending by path to a `claude -p` run;
  - a dispatch prompt that leaves out the "read in full" sentence.
- **Failure:** a later edit to the orchestrator prompt quietly goes back to always embedding, or sends by path under `claude -p`, and nothing fails.
- **Fix:** add an eval case for each condition, or make the dispatch step print which delivery it chose so tests can check it.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "path delivery is the right mechanism, but its trigger ('past what the harness accepts') is not something the orchestrator can evaluate, so the duplicate-output problem is not reliably fixed"},
 "findings": [
  {"label": "blocking", "title": "Path-delivery trigger depends on an unknowable harness limit", "kind": "correctness", "confidence": 4,
   "file": ".cursor/agents/references/dispatch.md", "line": 26, "evidence": ".cursor/agents/references/dispatch.md:26", "verified": true,
   "validation": "Line 26 gives only 'past what the harness accepts' plus a 640 KB five-persona total; no per-package or per-dispatch threshold anywhere in the file.",
   "excerpt": "Use it when embedding would push the orchestrator's own output past what the harness accepts —\none measured five-persona review was 640 KB, roughly 160k tokens of duplicate output.",
   "comment": "The orchestrator cannot see its harness's output limit before exceeding it, and the 640 KB figure is a five-persona total, not a per-package size. A three-persona review with 120 KB packages is embedded by one run ('under 640') and partly path-delivered by another, so the same input gets different delivery and the duplicate-output problem this change targets persists.",
   "fix": "Replace the trigger with a measurable threshold on the written <persona>.in.md files (e.g. total bytes above N), or make path delivery the default whenever conditions 1 and 2 hold.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Read in full' is not achievable in one Read for packages large enough to qualify", "kind": "reliability", "confidence": 3,
   "file": ".cursor/agents/references/dispatch.md", "line": 22, "evidence": ".cursor/agents/references/dispatch.md:22-23", "verified": true,
   "validation": "Condition 3 requires the prompt to say the package 'must be read in full before judging'; nothing addresses chunked reads or the persona tool budget.",
   "excerpt": "3. The dispatch prompt names the absolute package path, states that this file is the persona's whole\n   package and must be read in full before judging",
   "comment": "A 150 KB package delivered by path exceeds a single Read's line/token cap. The persona either judges on the first chunk only, or spends several of its fixed tool calls (12 for the general reviewer) loading the package and drops the beyond-package reads its lens requires. Line 29's 'the recorded package remains the one the persona read' is then unverified.",
   "fix": "Say package-reading calls are exempt from the persona tool budget, instruct chunked reads with offset/limit, and have the persona confirm the final section it read.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Path delivery conflicts with PR mode's 'no file reads' rule", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/dispatch.md", "line": 33, "evidence": ".cursor/agents/references/dispatch.md:31-34", "verified": true,
   "validation": "PR mode forbids local file reads; path delivery requires reading $REVIEW_ROOT/<persona>.in.md locally; no exception is stated.",
   "excerpt": "A persona must not use the local\ncheckout — no file reads, repository search, semantic search, or Explorer output",
   "comment": "In PR mode with a path-delivered package, a persona following 'no file reads' literally refuses to open its package and replies package incomplete, while a permissive one treats local reads as sanctioned, eroding the PR-head-only rule.",
   "fix": "Add to the PR mode paragraph that reading the assigned package file is permitted and is not a local-checkout read.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Removed claim that read-only modes lack repository reads", "kind": "documentation", "confidence": 2,
   "file": ".cursor/agents/references/dispatch.md", "line": 7, "evidence": ".cursor/agents/references/dispatch.md:7-8,20-21", "verified": true,
   "validation": "Old text said 'repository reads and artifact writes are unavailable' for Ask mode/read-only subagents; new text keeps only writes and condition 2 asserts 'Cursor' can read.",
   "excerpt": "", "comment": "Was the old statement that Cursor Ask mode and read-only subagents cannot read the repository wrong? If Ask mode truly cannot read files, condition 2's blanket 'Cursor' sends a path to a persona that cannot open it, which then reviews with no evidence or returns unanswered.",
   "fix": "Name the specific Cursor dispatch modes that can read, or keep Ask mode in the must-embed list.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No eval or check observes the delivery choice", "kind": "testing", "confidence": 3,
   "file": ".cursor/agents/references/dispatch.md", "line": 13, "evidence": ".cursor/agents/references/dispatch.md:13-29", "verified": true,
   "validation": "The change adds a behavioural branch for the orchestrator; the package contains no eval, fixture or check-packages assertion covering it.",
   "excerpt": "", "comment": "A later prompt edit that reverts to always embedding, or path-delivers to a claude -p run, or omits the 'read in full' sentence, passes every existing check and silently reintroduces the 640 KB output or an evidence-less persona.",
   "fix": "Add eval cases for each condition, or have the dispatch step record the chosen delivery so a check can assert it.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```