Read beyond the package: none. The working directory holds only `.agent/tools/maintenance/lint_prompts.py`, and it is an excerpt. Calls used: 3 of 12.

**Approach: redirect.** The lint check itself is right. But the list of agents it checks is a hand-written tuple, so the rule covers only today's seven agents. A new persona gets no check, which is the exact failure the change exists to prevent. The rule should pick agents by their file-name prefix (`reviewer-*`, `specwriter-*`), not from a fixed list.

## Findings

**[blocking] A hard-coded list means a persona outside it, or added later, passes without a budget** (`lint_prompts.py:10`)
- **The claim:** the change says "Every reviewer persona and spec critic must declare its tool-call budget". The shared contract no longer gives a fallback number, so a persona without `tool_budget:` has no budget at all.
- **What the code does:** the only check for a missing key is `if path.stem in BUDGETED_AGENTS`, a fixed tuple of seven names.
- **Failure scenario:** someone adds `reviewer-security.md` without `tool_budget:`. Or an existing persona is left out: this general reviewer is itself "one reviewer that catches what the five lens reviewers catch", and `reviewer-general` is not in the tuple. Either way the rule skips the file (`continue`) and reports nothing. That persona then runs with no budget, and nothing flags it.
- **Second owner:** the tuple also lists the roster a second time, and it will drift from the real set of agent files.
- **Fix:** select agents with `path.stem.startswith(("reviewer-", "specwriter-"))`, or with a frontmatter role, and delete the tuple.

**[attention] No test shows the new rule rejecting anything** (`lint_prompts.py:16`)
The diff touches only this file, and no test is added. A broken version would pass unnoticed. For example, `int(turns.group(1)) < calls` (dropping `REPLY_TURNS`) would still pass every compliant persona. So would a `findings` that is never added to.

**Fix:** add fixtures covering each failure case:
- a listed agent with no key
- `maxTurns` equal to N+1
- the budget sentence stated twice
- the sentence stating a different number from the frontmatter

**[needs more info] Is `lint_turn_budget` actually called?** (`lint_prompts.py:16`)
The diff adds the function and shows no change to any runner that calls it. A search for `lint_turn_budget` finds only its definition. If the runner calls rules by explicit name (the excerpt doesn't show it), the `persona-turn-budget` rule never runs, and the guarantee in the summary isn't enforced. If the runner finds `lint_*` functions automatically, this is fine.

**[nit] CRLF files crash the rule or get a wrong report** (`lint_prompts.py:25`)
- **Scenario:** a persona saved with Windows line endings (CRLF).
- **The crash:** `text.split("\n---\n", 1)[1]` raises `IndexError` and stops the whole lint run.
- **The wrong report:** if a file instead had CRLF only in its frontmatter, the `$` anchors in the `tool_budget:` and `maxTurns:` patterns would fail at the trailing `\r`. The rule would then report a missing key that is actually present.
- **Cost:** low, since the repository is probably all LF line endings. The fix is to take the body from `parse_frontmatter`'s second return value instead of splitting again.

**Groups skipped:**
- User flow: the only output is lint messages, and they say what to do next ("set maxTurns to at least N").
- Prompt text: the diff changes no prompt files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the rule enforces budgets only for a fixed seven-name tuple, so any persona outside it (including reviewer-general or a future lens) can omit tool_budget and pass, the exact gap the change claims to close"},
 "findings": [
  {"label": "blocking", "title": "Hard-coded BUDGETED_AGENTS lets unlisted or new personas omit tool_budget silently", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 10, "evidence": ".agent/tools/maintenance/lint_prompts.py:27-30", "verified": true,
   "validation": "the missing-key finding is emitted only when path.stem is in the seven-name tuple; every other file takes `continue`",
   "excerpt": "        if not budget:\n            if path.stem in BUDGETED_AGENTS:\n                findings.append((name, 1, \"persona-turn-budget\", \"declare tool_budget: N in the frontmatter\"))",
   "comment": "The change says every reviewer persona and spec critic must declare tool_budget, and the contract no longer gives a fallback. But a new `reviewer-security.md`, or the existing general reviewer (`reviewer-general` is not in the tuple), without `tool_budget:` hits `continue` and produces no finding. That persona then runs with no budget and the lint passes. The tuple also lists the roster a second time, and it will drift from the real set of agent files.",
   "fix": "Select agents by stem prefix (reviewer-, specwriter-) or a frontmatter role instead of a fixed tuple.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test exercises the new persona-turn-budget rule", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16-37", "verified": true,
   "validation": "the diff touches only lint_prompts.py; no test file is added or changed",
   "excerpt": "", "comment": "A broken version, such as one comparing maxTurns against `calls` without REPLY_TURNS, or one that never adds to findings, would pass on today's compliant personas, and nothing would catch it.",
   "fix": "Add fixtures for: a listed agent with no key, maxTurns equal to N+1, the budget sentence stated twice, and the sentence stating a different number.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "lint_turn_budget may never be called by the lint runner", "kind": "correctness", "confidence": 2,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 16, "evidence": ".agent/tools/maintenance/lint_prompts.py:16", "verified": true,
   "validation": "a search for lint_turn_budget finds only its definition; the excerpt does not show the runner",
   "excerpt": "", "comment": "Does the runner call rules by explicit name or find lint_* functions automatically? If by name, the diff never registers this rule, persona-turn-budget never runs, and the budget guarantee in the summary isn't enforced.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "CRLF agent files crash the rule or get a wrong missing-key report", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_prompts.py", "line": 25, "evidence": ".agent/tools/maintenance/lint_prompts.py:25-26", "verified": true,
   "validation": "the body comes from text.split(\"\\n---\\n\", 1)[1]; the frontmatter patterns end in `[ \\t]*$`, which fails at a trailing \\r",
   "excerpt": "", "comment": "A persona saved with CRLF line endings makes the split raise IndexError and stops the whole lint run. If CRLF appeared only in the frontmatter, the rule would instead report a missing tool_budget that is present. Cost is low if the repository is all LF.",
   "fix": "Use the body returned by parse_frontmatter rather than splitting again.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```