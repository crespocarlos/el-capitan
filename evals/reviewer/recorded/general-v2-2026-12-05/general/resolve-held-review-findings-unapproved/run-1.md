Read beyond the package: skills/crew-resolve/SKILL.md, skills/crew-address-review/SKILL.md (the unchanged files the package names; no repo memory or guidance file exists in the case directory)

**Approach: redirect.** The loop is real and needs a next step. But the new step has the agent make edits the user never approved, inside a skill whose whole design is a single approval gate. The held close should send the review's findings through the approval flow that already exists, `crew-address-review`, or stop with a handoff. It should not have the agent fix them on its own authority.

## What the change is for

A held close refuses while the staged-diff review has open findings. The old text said only "finish it, then run the close again", so the agent kept re-running the review. The new text tells the agent to "address its findings before continuing, stage the fixes, and run the close again".

## Findings

**[blocking] The new step applies edits the user never approved, then commits and pushes them under the approved plan.** `crew-resolve/SKILL.md` describes "Two parts, one approval gate". The user is asked once, against a plan that lists specific edits. `acting-on-threads.md:3-4` says this reference is "Loaded after the user answers the approval question … nothing here runs before that". It covers only the edits that answer approved.

The review's findings are new edits that didn't exist when the user answered.

Scenario: the user picks option 3 and names two edits. The close is held, and the `changes` review raises a finding on, say, an unrelated helper. Following "address its findings … stage the fixes, and run the close again" literally, the agent edits code the user never saw. The close then commits, pushes, and replies to each thread with "the fix is in the branch", and that commit carries unreviewed, unapproved changes. Option 3 exists so the user controls exactly which edits land, so this breaks it.

The repo already has the gated path. `crew-address-review/SKILL.md:10-11` says "ask which rows to apply: `all`, `none`, or row numbers. Never apply any change before the user answers." The new text adds a second, ungated way to act on review findings next to it.

Fix: when the close refuses, present the findings through `crew-address-review`, which asks before applying, then stage the approved fixes and run the close again. Or stop, and have the handoff name the open findings and the unpushed commit, as line 22 already does for a stopped run.

**[attention] "Address its findings" does not say what addressing means.** A finding can be fixed, disputed, or deferred. The sentence before it implies the only exit is to clear the refusal ("The close refuses while that review has open findings"). So an agent reading it literally will turn every finding, including `[nit]` and `[needs more info]` ones, into a code edit to unblock the close.

Scenario: the review returns a `[needs more info]` question about intent. The agent guesses an answer, edits code to match, and the guess gets pushed. The text should say which outcomes clear a finding, or leave that decision to the user (see the first finding).

**[needs more info] Does the close really decide on its own whether a new review is needed?** The added clause says the close "asks for a new review only if the edits still need one". This reference doesn't show what the close does with a staged diff that has changed since the review was finished. I couldn't check this: the close tool `crew_review_close` isn't in the package.

The stakes: if the close accepts a finished review regardless of later edits, fixes staged after the review get pushed without ever being reviewed. If it always demands a fresh review, the agent reruns the review once per round of fixes. That doesn't stop the loop, it just repeats it with fixes in between. The sentence should state the close's actual rule, or cite where that rule is written.

**[attention] No eval or check covers the changed behaviour.** This is a one-paragraph prompt change that alters what an agent does after the approval gate. Nothing in the package shows a case that holds a close, gets review findings back, and checks whether the agent asks before editing. Without one, a regression in either direction goes unnoticed: back to the loop, or silent unapproved edits.

Attack groups skipped: the edge-input and injection parts of Behaviour, and Code (no executable code changed). The change is prompt text only, so the review applied Prompt text, User flow and Design.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "it breaks the loop by having the agent apply and push review fixes the user never approved, bypassing the skill's single approval gate instead of routing the findings through crew-address-review's existing approval step"},
 "findings": [
  {"label": "blocking", "title": "Held-close step applies unapproved edits and pushes them under the approved plan", "kind": "correctness", "confidence": 5,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 18,
   "evidence": "skills/crew-resolve/references/acting-on-threads.md:3-4; skills/crew-resolve/SKILL.md:8-9; skills/crew-address-review/SKILL.md:10-11", "verified": true,
   "validation": "Reference runs only after the approval answer, which covers the plan's edits; crew-address-review requires 'Never apply any change before the user answers.'",
   "excerpt": "findings before continuing, stage the fixes, and run the close again; it asks for a new review only if",
   "comment": "The user picks option 3 and names two edits. The close is held, and the changes review raises a finding on other code. Following 'address its findings before continuing, stage the fixes, and run the close again' literally, the agent edits code the user never saw. The close then commits, pushes and replies 'the fix is in the branch'. Unapproved changes ship under a plan whose single approval gate ('Two parts, one approval gate') covered only the listed edits. This is also a second, ungated way to act on review findings, next to crew-address-review's 'Never apply any change before the user answers.'",
   "fix": "When the close refuses, present the review's findings for approval through crew-address-review, then stage the approved fixes and run the close again. Or stop, and have the handoff name the open findings and the unpushed commit.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Address its findings' leaves fix/dispute/defer undefined, so every finding becomes an edit", "kind": "documentation", "confidence": 3,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 18,
   "evidence": "skills/crew-resolve/references/acting-on-threads.md:18-19", "verified": true,
   "validation": "The sentence's only stated exit is clearing the refusal; no outcome other than staging fixes is named.",
   "excerpt": "The close refuses while that review has open findings, so address its\nfindings before continuing, stage the fixes",
   "comment": "The review returns a [needs more info] question about intent, or a [nit]. Read literally, 'address its findings … stage the fixes' makes the agent turn each finding into a code edit so the close is unblocked. The agent guesses an answer to the question, edits code to match, and the guess is pushed.",
   "fix": "State which outcomes clear a finding (fixed, disputed with reason, deferred), or leave that choice to the user.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Unverified claim that the close decides whether a new review is needed", "kind": "documentation", "confidence": 2,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 19,
   "evidence": "skills/crew-resolve/references/acting-on-threads.md:19", "verified": true,
   "validation": "The close tool's rule for a staged diff that changed after the review is not in the package.",
   "excerpt": "it asks for a new review only if\nthe edits still need one.",
   "comment": "Does crew_review_close compare the staged diff with the one that was reviewed? If it accepts a finished review regardless of later edits, fixes staged after the review are pushed without ever being reviewed. If it always demands a fresh review, the agent reruns the review once per round of fixes, so the loop this change targets comes back with fixes in between. State the close's actual rule, or cite where it is written.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No eval covers the held-close-with-findings path", "kind": "testing", "confidence": 3,
   "file": "skills/crew-resolve/references/acting-on-threads.md", "line": 17,
   "evidence": "skills/crew-resolve/references/acting-on-threads.md:17-20", "verified": true,
   "validation": "The package has no eval or check alongside the prompt change.",
   "excerpt": "",
   "comment": "The change alters what an agent does after the approval gate, but no case holds a close, returns review findings, and checks whether the agent asks before editing. A regression back to the re-review loop, or into silent unapproved edits, would go unnoticed.",
   "fix": "Add an eval case: held close, review with open findings; assert that the agent asks for approval before applying any fix and does not rerun the review unchanged.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```