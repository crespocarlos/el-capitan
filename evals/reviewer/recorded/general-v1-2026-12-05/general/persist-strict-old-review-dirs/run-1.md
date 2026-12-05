Read beyond the package: none. The working tree holds only `.agent/tools/review-findings.py`, which is marked as an excerpt, and no repository memory or guidance files were present to read.

Approach: redirect — the packaging rules are right, but they should be checked where packages are written, before the personas run. In `persist --strict` the check fires only after every persona has already been paid for, and it fails every review directory written before this change.

**[blocking] `persist --strict` can no longer finish review directories written before this change** (`.agent/tools/review-findings.py:94`)
The module docstring promises `persist` "can be re-run on the same directory after a partial failure and produces the same report". Before this change, the orchestrator embedded `diff.patch` and the full spec in every `<persona>.in.md`. Take a review directory from that time whose `hunks.json` marks a lockfile `generated`, or whose spec has a `## Tasks` section. Re-running `persist --strict` on it now raises `ValueError: adversarial.in.md embeds hunks of generated file …`, and REVIEW.md is never written. The fix the message offers ("build its spec with `review-findings.py spec-context`") means rebuilding the packages and dispatching every persona again. So a finished, paid-for review is stranded, with nothing to say that it was valid under the rules in force when it ran. There is no version marker, no grandfathering, and no override flag.
Fix: run `package_violations` in the orchestrator step that writes the `.in.md` files, before dispatch, which is what its docstring says ("before it is worth dispatching"). If persist must keep it, make it a warning or gate it on a package-format marker.

**[attention] The check runs after the cost it exists to prevent** (`.agent/tools/review-findings.py:41`)
The stated aim is smaller packages: "18 KB of a measured 156 KB package, sent to every persona". At persist time those tokens are already spent. A bad package costs the full review and then also blocks the report. Moving the call to before dispatch fixes both this and the finding above.

**[attention] Builder lines repeated in kept sections are counted as leaks** (`.agent/tools/review-findings.py:45`)
`builder_lines` holds every line of at least 40 characters from Tasks/Hints. It never removes lines that also appear in the kept sections. Specs often repeat an acceptance criterion word for word as a task, such as `- [ ] persist --strict rejects a package that embeds generated hunks`. If two such lines repeat, a correctly built package that carries only Summary and Acceptance Criteria still contains them, and the check reports "carries the spec's Tasks/Hints (2 lines)" for every persona except product-flow. That blocks persist on a clean package.
Fix: `builder_lines -= {l.strip() for l in kept}`.

**[attention] The check compares against today's SPEC.md, not the spec the packages were built from** (`.agent/tools/review-findings.py:95`)
`owner / "SPEC.md"` is read when persist runs. Suppose the spec is edited after dispatch, for example to add a Tasks entry that quotes Summary text. The result of the check then depends on when persist runs, not on what was sent. That breaks the "produces the same report" promise in the docstring.

**[attention] No test shows either guard rejecting or passing a package**
The diff adds two rejection rules and a strict-mode gate with no tests. Three plausible bugs would ship unnoticed: `spec_sections` putting the `## Tasks` heading in the wrong list, the endswith match missing a renamed generated file, or the false positive above. Add fixtures: a package with Tasks lines (rejected), a package with only AC/Summary lines that a task repeats (accepted), and a package with a generated-file hunk (rejected).

**[needs more info] Does `review-findings.py spec-context` exist, and did the orchestrator change land?**
The summary says the orchestrator "now embeds `package.diff`", but the diff only adds the check. The `spec-context` subcommand named in the error message appears nowhere in the file I could read, and the file is an excerpt. If either one is missing, every strict persist fails with remediation advice the operator cannot follow.

**[nit] Generated-file matching depends on git's path format** (`.agent/tools/review-findings.py:64`)
`line.endswith(f" b/{path}")` misses paths that git quotes, such as ones with spaces or non-ASCII characters (`"b/dir/a b.lock"`). Generated hunks in those files go unflagged. That only causes under-reporting, so the cost is low.

Skipped attack groups: Prompt text, because the diff changes no prompt files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the packaging rules are sound but are enforced at persist time, after the persona cost is spent, and they strand every review directory written under the old package format"},
 "findings": [
  {"label": "blocking", "title": "persist --strict now fails on review dirs written before this change, so their REVIEW.md can never be produced", "kind": "reliability", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 94, "evidence": ".agent/tools/review-findings.py:94", "verified": true,
   "validation": "persist calls package_violations under args.strict and raises on any violation before write_review; docstring promises persist can be re-run on the same directory", "excerpt": "violations = package_violations(args.review_dir, args.personas, args.mode,\n                                        owner / \"SPEC.md\", hunks_path)\n        if violations:\n            raise ValueError(\"; \".join(violations))",
   "comment": "A review directory built before this change has persona packages that embed diff.patch (with generated-file hunks) and the full spec. Re-running `persist --strict` on it, as the module docstring says is supported after a partial failure, now raises 'embeds hunks of generated file …' and never writes REVIEW.md. The only remedy offered means rebuilding packages and re-dispatching every persona, which strands a finished review.",
   "fix": "Run package_violations where the orchestrator writes <persona>.in.md, before dispatch; at persist, downgrade to a warning or gate on a package-format marker so older directories still persist.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Package rules are enforced after the persona tokens they aim to save are spent", "kind": "other", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 41, "evidence": ".agent/tools/review-findings.py:41", "verified": true,
   "validation": "docstring says 'before it is worth dispatching' but the only caller is persist, which runs after .out.md files exist (checked at line 82-89)", "excerpt": "",
   "comment": "An oversized package (full spec, generated hunks) is dispatched to every persona and its cost is paid. Only at persist does the check fire, and then it also blocks the report. The guard neither saves the cost nor lets the paid-for review through.",
   "fix": "Call package_violations in the dispatch step, right after the .in.md files are written.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Tasks/Hints lines repeated verbatim in kept sections count as leaks", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/review-findings.py", "line": 45, "evidence": ".agent/tools/review-findings.py:45", "verified": true,
   "validation": "builder_lines is built from spec_sections(...)[1] only; kept lines are never subtracted", "excerpt": "builder_lines = {line.strip() for line in spec_sections(spec_path.read_text(encoding=\"utf-8\"))[1]\n                         if len(line.strip()) >= SPEC_LINE_MIN and not line.startswith(\"## \")}",
   "comment": "A spec whose Tasks repeat two acceptance-criterion lines of 40+ characters word for word gets every correctly built non-product-flow package flagged as 'carries the spec's Tasks/Hints (2 lines)', so persist --strict blocks a clean review.",
   "fix": "Subtract the stripped kept lines from builder_lines.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Check reads the current SPEC.md, not the spec the packages were built from", "kind": "reliability", "confidence": 3,
   "file": ".agent/tools/review-findings.py", "line": 95, "evidence": ".agent/tools/review-findings.py:95", "verified": true,
   "validation": "spec_path is owner / 'SPEC.md' read at persist time", "excerpt": "",
   "comment": "If SPEC.md is edited between dispatch and persist (e.g. a Tasks entry quoting Summary text is added), the same review directory passes or fails depending on when persist runs. That contradicts the docstring's 'produces the same report'.",
   "fix": "Check at package-build time, or check against a spec snapshot saved in the review directory.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for package_violations or the strict gate", "kind": "testing", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 39, "evidence": ".agent/tools/review-findings.py:39", "verified": true,
   "validation": "diff adds two rejection rules and a strict-mode raise with no test files in the change", "excerpt": "",
   "comment": "Three plausible bugs would ship unnoticed: spec_sections putting the '## Tasks' heading in the wrong list, the endswith match missing a generated file, or the kept-line false positive. No fixture shows either rule rejecting a bad package or accepting a good one.",
   "fix": "Add fixtures: Tasks-leaking package (rejected), AC-only package whose AC a task repeats (accepted), package with a generated-file hunk (rejected).", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Error message points to `spec-context`, and the orchestrator change is not in the diff", "kind": "documentation", "confidence": 2,
   "file": ".agent/tools/review-findings.py", "line": 60, "evidence": ".agent/tools/review-findings.py:60", "verified": false,
   "validation": "the only occurrence of 'spec-context' in the readable (excerpted) file is the error message; the orchestrator change the summary describes is not in the diff", "excerpt": "",
   "comment": "Does a `spec-context` subcommand exist, and does the orchestrator now embed package.diff? If not, every strict persist fails with advice the operator cannot follow.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Generated-path match misses git-quoted paths", "kind": "correctness", "confidence": 3,
   "file": ".agent/tools/review-findings.py", "line": 64, "evidence": ".agent/tools/review-findings.py:64", "verified": true,
   "validation": "match is line.endswith(f\" b/{path}\") against the raw diff header", "excerpt": "",
   "comment": "Git quotes paths with spaces or non-ASCII characters (\"b/dir/a b.lock\"), so hunks of those generated files go unflagged. The cost is under-reporting only.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```