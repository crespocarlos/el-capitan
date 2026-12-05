Read beyond the package: none. The working directory holds only `.cursor/agents/references/dispatch.md`, so I could not read the `crew-reviewer` dispatch step, `check-packages`, `persist --strict` or any repository memory or guidance file.

Approach: endorse. Letting the persona read the already-checked `<persona>.in.md` by path is the right fix for the duplicated output, and it keeps the audit pair intact. Embedding only the diff and passing the rest by path would still break the "path is not evidence" rule for personas with no file access. The weak part is the rule that decides when to use path delivery.

Skipped attack groups: none of user flow applies beyond the orchestrator agent, who is the user here. The change is entirely prompt text, so I ran the prompt-text attacks as the main lens.

**[blocking] The orchestrator has no way to check the trigger for path delivery** (dispatch.md:26)
The rule says: "Use it when embedding would push the orchestrator's own output past what the harness accepts." The orchestrator cannot know the harness's output limit, and the text gives no byte or token threshold. It also doesn't say whether the check applies to one package or to the whole fan-out. The 640 KB example is a five-persona total, which is about 128 KB per persona.
- Scenario: an orchestrator preparing five 120 KB packages checks each one, finds no stated limit to compare against, and embeds all of them. The 640 KB of duplicate output the change exists to remove comes back.
- A second orchestrator could read the heading "too large to embed" differently and switch to path delivery for a 10 KB package.
- Either way the behaviour depends on how the model guesses, and no check would notice the difference.

Fix: state a measurable threshold, and say whether it applies per package or to the total across the fan-out. For example: "deliver by path when any package exceeds N KB, or the dispatch batch exceeds M KB."

**[attention] PR mode still says "no file reads", which clashes with "read this file in full"** (dispatch.md:22 against :33)
Path delivery requires the persona to read a file. The unchanged PR-mode paragraph says "A persona must not use the local checkout — no file reads … whatever the harness names those tools." Its qualifier is only "to verify a PR claim." Read literally, a PR-mode persona is told both to read `$REVIEW_ROOT/<persona>.in.md` in full and to make no file reads.
- Scenario: a large PR review is delivered by path. The persona follows the PR-mode ban, so it either refuses the read and answers `package incomplete`, or it reads the package and then decides other local reads are allowed too.

Fix: add an explicit exception to the PR-mode paragraph: "except the package file named by the dispatch prompt."

**[attention] "Must be read in full" ignores how file-reading tools limit size and count calls** (dispatch.md:23)
Path delivery only applies to the largest packages. Those are exactly the files a Read tool cuts off by default, for example at 2,000 lines or a size cap. Each extra chunk also counts against the persona's tool budget, which is 12 calls for this persona.
- Scenario: a 128 KB package is read with the default Read call. The result is truncated, and the persona reviews only the first part while believing it has the whole package. Or it spends several of its 12 calls on chunks and has none left for the reads its procedure requires.

Fix: have the dispatch prompt say that reading the package does not count against the budget, and tell the persona how to read it whole (by offset/limit chunks, or with a large-read flag).

**[needs more info] Condition 1 depends on a gate and a guarantee I could not see** (dispatch.md:18-19)
Condition 1 promises the read is "byte-for-byte the package the protocol checked." That depends on a `check-packages` gate in `crew-reviewer`'s dispatch step that is not in this package. It also depends on nothing rewriting `<persona>.in.md` between the check and the persona's read.
- Stakes: if the gate does not exist, or the orchestrator can rewrite the file after the check, a persona reviews an unchecked package. The audit record then says it was checked.
- What would settle it: the `crew-reviewer` dispatch step and the `check-packages` code.

```crew-reply
{"assessment": {"word": "approve", "clause": "path delivery of the checked in.md file is the right mechanism for the re-emission cost and keeps the audit pair; the size trigger that decides when to use it cannot be evaluated by the orchestrator and needs a measurable threshold"},
 "findings": [
  {"label": "blocking", "title": "Trigger 'past what the harness accepts' is unevaluable: no threshold, per-package vs per-batch unstated", "kind": "documentation", "confidence": 4,
   "file": ".cursor/agents/references/dispatch.md", "line": 26, "evidence": ".cursor/agents/references/dispatch.md:26", "verified": true,
   "validation": "line 26 gives only a harness-relative condition; the only number is a five-persona aggregate (640 KB), nothing per package",
   "excerpt": "Use it when embedding would push the orchestrator's own output past what the harness accepts —\none measured five-persona review was 640 KB, roughly 160k tokens of duplicate output.",
   "comment": "The orchestrator cannot know the harness's output limit, and the rule does not say whether it applies to each package or to the whole fan-out. An orchestrator with five ~120 KB packages finds no limit to compare any one of them against and embeds all five, so the 640 KB of duplicate output the change exists to remove comes back. Another orchestrator could read the heading 'too large to embed' as permission to use path delivery for a 10 KB package. Behaviour depends on how the model guesses, and no check would notice the difference.",
   "fix": "State a measurable trigger, for example 'deliver by path when any package exceeds N KB or the dispatch batch exceeds M KB', and say whether it is per package or across the fan-out.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "PR mode's 'no file reads' rule contradicts the by-path instruction to read the package in full", "kind": "documentation", "confidence": 3,
   "file": ".cursor/agents/references/dispatch.md", "line": 22, "evidence": ".cursor/agents/references/dispatch.md:31-34", "verified": true,
   "validation": "the PR-mode paragraph forbids 'no file reads, repository search, semantic search, or Explorer output, whatever the harness names those tools' and has no exception for the package file",
   "excerpt": "A persona must not use the local\ncheckout — no file reads, repository search, semantic search, or Explorer output, whatever the\nharness names those tools — to verify a PR claim.",
   "comment": "A large PR review delivered by path tells the persona to read $REVIEW_ROOT/<persona>.in.md in full, while PR mode says 'no file reads'. Read literally, the two rules cannot both be followed. The persona either refuses the read and returns 'package incomplete', or reads the package and then treats other local reads as allowed too.",
   "fix": "Add an explicit exception to the PR-mode paragraph: 'except the package file named by the dispatch prompt'.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'Read in full' ignores read-tool size limits and the persona tool budget for exactly the large packages", "kind": "reliability", "confidence": 3,
   "file": ".cursor/agents/references/dispatch.md", "line": 23, "evidence": ".cursor/agents/references/dispatch.md:22-23", "verified": true,
   "validation": "condition 3 requires a full read but says nothing about chunking, truncation, or whether the read counts against the persona's tool-call budget",
   "excerpt": "states that this file is the persona's whole\n   package and must be read in full before judging",
   "comment": "Path delivery only applies to oversized packages, the same files a Read tool cuts off by default (for example at 2,000 lines or a size cap). A 128 KB package read with one default call comes back truncated, and the persona reviews only the first part while believing it has the whole package. Or it spends several of its 12 budgeted calls on chunks and has none left for the reads its procedure requires.",
   "fix": "Have the dispatch prompt say that package reads do not count against the tool budget, and tell the persona how to read the file whole (offset/limit chunks or a large-read flag).",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Byte-for-byte guarantee relies on a check-packages gate and a no-rewrite rule not in the package", "kind": "reliability", "confidence": 2,
   "file": ".cursor/agents/references/dispatch.md", "line": 18, "evidence": ".cursor/agents/references/dispatch.md:18-19", "verified": false,
   "validation": "the crew-reviewer dispatch step and check-packages are not in the working directory, so the gate could not be read",
   "excerpt": "",
   "comment": "Does crew-reviewer's dispatch step run check-packages on the written <persona>.in.md, and is that file never rewritten between the check and the persona's read? If not, a persona reviews an unchecked package while the audit record says it was checked.",
   "fix": "",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```