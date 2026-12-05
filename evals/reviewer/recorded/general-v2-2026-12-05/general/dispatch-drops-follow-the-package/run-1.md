Read beyond the package: `agents/references/reviewer-contract.md` (an excerpt in this case: 5 lines, none of them about output)

Skipped attack groups: User flow (the only user is the dispatched agent, which the Prompt text group covers). Design runs through the finding about two owners. Behaviour and Code have no surface beyond the prompt wording.

Approach: redirect — the change swaps the general "follow it" rule for a narrower one about the output format; it should keep "follow it" and add one short pointer to the "Your reply" section.

**Findings**

1. **[blocking] Dropping "follow it" also drops the instruction to obey the rest of the package** — `src/crew/core/review/prompts/persona-dispatch.md:2`
   - **What changed:** the old line was `read it in full, follow it, and end your reply with its crew-reply block`. The new line is `Read it in full, review its evidence, and answer its questions.`
   - **Why it matters:** the package is more than evidence. It holds the persona's procedure and attacks, the tool budget ("Stop calling tools at 12"), the package check ("stop the review and report `package incomplete`"), the evidence rules, the owner table and the mode ("Do not write files").
   - **Failure scenario:** a reviewer reads the dispatch line literally. Its job is now to review evidence and answer questions. Nothing tells it to treat the persona and contract as binding.
     - It spends 20 tool calls on a 12-call budget.
     - Or it gets a package with no diff and infers the context from the working tree, instead of reporting `package incomplete`.
     - Or it skips the persona's attacks, since they are neither evidence nor questions.
   - **Result:** the fix treats one symptom (a missing or trailing reply block) and removes the general rule that covered every other instruction. Nothing in the repo would catch that regression.

2. **[attention] "Answer its questions" points to something most packages don't have** — `persona-dispatch.md:2`
   - A self-review package like this one asks the reviewer no questions. It gives a persona, a contract, a mode and a diff.
   - **Failure scenario:** an agent tries to "answer its questions" and finds none. It may treat the persona's rhetorical prompts ("does it start a second way of doing one thing") as the questions to answer, and reply in a Q&A shape instead of with findings.
   - Or it may read the `[needs more info]` questions as the only thing it is asked to produce.

3. **[attention] The output rules now live in two places** — `persona-dispatch.md:3`
   - The contract's "Your reply" section already says to give `assessment` "even with no findings", that `findings` is `[]` when nothing is found, and to end with the block "with nothing after it".
   - The dispatch line now repeats this in its own words, including "required fields", a term the contract never defines.
   - **Failure scenario:** a later edit to the contract (say, a new required key, or a change to what may follow the block) leaves the dispatch line saying something different. The agent then gets two rules that disagree.
   - The pointer `The package's "Your reply" section defines the output contract` is enough on its own. The sentence after it is a second copy of the same rule.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "fixes the missing/trailing crew-reply symptom by replacing 'follow it' with a narrower mandate, which drops the instruction that makes the persona procedure, tool budget and package check binding"},
 "findings": [
  {"label": "blocking", "title": "Dropping 'follow it' also drops the instruction to obey the rest of the package", "kind": "correctness", "confidence": 4,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 2, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:2", "verified": true,
   "validation": "line 2 now reads 'Read it in full, review its evidence, and answer its questions.'; the old 'follow it' is gone and nothing else in the dispatch tells the agent to obey the persona or contract",
   "excerpt": "Your package is the file {{ package }}. Read it in full, review its evidence, and answer its questions.",
   "comment": "The package holds the persona procedure and attacks, the tool budget, the package check ('stop the review and report package incomplete'), the evidence rules and the mode ('Do not write files'). The old line told the agent to follow all of it; the new line asks only that it 'review its evidence, and answer its questions'. A reviewer reading this literally can run past its 12-call budget, infer missing context from the working tree instead of reporting package incomplete, or skip the persona's attacks, since none of these is evidence or a question. The change fixes the reply-block symptom by removing the general rule that covered every other instruction, and no check would notice the regression.",
   "fix": "Keep 'follow it' and add the output pointer after it.",
   "suggestion": "Your package is the file {{ package }}: read it in full and follow it. Its \"Your reply\" section defines your output; end your reply with its `crew-reply` block and put nothing after the closing fence.",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Answer its questions' points to something most packages don't have", "kind": "correctness", "confidence": 3,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 2, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:2", "verified": true,
   "validation": "a self-review package is made of a persona, a contract, a mode and a diff; it asks the reviewer no questions",
   "excerpt": "review its evidence, and answer its questions.",
   "comment": "An agent dispatched on a diff package tries to 'answer its questions' and finds none. It may treat the persona's rhetorical prompts as the questions and reply in Q&A form instead of with findings, or read the [needs more info] questions as the only thing it is asked to produce.",
   "fix": "Drop 'answer its questions'; 'follow it' covers what the package asks.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The output rules now live in two places", "kind": "documentation", "confidence": 4,
   "file": "src/crew/core/review/prompts/persona-dispatch.md", "line": 3, "evidence": "src/crew/core/review/prompts/persona-dispatch.md:3", "verified": true,
   "validation": "the contract's 'Your reply' section already says to give assessment 'even with no findings', that findings is [] when nothing is found, and to end with the block 'with nothing after it'; line 3 restates this in its own words and uses 'required fields', a term the contract never defines",
   "excerpt": "Include its required fields even when findings are empty, and end with its fenced `crew-reply` JSON block; put nothing after the closing fence.",
   "comment": "When the contract's reply rules change (a new required key, or a change to what may follow the block), this sentence in the dispatch line drifts and the agent gets two rules that disagree. The pointer to the 'Your reply' section is enough on its own; the sentence after it is a second copy of the same rule.",
   "fix": "Keep the pointer to 'Your reply' and remove the restated field rules.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```