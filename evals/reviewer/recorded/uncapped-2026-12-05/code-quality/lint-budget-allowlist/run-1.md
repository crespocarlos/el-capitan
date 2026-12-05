Read beyond the package: none. The working tree holds only `.agent/tools/maintenance/lint_prompts.py`, a partial copy that has no `parse_frontmatter`, `rel` or `Findings` definition and no test directory.

code search unreachable: used text search

**Verdict: request changes.** The rule checks a fixed list of seven agent names. The change says *every* reviewer persona and spec critic must declare a budget, and the contract no longer gives a fallback number. So any lens added after this one is never checked and ends up with no budget at all, which is the exact failure this change is meant to prevent.

**[blocking] The rule only covers a fixed list of names, not every lens** (`lint_prompts.py:10-11`, `:28`)
`BUDGETED_AGENTS` is a hardcoded tuple, and the "missing `tool_budget`" check only fires when `path.stem in BUDGETED_AGENTS`.
- **What goes wrong:** someone adds `.cursor/agents/reviewer-security.md` without a `tool_budget:` line. The rule reaches `if not budget:`, sees the name isn't in the tuple, and moves on.
- **Result:** lint passes, and the new lens runs with no budget, because the contract no longer states a fallback.
- **Why tests wouldn't catch it:** tests built on today's seven files would all pass.
- **Fix:** work out which agents need a budget from something the files already carry, such as the `reviewer-`/`specwriter-` filename prefix or a role field in the frontmatter. Then a new lens is covered automatically. If some prefixed agents really aren't lenses, keep a short list of exemptions; an exemption list fails safe, the current list does not.

**[attention] The new rule has no tests** (`lint_prompts.py:16`)
The diff adds a lint rule with three ways to fail and adds no test. Each of these mistakes would go unnoticed:
- the `+ REPLY_TURNS` comparison is off by one (e.g. `<=`);
- `findings != [str(calls)]` becomes a membership check, so a body that says "stop calling tools at 20" twice, or at two different numbers, passes;
- the gate on listed agents is inverted.

**Fix:** add one parametrised table to the existing lint-prompts test file. Its rows: a listed agent with no budget, `maxTurns` equal to N+1, the budget stated zero times, stated twice, stated at the wrong number, and a clean file.

**[needs more info] Is `lint_turn_budget` actually run?** (`lint_prompts.py:16`)
Nothing in the tree calls it. That doesn't settle it, because the file is labelled "(excerpt)" and the runner that collects rules isn't in the package. If it isn't registered, `persona-turn-budget` never fires and the claimed enforcement doesn't exist. Grepping the full repository for the place where `lint_native_tool_ids` is registered would settle this.

**[nit] The body is split out a second time** (`lint_prompts.py:22-25`)
The code throws away the second value `parse_frontmatter` returns (`_`), then rebuilds the body with `text.split("\n---\n", 1)[1]`. If that discarded value is the body, the code now has two frontmatter parsers that can disagree. For example, a closing `---` at the end of the file with no newline after it would make `[1]` raise `IndexError`. I couldn't confirm what that value is, because `parse_frontmatter` isn't in the tree.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the rule enforces a hardcoded seven-name allowlist, so any lens added later with no tool_budget passes lint and has no budget, which is exactly the gap the change exists to close"},
 "findings": [
  {"label": "blocking", "title": "Required-budget check is a hardcoded allowlist; a new lens without tool_budget passes lint", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 28, "evidence": ".agent/tools/maintenance/lint_prompts.py:10", "verified": true,
   "validation": "BUDGETED_AGENTS is a literal tuple of seven stems; the missing-budget finding fires only when path.stem is in it, otherwise `continue`",
   "excerpt": "BUDGETED_AGENTS = (\"reviewer-adversarial\", \"reviewer-architecture\", \"reviewer-code-quality\", \"reviewer-product-flow\",\n                   \"reviewer-prompt-quality\", \"specwriter-adversarial\", \"specwriter-scope\")",
   "comment": "Adding `.cursor/agents/reviewer-security.md` with no `tool_budget:` line takes the `if not budget:` branch, fails `path.stem in BUDGETED_AGENTS`, and is skipped. Lint passes, and since the shared contract no longer states a fallback, the new lens runs with no budget. The change promises every reviewer persona and spec critic must declare one; tests written against today's seven files would not notice.",
   "fix": "Work out which agents need a budget from something the files already carry (the reviewer-/specwriter- stem prefix or a role field in the frontmatter), with a short exemption list if needed, so a new lens is required by default.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "New persona-turn-budget rule ships without tests", "kind": "testing", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:33", "verified": true,
   "validation": "diff touches only lint_prompts.py; three failure branches added with no test file changed",
   "excerpt": "if not turns or int(turns.group(1)) < calls + REPLY_TURNS:",
   "comment": "An off-by-one in `< calls + REPLY_TURNS` (e.g. `<=`), a relaxed `findings != [str(calls)]` that accepts the budget stated twice or at the wrong number, or an inverted allowlist gate would all go unnoticed, since nothing exercises the rule.",
   "fix": "Add one parametrised table to the existing lint-prompts test file: listed agent with no budget, maxTurns = N+1, budget stated zero times, twice, at the wrong number, and a clean file.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Is lint_turn_budget registered with the lint runner?", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "no caller in the provided tree, but the file is labelled an excerpt and the runner is absent",
   "excerpt": "", "comment": "Nothing in the provided tree calls `lint_turn_budget`. If the runner that collects rules was not updated, `persona-turn-budget` never fires and the claimed enforcement does not exist. Grepping the full repository for where `lint_native_tool_ids` is registered would settle it.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Body re-split by hand instead of using parse_frontmatter's result", "kind": "other", "confidence": 2,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 25, "evidence": ".agent/tools/maintenance/lint_prompts.py:22", "verified": true,
   "validation": "second return of parse_frontmatter is discarded as `_`, then the body is rebuilt with text.split",
   "excerpt": "frontmatter_text, _, error = parse_frontmatter(text)",
   "comment": "If the discarded value is the body, this is a second frontmatter parser that can disagree with the first; a closing `---` at end of file with no trailing newline would make `[1]` raise IndexError. Cost: two parsers to keep in step.",
   "fix": "Use parse_frontmatter's body return instead of re-splitting.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```