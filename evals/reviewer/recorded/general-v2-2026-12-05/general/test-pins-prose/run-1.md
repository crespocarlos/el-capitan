Read beyond the package: none. The two orchestrator files the test reads (`.cursor/agents/references/dispatch.md` and `.cursor/agents/crew-specwriter.md`) are not in the working directory, and no repository memory or guidance files were present to read (checked with Glob and Grep).

Approach: redirect — this test checks that two exact sentences appear in the files, not that an agent behaves that way; check the behaviour with an eval, or at most match on whitespace-normalised keywords that tie `deliver now` to the resume rule.

**Skipped attack groups:**
- **Prompt text:** the diff changes no prompt files.
- **Security and user-facing output:** the change has neither.
- **User flow:** reduced to the person running pytest.

### Findings

**[attention] The test copies the prose word for word, including a hard line wrap** — `evals/tools/test_lint_rules.py:12`
- The specwriter row expects `"A critic that returns no reply gets one\n   resume, never a second dispatch"`, which includes a newline and three spaces of indentation.
- **Failure scenario:** someone re-wraps `crew-specwriter.md` at a different width, renumbers the list (which changes the indent), or swaps "a second dispatch" for "re-dispatch". CI goes red even though the behaviour is unchanged. Each such edit also means editing this test, so the wording now lives in two places.
- The failure message is only `path`, so it doesn't say whether the sentence or the `deliver now` token is missing.
- **Fix:** collapse whitespace before matching (`" ".join(text.split())`), match on the key phrases ("resumed once", "never … dispatch"), and assert each part separately with its own message.

**[attention] The `deliver now` check searches the whole file, separately from the rule** — `evals/tools/test_lint_rules.py:19`
- The assertion is `` rule in text and "`deliver now: " in text ``. Nothing ties the token to the resume rule.
- **Failure scenario:** the resume paragraph drops the `deliver now` instruction (for example, "resumed once with a reminder"), but `` `deliver now: `` still appears in an unrelated example or in a different rule. The test passes, yet the agent no longer resumes with `deliver now`, which is half of what the change requires.
- **Fix:** look for the token inside the paragraph or list item that holds the rule.

**[attention] crew-reviewer is only covered through dispatch.md, and nothing checks that it still loads that file** — `evals/tools/test_lint_rules.py:11`
- The docstring claims "crew-reviewer (through dispatch.md)", but no test row reads `crew-reviewer.md`.
- **Failure scenario:** crew-reviewer's link to `references/dispatch.md` is removed or renamed. dispatch.md still holds the sentence, so the test passes while crew-reviewer has lost the rule.
- **Fix:** add a row checking that `crew-reviewer.md` references `references/dispatch.md`, or name crew-reviewer in the test id.

**[attention] The same rule has two owners with different wording** — `evals/tools/test_lint_rules.py:12`
- dispatch.md says "A dispatch that ends with no reply is resumed once, never re-dispatched". crew-specwriter.md carries its own copy: "A critic that returns no reply gets one resume, never a second dispatch". The test locks in both copies.
- **Failure scenario:** the policy changes (for example, to two resumes, or a different resume message) and only dispatch.md is updated. crew-specwriter keeps the old behaviour, and the test, which still finds its old sentence, passes.
- **Fix:** have crew-specwriter reference `references/dispatch.md` instead of carrying its own copy, and test that reference.

**[needs more info] Do the target files contain these exact strings?**
- dispatch.md and crew-specwriter.md are not in the package, and the diff leaves them unchanged, so I couldn't confirm the strings, including the specwriter line break and three-space indent.
- **Stakes:** if either string differs by even one whitespace character, this test fails in CI as soon as it lands.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the test matches two exact prose strings (one with a hard wrap) and checks the deliver-now token anywhere in the file, so it fails on rewording and passes when behaviour is broken; it checks the prose, not the behaviour"},
 "findings": [
  {"label": "attention", "title": "Test copies the prose word for word, including a hard line wrap and indent", "kind": "testing", "confidence": 5,
   "file": "evals/tools/test_lint_rules.py", "line": 12, "evidence": "evals/tools/test_lint_rules.py:12", "verified": true,
   "validation": "the specwriter row expects a literal '\\n   ' in the middle of the sentence; the assertion message is only the path",
   "excerpt": "(\".cursor/agents/crew-specwriter.md\", \"A critic that returns no reply gets one\\n   resume, never a second dispatch\"))",
   "comment": "Someone re-wraps crew-specwriter.md at a different width, renumbers the list (changing the indent), or swaps 'a second dispatch' for 're-dispatch'. CI goes red although the behaviour is unchanged, and the failure message (only `path`) does not say whether the sentence or the deliver-now token is missing. Every rewording also means editing this test, so the wording lives in two places.",
   "fix": "Collapse whitespace before matching (\" \".join(text.split())), match on key phrases rather than whole sentences, and assert each part separately with its own message.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "deliver-now check searches the whole file, separately from the resume rule", "kind": "testing", "confidence": 4,
   "file": "evals/tools/test_lint_rules.py", "line": 19, "evidence": "evals/tools/test_lint_rules.py:19", "verified": true,
   "validation": "the two conditions are evaluated independently over the whole text",
   "excerpt": "assert rule in text and \"`deliver now: \" in text, path",
   "comment": "If the resume paragraph drops the deliver-now instruction (for example, 'resumed once with a reminder') while `deliver now: ` still appears in an unrelated example or another rule, the test passes, yet the agent no longer resumes with deliver now, which is half the stated requirement.",
   "fix": "Look for the token inside the paragraph or list item that holds the rule.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "crew-reviewer is only covered through dispatch.md, and nothing checks that it loads that file", "kind": "testing", "confidence": 4,
   "file": "evals/tools/test_lint_rules.py", "line": 11, "evidence": "evals/tools/test_lint_rules.py:11", "verified": true,
   "validation": "RESUME_RULES has no row for crew-reviewer.md; the docstring claims crew-reviewer coverage 'through dispatch.md'",
   "excerpt": "RESUME_RULES = ((\".cursor/agents/references/dispatch.md\", \"A dispatch that ends with no reply is resumed once, never re-dispatched\"),",
   "comment": "If crew-reviewer's link to references/dispatch.md is removed or renamed, dispatch.md still holds the sentence and the test passes, while crew-reviewer no longer carries the rule the change says it must follow.",
   "fix": "Add a row checking that crew-reviewer.md references references/dispatch.md.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The resume rule has two owners with different wording, and the test locks in both", "kind": "other", "confidence": 3,
   "file": "evals/tools/test_lint_rules.py", "line": 12, "evidence": "evals/tools/test_lint_rules.py:11-12", "verified": true,
   "validation": "the test expects a different sentence in each file, so crew-specwriter carries its own copy rather than referencing dispatch.md",
   "excerpt": "\"A dispatch that ends with no reply is resumed once, never re-dispatched\" / \"A critic that returns no reply gets one\\n   resume, never a second dispatch\"",
   "comment": "When the policy changes (for example, two resumes or a different resume message) and only dispatch.md is updated, crew-specwriter keeps the old behaviour, and the test still passes because it finds the old sentence.",
   "fix": "Have crew-specwriter reference references/dispatch.md instead of carrying its own copy, and test that reference.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "The target files are not in the package; cannot confirm the exact strings exist", "kind": "testing", "confidence": 2,
   "file": "evals/tools/test_lint_rules.py", "line": 11, "evidence": "Glob of the working directory returns only evals/tools/test_lint_rules.py", "verified": true,
   "validation": "dispatch.md and crew-specwriter.md are absent from the working directory",
   "excerpt": "", "comment": "Do dispatch.md and crew-specwriter.md already contain these exact strings, including the specwriter line break and three-space indent? If either differs by one whitespace character, the test fails in CI as soon as it lands.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```