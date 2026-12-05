Read beyond the package: skills/crew-resolve/SKILL.md, skills/crew-address-review/SKILL.md (both supplied unchanged), plus one search for the close's semantics. No other source for `crew_review_close` is in the case files.

Approach: redirect — Fixing the loop is right, but the new instruction has the session apply the review's fixes on its own, with no approval. When a held close has open findings, the session should stop and show them to the owner. The owner then approves the fixes through the existing `crew-address-review` gate, or defers.

**Behaviour and user flow.** The user here is the PR owner. They approved one plan in Step 2, and that approval covers only the plan's edits. The findings from the staged-diff review are new. Before this change the session looped on them. After it, the session silently writes code nobody approved, then commits it, pushes it and replies to the threads, all in one close call. The loop is fixed, but now a contract breaks.

**Code and prompt text.** "address its findings" is vague. It names no skill and no verdict step. It also restates the job of `crew-address-review` while dropping that skill's rule: "Never apply any change before the user answers." Nothing checks this change: I found no eval or test that would notice the gate being skipped. Design: no second owner of a value beyond the one already described.

Skipped: injection, secrets, concurrency and cross-OS concerns, since a one-paragraph prompt edit has no surface for them.

**Findings**

1. **[blocking]** `acting-on-threads.md:18-19`: the agent fixes review findings without approval.
   - What the file says: crew-resolve has "one approval gate", and Step 3 runs only after the owner answers "Apply the plan?".
   - Scenario: the owner picks option 1 for a two-thread plan. The edit touches a `full_review` path, so the close is held. The staged review returns, say, three open findings. Following "address its findings before continuing, stage the fixes, and run the close again" literally, the session writes three more edits nobody saw or approved. The close then commits and pushes them, and replies to the threads.
   - `crew-address-review` forbids exactly this: "Never apply any change before the user answers."

2. **[attention]** `acting-on-threads.md:18`: "address its findings" repeats `crew-address-review` without naming it.
   - The reference doesn't say how to address findings, so the agent improvises its own triage: which findings to fix, which to dismiss, and what to do with a `[needs more info]` finding.
   - That is a second, ungated way to do what `crew-address-review` (its "verdict table, then ask which rows to apply") already does.
   - It also conflicts with SKILL.md's "the run's only question". Sending the agent through the address skill would add a second question, and the text never says how to resolve that.

3. **[needs more info]** `acting-on-threads.md:19`: is "it asks for a new review only if the edits still need one" true?
   - This claims something about `crew_review_close`, and I couldn't find its definition in the case files.
   - If the close actually asks for a fresh review after any change to the staged diff, then "run the close again" leads to another review, which leads to more findings to fix. That is the same loop the change exists to stop.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "Breaking the loop by telling the agent to address the findings itself skips crew-resolve's single approval gate; the held close should show the findings and route them to the owner (crew-address-review) or defer."},
 "findings": [
  {"label": "blocking", "title": "Held close now applies review-finding fixes nobody approved", "kind": "correctness", "confidence": 4,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 18, "evidence": "skills/crew-resolve/references/acting-on-threads.md:18", "verified": true,
   "validation": "Line 18-19 read: \"The close refuses while that review has open findings, so address its findings before continuing, stage the fixes, and run the close again\". SKILL.md:8-9 says \"one approval gate\" and Step 3 acts \"Only after the user responds\"; crew-address-review/SKILL.md:10-11 says \"Never apply any change before the user answers.\"",
   "excerpt": "`changes` mode) and finish it. The close refuses while that review has open findings, so address its\nfindings before continuing, stage the fixes, and run the close again; it asks for a new review only if",
   "comment": "The owner approved only the plan's edits. Scenario: the owner picks option 1, the edit touches a full_review path, and the held close's staged review returns three findings. Following this text literally, the session writes three extra edits nobody saw. Then the close commits them, pushes them and replies to the threads in one call. The loop is gone, but the approval contract is broken and unapproved code reaches the PR branch.",
   "fix": "When the held review has open findings, stop and show them. Then ask the owner whether to address them through crew-address-review, which has its own approval step, or to defer. A deferred close posts nothing, and the handoff names the commit as still owed.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "\"address its findings\" repeats crew-address-review without its gate or naming it", "kind": "other", "confidence": 4,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 18, "evidence": "skills/crew-address-review/SKILL.md:10", "verified": true,
   "validation": "crew-address-review defines the triage: \"Present the verdict table, then ask which rows to apply\". The new text names no skill. SKILL.md:13-14 calls the approval prompt \"the run's only question\".",
   "excerpt": "Present the verdict table, then ask which rows to apply: `all`, `none`, or row numbers. Never apply any change\nbefore the user answers.",
   "comment": "Because no skill is named, each run improvises its own triage of the review's findings: which to fix, which to dismiss, and what to do with a [needs more info] finding. That makes a second, ungated way to do crew-address-review's job. Routing through that skill instead would add a second question, which conflicts with SKILL.md's \"the run's only question\", and the text never says how to resolve that.",
   "fix": "Name crew-address-review as the route for held-review findings. Then update SKILL.md's \"only question\" wording so it allows that second, conditional question.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Unverified claim that the re-run close asks for a review only if still needed", "kind": "documentation", "confidence": 2,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 19, "evidence": "skills/crew-resolve/references/acting-on-threads.md:19", "verified": false,
   "validation": "I found no definition of crew_review_close's re-review rule in the case files.",
   "excerpt": "", "comment": "Does crew_review_close re-hold after any change to the staged diff? If so, \"run the close again\" triggers another review, which returns more findings to fix, and the session loops again, which is the very thing this change exists to stop. Please link the close's rule or confirm it.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```