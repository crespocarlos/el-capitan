Read beyond the package: none. The working directory holds only `.agent/tools/maintenance/lint_prompts.py`, and it is an excerpt, so I could not see the rule registry, `parse_frontmatter`, `rel`, the agent files or any tests.

Approach: redirect — the rule is right, but it should pick the agents it checks by a naming pattern (`reviewer-*`, `specwriter-*`) or from the existing roster, not from a hand-kept list.

**Summary:** the checks are sound, but the hand-kept list leaves the stated rule unenforced for any new persona. Requesting changes for that; the other findings are smaller.

**[blocking] The list of checked agents doesn't cover every reviewer persona and spec critic** (`lint_prompts.py:10`)

The change says *"Every reviewer persona and spec critic must declare its tool-call budget as `tool_budget:`"*. It also removes the fallback number from the shared contract, so *"a persona without the key has no budget"*. But the "a key is missing" finding only fires for the seven names in `BUDGETED_AGENTS`:

```python
if not budget:
    if path.stem in BUDGETED_AGENTS:
```

**Scenario:** someone adds `.cursor/agents/reviewer-general.md` (a single-reviewer persona that, like this one, says "Stop calling tools at 12") or `specwriter-feasibility.md` and leaves out `tool_budget:`.
- The lint passes.
- The agent then runs with no budget, because the contract no longer supplies one.

That is the exact failure this rule exists to stop. It escapes because the author also has to remember to edit this list. The list is also a second copy of the lens roster that will drift from the real one.

**Fix:** select agents with `path.stem.startswith(("reviewer-", "specwriter-"))`, or derive the set from wherever the review dispatcher lists its lenses. Keep an explicit exclusion list only if some agent with that prefix really is exempt.

**[attention] The body is split out by hand instead of using the body `parse_frontmatter` already returns** (`lint_prompts.py:25`)

`parse_frontmatter(text)` returns three values. The code drops the middle one (`_`) and then pulls out the body again with `text.split("\n---\n", 1)[1]`.

- If the parser accepts any file the split can't handle, `[1]` raises `IndexError` and the whole lint run crashes instead of reporting a finding. Examples: CRLF line endings (`\r\n---\r\n`), or a closing `---` at end of file with no newline after it.
- If the middle value is the body, the code repeats parsing logic the parser already owns.

**Fix:** use the parser's body, e.g. `frontmatter_text, body, error = parse_frontmatter(text)`. I couldn't read `parse_frontmatter`, so confidence is 3.

**[attention] No test shows the new rule rejecting anything** (`lint_prompts.py:16`)

The package contains no test for `lint_turn_budget`. At least these four cases need a test:
- a listed agent without `tool_budget:`
- `maxTurns` set to N+1
- the budget stated twice
- a body that says "stop calling tools at 10" while `tool_budget: 12`

Without them, a plausible broken version would still pass the suite. For example, a version that compares `>` instead of `<`, or checks `STATED_BUDGET.search` (one match) instead of exactly one, would let the drift this rule targets through unnoticed.

**[needs more info] Is `lint_turn_budget` actually called?**

Nothing in the excerpt calls it; `lint_native_tool_ids` isn't called here either, so the registry is presumably outside the excerpt. If the rule isn't added to the lint driver, it never runs: the contract loses its fallback with nothing enforcing the replacement, and the summary's claim that "A new `persona-turn-budget` lint rule enforces this" is false.

Attack groups skipped: "Prompt text" (no prompt file changed) and "User flow" beyond the lint messages. The messages say what to do next (e.g. "set maxTurns to at least 14"), which is fine.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the rule meant to enforce budgets for every reviewer persona and spec critic only checks the seven names in a hand-kept list, so a new persona without a budget passes the lint and then runs with no budget"},
 "findings": [
  {"label": "blocking", "title": "Hard-coded BUDGETED_AGENTS list misses any new reviewer persona or spec critic", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 10, "evidence": ".agent/tools/maintenance/lint_prompts.py:27", "verified": true,
   "validation": "The missing-key finding only fires when path.stem is in the seven-name tuple; any other agent with no tool_budget hits `continue` with no finding.",
   "excerpt": "if not budget:\n    if path.stem in BUDGETED_AGENTS:",
   "comment": "The change requires every reviewer persona and spec critic to declare tool_budget, and the contract no longer gives a fallback number. Adding .cursor/agents/reviewer-general.md or specwriter-feasibility.md without tool_budget passes this lint, because the name is not in BUDGETED_AGENTS, and the agent then runs with no budget at all. The list is also a second copy of the lens roster that will drift from the real one.",
   "fix": "Select agents with path.stem.startswith((\"reviewer-\", \"specwriter-\")) or derive the set from the dispatcher's lens roster; keep an explicit exemption list only if some agent with that prefix is really exempt.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Body re-split by hand instead of using the body parse_frontmatter returns", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 25, "evidence": ".agent/tools/maintenance/lint_prompts.py:22", "verified": true,
   "validation": "parse_frontmatter returns three values; the middle one is dropped and the body is taken again with text.split(\"\\n---\\n\", 1)[1].",
   "excerpt": "frontmatter_text, _, error = parse_frontmatter(text)\n...\nname, body = rel(root, path), text.split(\"\\n---\\n\", 1)[1]",
   "comment": "An agent file the parser accepts but the split cannot handle crashes the whole lint run with IndexError instead of producing a finding. Examples: CRLF line endings, or a closing --- at end of file with no newline after it. It also repeats parsing logic the parser already owns.",
   "fix": "Use the parser's returned body: frontmatter_text, body, error = parse_frontmatter(text).",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test shows persona-turn-budget rejecting the cases it exists to stop", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "The package and working directory contain only lint_prompts.py; there is no test file for lint_turn_budget.",
   "excerpt": "def lint_turn_budget(root: Path) -> Findings:",
   "comment": "A broken implementation, such as one comparing maxTurns with > instead of <, or accepting the budget stated twice or with a different number, would pass the suite. The drift this rule targets (tool_budget: 12 while the body says 'stop calling tools at 10') would then go unnoticed.",
   "fix": "Add fixture tests for four cases: a listed agent with no tool_budget, maxTurns = N+1, the budget stated twice, and a stated number that differs from tool_budget.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Is lint_turn_budget registered with the lint driver?", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": false,
   "validation": "The file is an excerpt with no caller or registry visible; I could not read the driver.",
   "excerpt": "",
   "comment": "Where is lint_turn_budget called? If it is not added to the lint driver, the rule never runs: the contract loses its fallback budget with nothing enforcing the replacement, and the change's claim that 'a new persona-turn-budget lint rule enforces this' is false.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```