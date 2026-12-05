Read beyond the package: none. Only `evals/tools/test_lint_rules.py` is in the working directory, and `.cursor/agents/*` is not.

**Review: `test_a_silent_dispatch_is_resumed_once`**

The new test checks that two prompt files contain particular sentences. The project's testing policy rules that out. The test also fails to catch the regressions it is named for.

1. **[blocking] It tests prompt wording, which the testing policy forbids.**
   - `crew-testing` says: "Never pin prose (wording of prompts, docs or messages beyond the contract)". It also says prompt changes are "verified with `crew-lint` plus the prompt-quality lens of a review instead."
   - `RESUME_RULES` hard-codes whole sentences, including a line break and three spaces of indentation: `"A critic that returns no reply gets one\n   resume, never a second dispatch"`.
   - Failure scenario: someone rewraps `crew-specwriter.md`, or rewords the rule to "A critic with no reply is resumed once, never dispatched again". The behaviour is the same, but the test goes red. Its only effect is to tax editing these prompts.
   - Fix: delete the test. If the rule needs protecting, either rely on the prompt-quality review, or add a `crew-lint` rule that checks structure rather than wording.

2. **[attention] It passes when the procedure actually re-dispatches.**
   - `assert rule in text and "`deliver now: " in text` checks two substrings anywhere in the file, separately.
   - Plausible broken version: the sentence stays, `deliver now:` stays in some unrelated example, and the dispatch steps say "dispatch the persona again on an empty reply". The test passes, but the orchestrator re-dispatches, which is the exact behaviour the change forbids.
   - The test proves the sentence is present. It does not prove the rule holds.

3. **[attention] The docstring says crew-reviewer is covered, but crew-reviewer is never read.**
   - The docstring says "crew-reviewer (through dispatch.md)", and the change says "each orchestrator file carries the rule". Yet the rows only read `references/dispatch.md` and `crew-specwriter.md`.
   - Failure scenario: `crew-reviewer.md` stops pointing to `dispatch.md`, or gets its own dispatch section without the rule. The test still passes, and its name and docstring say the reviewer is protected.
   - I could not confirm whether `crew-reviewer.md` currently references `dispatch.md`, because the file is not in the package.

**Also:** the test sits in `test_lint_rules.py`, which holds lint-rule rows. This test checks no lint rule, so the file placement misleads too. That goes away if finding 1 is fixed by deleting the test.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the change protects a prompt rule by pinning its sentences in a pytest, which the testing policy forbids for prompts and which still passes when the orchestrator re-dispatches; protection belongs to crew-lint or the prompt-quality review"},
 "findings": [
  {"label": "blocking", "title": "Test pins prompt prose, breaking the crew-testing rule", "kind": "testing", "confidence": 4,
   "file": "evals/tools/test_lint_rules.py", "line": 11, "evidence": "evals/tools/test_lint_rules.py:11-19", "verified": true,
   "validation": "RESUME_RULES holds full prompt sentences, one with an embedded newline and three-space indent; the test asserts substring membership",
   "excerpt": "RESUME_RULES = ((\".cursor/agents/references/dispatch.md\", \"A dispatch that ends with no reply is resumed once, never re-dispatched\"),\n                (\".cursor/agents/crew-specwriter.md\", \"A critic that returns no reply gets one\\n   resume, never a second dispatch\"))",
   "comment": "The testing policy says never pin prose (wording of prompts beyond the contract), and says prompt changes are verified with crew-lint plus the prompt-quality review. This test pins exact prompt sentences, down to a line break and indentation. Rewrapping crew-specwriter.md or rephrasing the rule with the same meaning (\"a critic with no reply is resumed once, never dispatched again\") turns the test red even though behaviour has not changed.",
   "fix": "Delete the test. If the rule needs mechanical protection, add a structural crew-lint check instead of a wording check.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Substring checks pass while the procedure re-dispatches", "kind": "testing", "confidence": 4,
   "file": "evals/tools/test_lint_rules.py", "line": 19, "evidence": "evals/tools/test_lint_rules.py:19", "verified": true,
   "validation": "the two substrings are checked independently, anywhere in the file",
   "excerpt": "    assert rule in text and \"`deliver now: \" in text, path",
   "comment": "Suppose the orchestrator keeps the rule sentence, has `deliver now:` in an unrelated example, and its dispatch steps say to dispatch the persona again on an empty reply. The test passes, but the orchestrator re-dispatches, which is the exact regression the test is named for. The test proves the sentence exists, not that the rule holds.",
   "fix": "Drop it along with the prose pin, or replace it with a lint check of the dispatch procedure's structure.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Docstring claims crew-reviewer coverage the test never reads", "kind": "testing", "confidence": 3,
   "file": "evals/tools/test_lint_rules.py", "line": 17, "evidence": "evals/tools/test_lint_rules.py:11-17", "verified": true,
   "validation": "the rows name only references/dispatch.md and crew-specwriter.md; crew-reviewer.md is never opened",
   "excerpt": "    \"\"\"crew-reviewer (through dispatch.md) and crew-specwriter resume a reply-less persona with `deliver now`.\"\"\"",
   "comment": "If crew-reviewer.md stops pointing to dispatch.md, or gains its own dispatch section without the rule, the test still passes. Its docstring and the change description (\"each orchestrator file carries the rule\") say crew-reviewer is protected, but nothing checks that link.",
   "fix": "If any check survives, read crew-reviewer.md and assert that it delegates to dispatch.md, or reword the docstring to name only the files the test actually reads.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```