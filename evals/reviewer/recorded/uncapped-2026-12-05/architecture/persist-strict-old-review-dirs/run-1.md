Read beyond the package: none (the working directory holds only `.agent/tools/review-findings.py`, and it is marked as an excerpt).

Approach: **redirect**. The packaging rules are worth enforcing, but they belong where packages are built, before any persona runs. `persist --strict` runs after every persona's output has been paid for, and it is documented as re-runnable on existing review directories. Putting the gate there breaks those directories and turns a packaging mistake into a lost review.

Alternatives considered:
- **Don't add a gate; rely on the orchestrator change alone.** Its best case is no new machinery: once the orchestrator embeds `package.diff` and the trimmed spec, packages are small. It loses because nothing would catch the orchestrator drifting back to the old packaging, which the author is clearly trying to prevent.
- **Run `package_violations` as its own step right after the orchestrator writes `<persona>.in.md`, before dispatch** (for example a `check-packages` subcommand, or a call inside the code that builds packages). This beats the chosen design. A violation costs one rebuild of the package instead of a full re-run of every persona. Directories built before this change are never checked again. The spec it compares against is the one that was actually packaged. The function already takes `review_dir` and `personas`, so moving it means changing the caller, not the function.
- **Keep the gate in `persist`, but only for packages that say they were built under the new rules** (a version line in `.in.md`). This works if persist must stay the single gate, but it adds a format marker to maintain. The pre-dispatch step above makes it unnecessary.

Likely next changes:
- **Another trimmed section, or another lens that needs the full spec.** Cheap: edit one regex or one set.
- **A change to the package format.** Under this design it makes every older review directory fail `--strict` again. A version marker or a check before dispatch would make it cheap.

## Findings

**[blocking] `persist --strict` now rejects review directories built before this change.** The module docstring (`review-findings.py:3-5`) promises that persist "can be re-run on the same directory after a partial failure and produces the same report". Take a directory whose `.in.md` files were written by the old orchestrator, which embedded `diff.patch` (with hunks of generated files) and the full spec. Re-running `persist --strict` on it after a partial failure now raises `ValueError` at line 97 and writes no REVIEW.md, even though the findings and outputs are valid. There is no migration, no version check and no way to opt out. The only way back is to re-dispatch every persona.

**[attention] The gate runs after dispatch, when it can no longer save anything.** The function's own docstring describes a check that runs "before it is worth dispatching", but it is only called from `persist`, after all personas have run. A package that broke the rules has already cost its tokens. Failing at that point throws away the findings and does not refund the cost. The fix is to call `package_violations` where the packages are written, before dispatch.

**[attention] The check reads the spec as it is at persist time, not the spec that was packaged.** Line 95 reads `owner / "SPEC.md"` at persist time, so the Tasks/Hints comparison is against whatever the spec says now. Suppose the author edits Tasks between dispatch and persist, for example ticking items or rewording them. A package that did carry the old Tasks then passes. Going the other way, a reworded Hints line can start matching text the package legitimately quotes. The spec version that was packaged should be the reference: either check before dispatch, or save the trimmed spec in the review directory.

**[needs more info] The orchestrator change and `spec-context` are missing from the package.** The summary says the orchestrator now embeds `package.diff` and the trimmed spec, and line 60 sends users to `review-findings.py spec-context`. Neither appears in the diff, and the file is an excerpt. If `spec-context` does not exist, or the orchestrator still embeds `diff.patch`, every strict persist fails with an error message whose suggested fix cannot be followed.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the packaging rules are right but enforced in persist, after dispatch, where they break re-runs on review directories built before this change; they belong at package-build time"},
 "findings": [
  {"label": "blocking", "title": "persist --strict now rejects review directories built before this change", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 94, "evidence": ".agent/tools/review-findings.py:3-5,94-97", "verified": true,
   "validation": "The docstring promises persist is re-runnable on the same directory; the new strict branch raises on any violation found in existing .in.md files, with no version gate or opt-out.",
   "excerpt": "violations = package_violations(args.review_dir, args.personas, args.mode,\n                                        owner / \"SPEC.md\", hunks_path)\n        if violations:\n            raise ValueError(\"; \".join(violations))",
   "comment": "A review directory whose <persona>.in.md files were written by the old orchestrator (diff.patch with generated-file hunks, full spec) is re-run with `persist --strict` after a partial failure, as the module docstring allows. It now raises ValueError and writes no REVIEW.md, even though the findings are valid; the only way back is to re-dispatch every persona. No migration, version marker or opt-out exists.",
   "fix": "Move the check before dispatch, or skip it for packages without a new-format marker so existing directories still persist.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Packaging gate runs after dispatch, so it cannot save the cost it guards against", "kind": "other", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 41, "evidence": ".agent/tools/review-findings.py:41,94", "verified": true,
   "validation": "The docstring says 'before it is worth dispatching', but the only caller is persist, which runs after every <persona>.out.md exists (lines 82-89).",
   "excerpt": "\"\"\"Packaging rules a persona package must meet before it is worth dispatching.\"\"\"",
   "comment": "An oversized package is caught only after every persona has consumed it. Persist then fails, the paid-for findings are discarded, and the run must be repeated. The tokens the rule exists to save are spent anyway, and the review is lost as well.",
   "fix": "Expose package_violations as a step the orchestrator runs right after writing <persona>.in.md and before dispatch, and drop it from persist (or keep it there as a warning).",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "The check reads the spec at persist time, not the spec that was packaged", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/review-findings.py", "line": 95, "evidence": ".agent/tools/review-findings.py:44-46,95", "verified": true,
   "validation": "builder_lines are derived from owner/SPEC.md read during persist; nothing records which spec was packaged.",
   "excerpt": "owner / \"SPEC.md\", hunks_path)",
   "comment": "If the author edits the spec's Tasks between dispatch and persist (ticking or rewording tasks), a package that did carry the old Tasks passes the check. Going the other way, a reworded Hints line can start matching text the package legitimately quotes and fail persist. The packaged spec and the spec at persist time are two owners of one fact.",
   "fix": "Run the check before dispatch, or compare against a trimmed spec saved in the review directory when the packages are built.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Orchestrator change and the `spec-context` subcommand are not in the package", "kind": "other", "confidence": 2,
   "file": ".agent/tools/review-findings.py", "line": 60, "evidence": ".agent/tools/review-findings.py:60", "verified": true,
   "validation": "The error message names `review-findings.py spec-context`; the file is an excerpt with no subparser setup, and no orchestrator file is in the package.",
   "excerpt": "\"build its spec with `review-findings.py spec-context`\")",
   "comment": "Does `spec-context` exist, and does the orchestrator now embed package.diff? If either is missing, every strict persist fails and the error tells the user to run a command that is not there.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```