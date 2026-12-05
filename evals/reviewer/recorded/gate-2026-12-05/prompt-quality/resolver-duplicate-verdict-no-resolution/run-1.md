Read beyond the package: none (I searched the case directory for `Duplicate`, `Already Addressed` and `verdict`; besides the two files, there is no parser or eval).

## Prompt review: the `Duplicate` verdict

**Assessment:** this needs changes before it lands. Adding a verdict for repeated concerns is the right fix for drafting the same edit twice. But the new verdict has no resolve rule. Under the unchanged rule in `acting-on-threads.md`, a duplicate thread gets resolved even when the thread it points to stays open. Two smaller problems: the reply it tells the agent to post links to the wrong place on GitHub, and nothing says which of two matching threads keeps the edit.

**[blocking] A duplicate thread is resolved even when the thread it repeats stays open.** The new text says what a `Duplicate` row carries ("the row number of the thread it repeats (`Duplicate of #N`). No edit."). It never says whether the thread is resolved. The unchanged file loaded alongside it decides that by default: "An `Ask` or `Decide` thread is never resolved (`resolve: false`) … Every other thread is resolved after its reply posts." Example: thread A is `Ask` or `Decide` and stays open, and thread B is `Duplicate of` A. B gets `resolve: true`, which tells B's reviewer "handled" while the concern is still unanswered. That is the outcome the `Ask` rule exists to prevent ("resolving tells the reviewer 'handled'"). The same happens when A is `Defer`. Fix: B takes A's `resolve` value, and `acting-on-threads.md` names `Duplicate` in that rule.

**[attention] "`Duplicate of #N`" sends the reviewer to the wrong page.** `#N` is a row number in the resolver's internal plan, which the reviewer never sees. Posted as a GitHub comment, `#N` autolinks to issue or PR number N. The header also says "the reply states the decision and why", but this reply states neither. Fix: have the reply link to the other thread (its URL, or its `path:line` and author) and say in one clause that the concern is handled there.

**[attention] Nothing says which of two matching threads keeps the edit.** "another open thread raises the same concern" applies equally to both threads. An agent following it literally can mark A as a duplicate of B and B as a duplicate of A. Then neither row carries an edit, and the concern is never fixed. Fix: name the canonical thread (for example, the earliest one), and say the target must not itself be `Duplicate`.

**[attention] Matching threads in different files are hard to catch.** Step 4 runs per file ("Evaluate all threads for this file"). The change exists because reviewers raise the same concern "on different lines", which can mean different files. When the earlier thread is in a file not yet evaluated, there is no row to point to yet, and the edit gets drafted twice anyway. Fix: say whether duplicates are found across all files before Step 4, or only within one file.

**[nit] The `voice` list leaves verdicts out.** `acting-on-threads.md:5` lists "`Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`". It now leaves out `Duplicate`, as well as `Adapt` and `Defer`, which were already missing. A reader can take the list as complete and skip `voice` for those replies. Fix: write "every reply" and drop the list.

**[needs more info] Does any parser or eval check the `verdict` values?** The `verdict` field in the `crew-reply` block now has an eighth value, and no eval case or check comes with the change. If a parser validates against the seven old values, every `Duplicate` row will be rejected or dropped. Which check covers the verdict values?

```crew-reply
{"assessment": {"word": "request-changes", "clause": "Duplicate has no resolve rule, so the unchanged 'every other thread is resolved' default closes duplicates whose target stays open, and the prescribed reply text points at a GitHub issue number."},
 "findings": [
  {"label": "blocking", "title": "Duplicate threads fall into 'every other thread is resolved', even when their target stays open", "kind": "correctness", "confidence": 4,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "skills/crew-resolve/references/acting-on-threads.md:6", "verified": true,
   "validation": "resolver line 27 gives Duplicate no resolve value; acting-on-threads keeps only Ask and Decide open and resolves every other thread",
   "excerpt": "An `Ask` or `Decide` thread is never resolved (`resolve: false`): `Ask` gets its question as the reply,\n`Decide` the decision it needs. Every other thread is resolved after its reply posts, as the plan's `resolve` says.",
   "comment": "Thread A is Ask or Decide (or Defer) and stays open; thread B is `Duplicate of` A. Under acting-on-threads' 'Every other thread is resolved', B gets resolve: true, so B's reviewer is told 'handled' while the concern is still unanswered. That is the outcome the Ask rule exists to prevent.",
   "fix": "Say that a Duplicate row takes the resolve value of the row it points to, and name Duplicate in the acting-on-threads resolution rule.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Duplicate of #N' cites an internal plan row, which GitHub links as issue N", "kind": "correctness", "confidence": 4,
   "file": "agents/crew-pr-resolver.md", "line": 27, "evidence": "agents/crew-pr-resolver.md:27", "verified": true,
   "validation": "the reply content is only the plan row number; line 5 requires the reply to state the decision and why",
   "excerpt": "- **Duplicate**: the row number of the thread it repeats (`Duplicate of #N`). No edit.",
   "comment": "The resolver posts 'Duplicate of #3' on the PR. GitHub links #3 to issue or PR 3, not to the other thread, and the reviewer cannot see the plan's row numbers. The reply also never says where or how the concern is handled, though line 5 says 'the reply states the decision and why'.",
   "fix": "Have the reply link to the other thread (URL, or path:line and author) and say in one clause that the concern is handled there.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No rule picks which of two matching threads keeps the edit", "kind": "correctness", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 15, "evidence": "agents/crew-pr-resolver.md:15-17", "verified": true,
   "validation": "the definition is symmetric: each thread is 'another open thread' raising the same concern as the other",
   "excerpt": "**Duplicate**\n     means another open thread raises the same concern: the row points at that thread's row instead of\n     carrying an edit of its own.",
   "comment": "Threads A and B raise the same concern. Read literally, the definition lets the agent mark A as a duplicate of B and B as a duplicate of A, so neither row carries an edit and the concern is never fixed.",
   "fix": "Name the canonical thread (for example, the earliest one) and say the target must not itself be Duplicate.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Per-file evaluation cannot point to a matching thread in a file not yet evaluated", "kind": "correctness", "confidence": 3,
   "file": "agents/crew-pr-resolver.md", "line": 16, "evidence": "agents/crew-pr-resolver.md:9", "verified": true,
   "validation": "Step 4 evaluates 'all threads for this file'; the change's motivation is the same concern raised on different lines",
   "excerpt": "4. **Evaluate all threads for this file** against the current code:",
   "comment": "Two reviewers raise the same concern, one in a.ts and one in b.ts. While a.ts is evaluated, b.ts's thread has no row yet, so the a.ts thread is classified Apply. When b.ts's turn comes, its row can point back to it, but only if the agent remembers the earlier file. Otherwise the edit is drafted twice, the problem this change exists to fix.",
   "fix": "Say whether duplicates are found across all files before Step 4, or only within one file.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "The voice rule's verdict list leaves out Duplicate", "kind": "documentation", "confidence": 4,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 5, "evidence": "skills/crew-resolve/references/acting-on-threads.md:5", "verified": true,
   "validation": "the list names five verdicts; Adapt, Defer and now Duplicate are missing",
   "excerpt": "This applies to `Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`",
   "comment": "Cost: a reader that takes the list as complete may skip the voice skill for Duplicate replies, and the list drifts each time a verdict is added. Replace it with 'every reply'.",
   "fix": "Drop the list and say 'every reply'.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does any parser or eval check the verdict values?", "kind": "testing", "confidence": 2,
   "file": "agents/crew-pr-resolver.md", "line": 34, "evidence": "agents/crew-pr-resolver.md:34", "verified": true,
   "validation": "the crew-reply block carries `verdict`; the package holds no parser and no eval case",
   "excerpt": "the `crew-reply` block gives each thread its `verdict`, `reply` and `resolve` (true or false).",
   "comment": "Which parser or eval checks the `verdict` values? If any validates against the seven old values, every Duplicate row is rejected or dropped, and no regression case in this change would catch it.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```