Read beyond the package: none. The working directory holds only the excerpt of `.agent/tools/review-findings.py`. I couldn't see the orchestrator, the `spec-context` subcommand or any tests.

Approach: redirect — the packaging rules are worth enforcing, but at dispatch time, not by `persist --strict` after every persona has already run.

**Package check:** the diff and the changed file are present. The summary says the orchestrator now embeds `package.diff` and builds a trimmed spec, but neither change is in the diff. I could only review the gate.

**Attack groups skipped:** prompt text (the change has no prompt files). Security has no surface here.

### Findings

**[blocking] `persist --strict` now fails on review directories written before this change, which breaks re-running it.**
- **Where:** `review-findings.py:94`.
- **Why it breaks:** the module docstring promises that `persist` "can be re-run on the same directory after a partial failure and produces the same report".
- **Scenario:** a review directory was written before this change. Its `security.in.md` embeds `diff.patch` with a lockfile marked `generated` in `hunks.json`, or it carries the full spec. Re-running `persist --strict` on it now raises "embeds hunks of generated file …". REVIEW.md is never written.
- **No way to finish:** the inputs are already fixed. The only fix the error offers ("embed package.diff instead of diff.patch") means rebuilding the packages and dispatching every persona again.
- **Second trigger:** the check reads the live `owner / "SPEC.md"`, not the spec as it was at review time. Adding a Tasks line later can turn a directory that used to pass into one that fails.
- **Fix:** only apply the check to packages written under the new rules (for example, a version marker in `hunks.json`), or downgrade it to a warning for existing directories.

**[attention] The gate runs after the cost it exists to prevent has already been paid.**
- **Where:** `package_violations` is documented as checking "Packaging rules a persona package must meet before it is worth dispatching". It is only called from `persist`, which runs after every `<persona>.out.md` exists.
- **Scenario:** the orchestrator embeds `diff.patch` by mistake. All five personas run on the 156 KB package, and only then does `persist --strict` refuse.
- **Cost:** the token savings are already lost, and the finished review is thrown away as well.
- **Fix:** call `package_violations` from the orchestrator right after it writes the `.in.md` files and before dispatch. Keep `persist` from failing on it.

**[attention] No test shows either rule rejecting a package or leaving a clean one alone.**
- **Untested decisions:** both rules depend on heuristics:
  - the `len(copied) >= 2` threshold;
  - `SPEC_LINE_MIN = 40`;
  - fence toggling in `spec_sections`;
  - the ` b/{path}` suffix match.
- **Scenario:** a regression in any of them would pass unnoticed. Examples: a heading inside a fenced block switching `in_builder`, or a package whose summary happens to quote two task lines.
- **Fix:** add fixtures covering four cases:
  - a package that carries Tasks lines;
  - a product-flow package, which is exempt;
  - a generated-file hunk;
  - a clean `package.diff`.

**[needs more info] Does `review-findings.py spec-context` exist?**
- **Where:** line 60 tells the operator to "build its spec with `review-findings.py spec-context`". No such subcommand is in the diff.
- **Stakes:** if it doesn't exist, the error's only remedy sends the operator to a command that fails.
- **What would settle it:** a read of the full CLI parser, which this package doesn't include.

Assessment: the rules are reasonable, but putting them in `persist --strict` makes valid re-runs fail and saves nothing.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the packaging rules are enforced at persist time, after dispatch cost is spent, and they newly break re-running persist --strict on review dirs built under the old packaging"},
 "findings": [
  {"label": "blocking", "title": "persist --strict now rejects pre-existing review directories, breaking the documented re-run", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 94, "evidence": ".agent/tools/review-findings.py:3-5", "verified": true,
   "validation": "Docstring promises persist can be re-run on the same directory after a partial failure and produce the same report; the new strict block raises on packages built with diff.patch or the full spec and reads the live owner/SPEC.md.",
   "excerpt": "`persist` writes REVIEW.md from the inputs already in the review directory (`<persona>.in.md`,\n`<persona>.out.md`, `hunks.json`, the findings), so it can be re-run on the same directory after a\npartial failure and produces the same report.",
   "comment": "A review directory created before this change has persona packages that embed diff.patch (with a generated file in hunks.json) or the full spec. Re-running `persist --strict` on it now raises 'embeds hunks of generated file …' and REVIEW.md is never written. The inputs are already fixed, so the only remedy is rebuilding every package and dispatching all personas again. Because the check reads the current owner/SPEC.md, a spec edited after the review can also turn a directory that used to pass into one that fails.",
   "fix": "Apply the check only to packages written under the new rules (e.g. a version marker in hunks.json), or report it as a warning for existing directories.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Packaging gate runs after dispatch, so it cannot save the cost it targets", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 41, "evidence": ".agent/tools/review-findings.py:41", "verified": true,
   "validation": "Docstring says 'before it is worth dispatching'; the only caller is persist (line 94), which requires every <persona>.out.md to exist first (lines 82-89).",
   "excerpt": "\"\"\"Packaging rules a persona package must meet before it is worth dispatching.\"\"\"",
   "comment": "If the orchestrator embeds diff.patch by mistake, all personas run on the oversized package, and only then does persist --strict refuse. The token cost is already spent and the finished review is thrown away as well.",
   "fix": "Call package_violations from the orchestrator right after writing the .in.md files and before dispatch; do not make persist fail on it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for package_violations or spec_sections", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/review-findings.py", "line": 25, "evidence": ".agent/tools/review-findings.py:25-69", "verified": true,
   "validation": "The diff adds only production code; both rules rest on heuristics (>=2 copied lines, SPEC_LINE_MIN 40, fence toggling, ' b/{path}' suffix match).",
   "excerpt": "",
   "comment": "A regression in fence handling, the copied-line threshold or the generated-path match would pass unnoticed, for example a '## ' heading inside a fence switching in_builder, or a package that quotes two task lines being falsely rejected.",
   "fix": "Add fixtures for four cases: a package that carries Tasks lines, an exempt product-flow package, a generated-file hunk, and a clean package.diff.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Error message points to `review-findings.py spec-context`, which the diff does not add", "kind": "documentation", "confidence": 2,
   "file": ".agent/tools/review-findings.py", "line": 60, "evidence": ".agent/tools/review-findings.py:60", "verified": true,
   "validation": "The only occurrence of spec-context is in this message; the CLI parser is not in the package.",
   "excerpt": "\"build its spec with `review-findings.py spec-context`\")",
   "comment": "Does the spec-context subcommand exist? If it does not, the error's only remedy sends the operator to a command that fails.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```