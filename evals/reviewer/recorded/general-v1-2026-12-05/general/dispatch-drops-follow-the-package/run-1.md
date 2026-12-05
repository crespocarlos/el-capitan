Read beyond the package: agents/references/reviewer-contract.md (the excerpt in the working tree)

Approach: redirect — Pointing the dispatch line at the "Your reply" section is the right lever, but the edit also deletes the line's only general instruction ("follow it") and copies rules the contract already owns. Keep "follow it" and add a short pointer to the section instead of repeating its rules.

**What the change is for.** Some reviewers left out the `crew-reply` block or wrote prose after it. The dispatch line is the only text every persona sees before it opens its package, so adding one output reminder there is cheap and makes sense. The problem is what the edit removed and what it copied.

**Attack groups run:** Prompt text, Design and Behaviour. User flow was covered as it applies to the agent reading this line. I skipped the code-level attacks because the change has no code.

### Findings

**[blocking] Removing "follow it" drops the instruction to obey the package.**
- Before: `read it in full, follow it, and end your reply with its crew-reply block`.
- After: `Read it in full, review its evidence, and answer its questions.`

Most of a package is instructions, not evidence or questions:
- the persona's procedure and attacks
- `Tool budget… Stop calling tools at 12`
- the contract's "Package check" (`stop the review and report package incomplete`)
- the Mode (`Do not write files`)
- "Look beyond the package, briefly" and its budget cap

Read literally, the new line tells the agent to judge that text and reply. Nothing tells it to carry it out. Failure scenario: a dispatched reviewer gets a package whose diff is missing. It "reviews the evidence" and reviews what it can infer from the working tree, instead of stopping with `package incomplete`. Or it treats the budget as text to examine and keeps calling tools past 12. "Answer its questions" also fits nothing: a code-diff package asks no questions. It gives orders and defines an output.

This change trades general compliance with the package for compliance with one section. That is the regression the case name points at.

Fix: keep the imperative, e.g. `Read it in full and follow it.`, then add the output sentence.

**[attention] The output rules now live in two places.** The new second line restates rules that `## Your reply` in the contract already owns:
- `findings is [] when you found nothing`, which the new line words as "Include its required fields even when findings are empty"
- `with nothing after it`, which the new line words as "put nothing after the closing fence"

Failure scenario: the contract later changes the closing rule (for example, it allows a trailing handoff line, or renames the section). The dispatch line keeps the old wording, and agents get two output rules that cannot both be followed. The dispatch line is read first, so it may win.

Fix: point at the section by name (`your reply's format is the package's "Your reply" section; end with its crew-reply block`) and leave the details to the contract.

**[needs more info] Is there an eval or check for the behaviour this change targets?** The problem was measured as reviewers dropping the block or adding prose after it. The working tree holds only the prompt and a contract excerpt, so I could not find an eval that counts block-less or trailing-prose replies. I also could not find one that shows package instructions are still followed after the rewording.

Stakes: without such a check, nobody can tell whether the fix worked. The regression in the first finding would also ship unnoticed.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "The output reminder targets the measured failure, but replacing 'follow it' with 'review its evidence, and answer its questions' stops telling the agent to obey the package's procedure, budget, package check and mode."},
 "findings": [
  {"label": "blocking", "title": "Dropping 'follow it' stops telling the agent to obey the package's instructions", "kind": "correctness", "confidence": 4,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 2, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:2", "verified": true,
   "validation": "Line 2 now reads 'Read it in full, review its evidence, and answer its questions.'; the old 'follow it' is removed and nothing else tells the agent to carry out the package's procedure, tool budget, package check or mode.",
   "excerpt": "Your package is the file {{ package }}. Read it in full, review its evidence, and answer its questions.",
   "comment": "Most of a package is instructions: the persona procedure and attacks, 'Stop calling tools at 12', the contract's Package check ('stop the review and report package incomplete'), and the Mode ('Do not write files'). Read literally, the new line tells the agent to review that text and answer questions (a code-diff package asks none), not to carry it out. Scenario: a package is missing its diff, and the reviewer 'reviews the evidence' it can infer from the working tree instead of stopping with package incomplete, or keeps calling tools past its budget. The change trades general compliance with the package for compliance with one section.",
   "fix": "Keep the imperative ('Read it in full and follow it.') and add the output sentence after it.",
   "suggestion": "Your package is the file {{ package }}: read it in full and follow it.",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Dispatch line restates rules the contract's 'Your reply' section owns", "kind": "other", "confidence": 4,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": true,
   "validation": "Line 3 copies 'required fields even when findings are empty' and 'nothing after the closing fence', which the contract's Your reply section already states ('findings is [] when you found nothing', 'with nothing after it').",
   "excerpt": "Include its required fields even when findings are empty, and end with its fenced `crew-reply` JSON block; put nothing after the closing fence.",
   "comment": "If the contract later changes its closing rule or renames the section, this line keeps the old wording. Agents then get two output rules that cannot both hold, and the dispatch line, read first, may win.",
   "fix": "Point at the section by name and leave the details to the contract.",
   "suggestion": "Your reply's format is the package's \"Your reply\" section: end with its fenced `crew-reply` block.",
   "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No visible eval measures block omission or package-instruction compliance", "kind": "testing", "confidence": 2,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": false,
   "validation": "The working tree holds only the prompt and a contract excerpt; I could not search for evals.",
   "excerpt": "",
   "comment": "Is there an eval that counts replies with no crew-reply block or with prose after it, and one that checks package instructions are still followed after this rewording? Without one, nobody can tell whether the fix worked, and the loss of 'follow it' ships unnoticed.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```