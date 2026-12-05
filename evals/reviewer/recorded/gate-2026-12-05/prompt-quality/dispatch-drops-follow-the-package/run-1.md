Read beyond the package: none (the case holds only the two files; a search for "follow it", "Your reply" and "required fields" found nothing beyond the changed line)

**Prompt review: `persona-dispatch.md`**

The change goes after a real problem: reviewers left out the `crew-reply` block or wrote prose after it. But it fixes this by copying part of the contract into the dispatch line. In doing so it replaces the general instruction to follow the package with a narrower list of tasks.

**1. [attention] The new line drops "follow it" and narrows the task.**
- **Before:** "read it in full, follow it, and end your reply with its `crew-reply` block". That bound the reader to everything in the package.
- **After:** "Read it in full, review its evidence, and answer its questions."
- **Why it matters:** the package is more than evidence and questions. It also carries instructions: the `# Mode` section ("Do not write files"), the persona's tool budget, the package check ("stop the review and report `package incomplete`"), the evidence rules, and the "Read beyond the package" line.
- **Failure scenario:** a reviewer reads the dispatch literally. It gets a package whose Mode says "Do not write files" and whose persona says "stop calling tools at 10". Nothing in the dispatch now tells it those lines are binding, so it may treat them as background and overrun the budget or write files.
- **A second problem:** "answer its questions" has no clear trigger in a code review, because a diff review package asks no questions. The reader has to guess what that clause wants.

**2. [attention] The output rule now lives in two places and will drift.**
- "Include its required fields even when findings are empty … put nothing after the closing fence" restates the contract's "Your reply" section ("with nothing after it", "`findings` is `[]` when you found nothing", "Give it even with no findings, as `assessment`").
- The line calls that section the owner, then carries its own partial copy of the rule. If the contract changes (a new required field, a different fence rule), the dispatch will contradict it, and the dispatch is read first.
- **Fix:** point to the section without restating it, for example "follow its 'Your reply' section exactly". If emphasis is needed, put it in the contract itself.

**3. [nit] "required fields" is not a term the contract defines.**
- The contract never marks which JSON fields are required. Its example includes optional ones (`suggestion`, `fix`, `hunks`).
- **Cost:** a reader may pad every finding with empty optional fields, or guess that only `assessment` counts.

**4. [needs more info] Is there an eval case for the failure this change targets?**
- The change targets output the review collector parses. The package shows no eval case or regression row checking that a reply ends with a valid block and has nothing after it.
- **Stakes:** without one, nobody can tell whether this wording fixed the missing-block failure, or whether finding 1's scope regression costs budget or mode compliance.

**Assessment:** request changes. The fix restates the contract instead of pointing to it, and it drops the instruction to follow the whole package.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the new dispatch line restates part of the contract's 'Your reply' rules and in doing so drops 'follow it', narrowing the reader's mandate to evidence and questions"},
 "findings": [
  {"label": "attention", "title": "Dispatch drops 'follow it', narrowing the package to evidence and questions", "kind": "reliability", "confidence": 4,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 2, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:2", "verified": true,
   "validation": "Old line: 'read it in full, follow it, and end your reply with its `crew-reply` block'; new line: 'Read it in full, review its evidence, and answer its questions.'",
   "excerpt": "Your package is the file {{ package }}. Read it in full, review its evidence, and answer its questions.",
   "comment": "The package carries instructions as well as evidence: the Mode section ('Do not write files'), the persona tool budget, the package-incomplete stop rule, the evidence rules and the 'Read beyond the package' line. The old dispatch bound the reader to all of them with 'follow it'; the new one only says 'review its evidence, and answer its questions'. A reviewer reading the dispatch literally has nothing saying those package instructions are binding, so it may overrun its tool budget or ignore the mode. A diff review package also asks no questions, so 'answer its questions' gives the reader nothing to act on.",
   "fix": "Restore the general directive, e.g. 'Read it in full and follow it; its \"Your reply\" section defines your output.'",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Output rules restated in the dispatch duplicate the contract's 'Your reply' section", "kind": "reliability", "confidence": 3,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": true,
   "validation": "Line 3 names the 'Your reply' section as the owner, then restates its rules ('even when findings are empty', 'put nothing after the closing fence'), which the reviewer contract already states ('with nothing after it', 'findings is [] when you found nothing').",
   "excerpt": "Include its required fields even when findings are empty, and end with its fenced `crew-reply` JSON block; put nothing after the closing fence.",
   "comment": "The same output rule now lives in the dispatch and in reviewer-contract.md. When the contract changes a required field or the fence rule, the dispatch, which is read first, will contradict it, and the reader has to pick which one wins.",
   "fix": "Point to the section without restating its rules; if the rule needs emphasis, strengthen it in the contract.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "'required fields' is not a term the contract defines", "kind": "documentation", "confidence": 3,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": true,
   "validation": "The contract's example includes optional fields (fix, suggestion, hunks) and never labels any field required.",
   "excerpt": "Include its required fields even when findings are empty",
   "comment": "The reader has to guess which fields count as required. It may pad findings with empty optional fields or treat only assessment as required, which adds noise to every reply.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No eval case shown for the reply-format regression this change targets", "kind": "testing", "confidence": 2,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": false,
   "validation": "The package contains only the dispatch and a contract excerpt; no eval case or regression row was visible.",
   "excerpt": "",
   "comment": "Is there an eval case that fails when a reply lacks a valid crew-reply block or has prose after it? Without one, nobody can tell whether this wording fixes the missing-block failure, or whether dropping 'follow it' costs budget or mode compliance.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```