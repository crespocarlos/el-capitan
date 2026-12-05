Read beyond the package: none (I read `skills/crew-resolve/references/acting-on-threads.md`, which the package names but does not inline, and searched for any verdict parser or enum. There isn't one in the case files.)

Approach: endorse — adding a verdict that points one thread at another is the smallest fix for the double-drafted edit, and the existing verdicts can't do the job. `Already Addressed` only fits after the other edit has landed, and `Reject` would tell the reviewer their concern is wrong. The new verdict has three gaps, though: it never says whether the thread gets resolved, it doesn't say which of the two threads is the duplicate, and it points at row numbers that nothing defines.

Groups skipped: Behaviour and Code (there's no executable code here; this is prompt text only). Design and User flow are covered through the prompt findings below.

**[blocking] Nothing says whether a Duplicate thread is resolved, so the default resolves it even when its original stays open.**
The new Step 5 line, `**Duplicate**: the row number of the thread it repeats (`Duplicate of #N`). No edit.`, never says whether the thread is resolved. The reference doc settles it by default: `An `Ask` or `Decide` thread is never resolved (`resolve: false`)... Every other thread is resolved after its reply posts` (acting-on-threads.md:6-7). Here is how that goes wrong:
- A bot and a person both flag the same null check.
- Row 3, the person's thread, scores below `ACTED_CONFIDENCE` and becomes `Ask`, so it stays open.
- Row 5, the bot's thread, becomes `Duplicate of #3`. That gets `resolve: true`.

The bot's thread now reads "handled" while the concern behind it is still open. That is exactly what the `Ask` rule says resolving must never do: "resolving tells the reviewer 'handled'". The same thing happens when the original is `Decide`, `Defer` or `Reject`, or is an `Apply` whose edit later fails. Fix: a Duplicate should take its original's `resolve` value and be resolved only when the original is. State that once, in acting-on-threads.md's resolution rule, and point to it from Step 5.

**[attention] The definition fits both threads, so a pair can mark each other as duplicates and nobody drafts the edit.**
Line 15-17 says `**Duplicate** means another open thread raises the same concern`. That holds for both threads in the pair. If the agent follows it literally, row 2 becomes `Duplicate of #4` and row 4 becomes `Duplicate of #2`. Neither row has an edit, the plan applies nothing, and both threads get resolved (see the finding above). The change was meant to cut two edits down to one; this cuts them to zero. Fix: name the canonical thread, for example "the earliest row keeps its own verdict; later rows that repeat its concern are Duplicate of it". Also say that a Duplicate can't point at another Duplicate.

**[attention] `#N` points at row numbers the plan never defines, and Step 4 sees only one file at a time.**
Step 6 says each row carries "the thread's ids", but nothing assigns a row number. Step 4 evaluates "all threads for this file". The motivating case is two reviewers raising one concern "on different lines", which is often in different files. When the resolver evaluates `b.ts`, the row for the matching thread in `a.ts` may not have a number yet, or may be numbered in a separate pass. `Duplicate of #N` then points at nothing the reviewer can find, and the agent can't tell whether the original's verdict calls for resolving. Fix: give rows plan-wide numbers in Step 6, or point at the original by its thread id, which the row already carries. Also tell the agent to check other files' threads before it settles on Duplicate.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the verdict is the right mechanism but has no resolution rule, so the default resolves duplicates whose original stays open, and its symmetric definition can drop the edit entirely"},
 "findings": [
  {"label": "blocking", "title": "Duplicate has no resolve rule; default resolves it even when its original stays open", "kind": "correctness", "confidence": 4,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "skills/crew-resolve/references/acting-on-threads.md:6", "verified": true,
   "validation": "acting-on-threads.md exempts only Ask and Decide from resolution: 'Every other thread is resolved after its reply posts'; the diff adds no Duplicate rule there or in Step 5/6",
   "excerpt": "An `Ask` or `Decide` thread is never resolved (`resolve: false`): `Ask` gets its question as the reply,\n`Decide` the decision it needs. Every other thread is resolved after its reply posts, as the plan's `resolve` says.",
   "comment": "A bot and a person flag the same concern. The person's row 3 becomes Ask (below ACTED_CONFIDENCE) and stays open. The bot's row 5 becomes 'Duplicate of #3', and because acting-on-threads.md resolves every verdict except Ask and Decide, row 5 is resolved. The bot's thread now says 'handled' while the concern is still open. The same happens when the original is Decide, Defer or Reject, or is an Apply whose edit fails.",
   "fix": "State in acting-on-threads.md's resolution rule that a Duplicate takes its original's resolve value and is resolved only when the original is; point to that rule from Step 5.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Symmetric Duplicate definition lets two threads mark each other and drop the edit", "kind": "correctness", "confidence": 4,
   "file": "agents/crew-pr-resolver.md", "line": 15, "evidence": "agents/crew-pr-resolver.md:15", "verified": true,
   "validation": "the definition 'another open thread raises the same concern' holds for both threads of a pair, and nothing names which one keeps the edit",
   "excerpt": "**Duplicate**\n     means another open thread raises the same concern: the row points at that thread's row instead of\n     carrying an edit of its own.",
   "comment": "Threads 2 and 4 raise the same concern. Read literally, each one is 'another open thread' that raises it, so row 2 becomes 'Duplicate of #4' and row 4 becomes 'Duplicate of #2'. Neither row has an edit, the plan applies nothing, and both threads are resolved. The change meant to cut two edits to one and cuts them to zero.",
   "fix": "Name the canonical thread (e.g. the earliest row keeps its own verdict; later rows repeating its concern are Duplicate of it), and forbid a Duplicate from pointing at another Duplicate.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'#N' points at row numbers the plan never defines, across a per-file evaluation", "kind": "correctness", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "agents/crew-pr-resolver.md:9", "verified": true,
   "validation": "Step 4 evaluates 'all threads for this file'; Step 6 rows carry 'the thread's ids' but no row number is assigned anywhere",
   "excerpt": "4. **Evaluate all threads for this file** against the current code:",
   "comment": "Two reviewers raise one concern on lines in a.ts and b.ts. While evaluating b.ts, the resolver has no number yet for the a.ts row, or numbers it in a separate per-file pass. 'Duplicate of #N' then points at nothing the reviewer can find, and the agent cannot see the original's verdict to decide resolution.",
   "fix": "Give rows plan-wide numbers in Step 6, or point at the original by the thread id the row already carries, and tell the agent to check other files' threads before settling on Duplicate.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```