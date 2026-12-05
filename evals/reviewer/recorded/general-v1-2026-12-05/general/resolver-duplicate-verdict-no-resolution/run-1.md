Read beyond the package: grep for verdict names across the working directory (only the two package files match)

**Summary.** Adding a `Duplicate` verdict is the right fix for the edit being drafted twice, but the change leaves out when a duplicate thread gets resolved. It also doesn't say which of two matching threads gets the verdict, or what the reviewer is told.

Approach: endorse — a verdict that points one thread at another's row is the smallest fix for the double-drafted edit; the problems are gaps in its rules, not in the idea.

**[blocking] A Duplicate thread gets resolved even when the thread it points at stays open.** The new text says only "the row points at that thread's row instead of carrying an edit of its own" (crew-pr-resolver.md:15-17) and "`Duplicate of #N`. No edit." (line 27). It never says whether the thread is resolved. So the resolver falls back on the rule in `acting-on-threads.md:6-7`: "An `Ask` or `Decide` thread is never resolved … Every other thread is resolved after its reply posts". Step 6 (line 36) also lists only `Ask` and `Decide` as threads that stay open.
- Scenario: a bot and a person both flag the same decision. Thread A is classed `Decide` (or an `Ask`, from a low-confidence Reject) and stays open. Thread B is `Duplicate of #A` and gets resolved. The second reviewer is told "handled" while nothing was done. That is exactly what line 28 warns against: "resolving tells the reviewer 'handled'".
- Fix: a Duplicate's `resolve` follows its target's. It resolves only when the target row resolves, and stays open while the target is Ask or Decide. Add Duplicate to the open/resolve rules in Step 6 and in `acting-on-threads.md`.

**[attention] Two matching threads can each be marked Duplicate of the other, so neither gets an edit.** The definition is symmetric: "another open thread raises the same concern". Both threads meet it.
- Scenario: rows 3 and 7 raise the same concern. The resolver marks 7 as Duplicate of #3, and in a later pass for another file, 3 as Duplicate of #7. Neither row carries an edit, both get resolved, and the concern is dropped.
- Likewise, row 7 can point at row 3 while row 3 is itself a Duplicate, Reject or Defer.
- Fix: name which thread is the original (for example, the lowest row number among threads that are not Duplicates). Require the target to carry its own verdict, never another Duplicate.

**[attention] Threads are evaluated one file at a time, so duplicates in different files are missed.** Step 4 says "Evaluate all threads for this file", and edits are drafted "for this file together".
- The motivating case is reviewers commenting "on different lines", and those lines can be in different files. A thread in `b.ts` that repeats one in `a.ts` is never in view during its file's pass. It gets its own Apply edit, and the edit is still drafted twice.
- Fix: state that a Duplicate may point at a row from another file's pass, or add a short dedupe pass across files before Step 4.

**[attention] The reply a Duplicate posts is not defined, and `#N` turns into a wrong link on GitHub.** Step 6 says each row carries "the exact comment to post". The only text given for a Duplicate is `Duplicate of #N`, and `N` is a plan row number.
- If that text is posted as the reply, GitHub renders `#N` as a link to issue or PR N, not to the other review thread.
- Fix: the posted reply should link to the target thread's URL and say what that thread's verdict did. Keep `#N` only inside the plan.

**[nit] The `voice` rule in `acting-on-threads.md` doesn't list the new verdict.** `acting-on-threads.md:5` lists "`Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`" (it already left out Adapt and Defer). Cost: a literal reader may think Duplicate replies don't follow `voice`. Replacing the list with "every verdict" ends this drift.

I didn't find an eval or check that would notice the new verdict's behaviour; my search covered only these two files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the Duplicate verdict fixes the double-drafted edit but never says whether the thread resolves, so the default rule resolves a duplicate whose original stays open as Decide or Ask"},
 "findings": [
  {"label": "blocking", "title": "Duplicate's resolution is unstated, so it falls back to auto-resolve even when its target stays open", "kind": "correctness", "confidence": 4,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "skills/crew-resolve/references/acting-on-threads.md:6", "verified": true,
   "validation": "acting-on-threads.md says only Ask/Decide stay open and 'Every other thread is resolved after its reply posts'; the new Duplicate text sets no resolve rule, and Step 6 lists only Ask and Decide as open",
   "excerpt": "An `Ask` or `Decide` thread is never resolved (`resolve: false`) ... Every other thread is resolved after its reply posts, as the plan's `resolve` says.",
   "comment": "Two reviewers raise the same concern; thread A is classed Decide (or Ask) and stays open, while thread B is `Duplicate of #A` and, under the default rule, is resolved. The second reviewer is told 'handled' while the concern is still undecided, which line 28 itself warns against ('resolving tells the reviewer \"handled\"').",
   "fix": "Make a Duplicate's resolve follow its target's: resolve only when the target row resolves, keep it open while the target is Ask or Decide. Add Duplicate to the open/resolve rules in Step 6 and in acting-on-threads.md.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Symmetric definition lets two threads be Duplicate of each other, so the concern gets no edit", "kind": "correctness", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 15, "evidence": "agents/crew-pr-resolver.md:15", "verified": true,
   "validation": "the definition 'another open thread raises the same concern' holds for both threads; nothing names which one is the original or forbids pointing at a Duplicate",
   "excerpt": "**Duplicate**\n     means another open thread raises the same concern: the row points at that thread's row instead of\n     carrying an edit of its own.",
   "comment": "Rows 3 and 7 raise the same concern; row 7 is marked Duplicate of #3 and row 3, in another pass, Duplicate of #7. Neither row carries an edit, both resolve, and the concern is dropped. The same happens when the target is itself a Duplicate, Reject or Defer.",
   "fix": "Name which thread is the original (e.g. the lowest row number that is not a Duplicate) and require the target to carry its own verdict, never another Duplicate.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Per-file evaluation cannot see a duplicate whose original is in another file", "kind": "correctness", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 18, "evidence": "agents/crew-pr-resolver.md:9", "verified": true,
   "validation": "Step 4 runs per file ('Evaluate all threads for this file') and batches edits per file",
   "excerpt": "4. **Evaluate all threads for this file** against the current code:",
   "comment": "The change exists for threads raised 'on different lines'; when those lines are in different files, the second thread is evaluated in a pass that never sees the first. It gets its own Apply edit, and the edit is still drafted twice.",
   "fix": "Allow a Duplicate to point at a row from another file's pass, or add a short dedupe pass across files before Step 4.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The posted reply for a Duplicate is undefined, and '#N' links to the wrong place on GitHub", "kind": "other", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "agents/crew-pr-resolver.md:33", "verified": true,
   "validation": "Step 6 says each row carries the exact comment to post; the only text given for a Duplicate is 'Duplicate of #N', and N is a plan row number",
   "excerpt": "- **Duplicate**: the row number of the thread it repeats (`Duplicate of #N`). No edit.",
   "comment": "If 'Duplicate of #3' is posted as the reply, GitHub renders #3 as a link to issue or PR 3, not to the other review thread. The reviewer cannot find where their concern was handled.",
   "fix": "The posted reply should link to the target thread's URL and say what that thread's verdict did; keep #N only inside the plan.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "The voice rule's verdict list does not include Duplicate", "kind": "documentation", "confidence": 4,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 5, "evidence": "skills/crew-resolve/references/acting-on-threads.md:5", "verified": true,
   "validation": "the list names Apply, Reject, Ask, Decide, Already Addressed only",
   "excerpt": "This applies to `Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`",
   "comment": "A literal reader may take Duplicate replies as exempt from the voice skill. Saying 'every verdict' instead stops the list drifting each time a verdict is added.",
   "fix": "Replace the enumeration with 'every verdict'.",
   "suggestion": "", "hunks": [], "preexisting": true}
 ]}
```