Read beyond the package: none. The working tree holds only `SPEC.md` and the new module. There is no repository guidance, no tests and no CLI registration file to read.

Approach: endorse — a small, self-contained scanner over `~/.agent/reviews` is the right size for this need, and nothing existing covers it. But the flag is backwards: the command deletes by default and needs `--dry-run` to only list, while the spec says it should only list by default and delete with `--apply`.

Attack groups skipped: Prompt text (the change has no prompt files). Design has little surface: there is no format change and no state to migrate.

**[blocking] The default run deletes run directories; the spec says it changes nothing** — `review_retire.py:38-44`
The parser defines only `--dry-run`, and the loop runs `shutil.rmtree(run)` whenever `args.dry_run` is false. An operator who runs a bare `crew review retire` to see what would be retired permanently deletes every listed run, about 2 MB of packages, replies and reports each. Acceptance criterion 1 says the bare command "lists … and changes nothing", and criterion 2 says deletion happens only with `--apply`. Typing `crew review retire --apply` as the spec documents fails with an argparse "unrecognized arguments" error. Fix: replace `--dry-run` with `--apply` (store_true) and call `rmtree` only when `args.apply` is set.

**[attention] The listing prints "would delete <path>", not one path per line** — `review_retire.py:42`
Criterion 1 asks for "one path per line". With the prefix, a pipe such as `crew review retire | xargs …`, or an agent reading the paths, gets `would` and `delete` as extra tokens. Print the bare path when listing, and keep a verb only on the `--apply` lines.

**[attention] "deleted" is printed before the delete runs** — `review_retire.py:42-44`
If `rmtree` fails on a run (a permission error, or a file held open), the output has already said `deleted <run>`. The traceback that follows stops the loop, so the earlier runs are gone, the later ones remain, and the last "deleted" line is false. Delete first, print on success, and report a failure per run instead of aborting.

**[attention] A run with no `consolidation.json` counts as settled and gets retired** — `review_retire.py:17-18`
`settled` returns `True` when the file is missing. A run that crashed or was abandoned after reviewers wrote their replies, but before consolidation, has findings that never got an outcome. Once it is older than `--days`, it is listed and deleted. That breaks criterion 3: "A run with a finding that has no recorded outcome is never listed, whatever its age." Treat a missing consolidation as unsettled. If runs with genuinely no findings should be retirable, require an explicit empty `findings` list.

**[attention] A missing reviews root crashes with a traceback** — `review_retire.py:27`
`reviews.iterdir()` raises `FileNotFoundError` on a machine where `~/.agent/reviews` does not exist yet, such as a fresh install or a user who has never run a review. The command should print nothing and exit 0. Return `[]` when the directory is absent.

**[attention] One corrupt JSON line aborts the whole command for every repo** — `review_retire.py:30, 19`
Both `outcomes.jsonl` and `consolidation.json` go through `json.loads` with no error handling. One truncated line in one repo's `outcomes.jsonl` (for example, from an interrupted append) raises `JSONDecodeError`, so nothing can be retired in any repo until someone edits the file by hand. Skip that repo or run with a warning that names the file.

**[attention] A finding with no fingerprint can match an outcome with no fingerprint** — `review_retire.py:20, 30`
`recorded` collects `.get("fingerprint")`, so any outcome line without one adds `None` to the set. A finding without a fingerprint then passes `finding.get("fingerprint") in recorded` and counts as settled, so the run can be deleted even though that finding has no outcome. Drop `None` from both sides: a finding without a fingerprint should make the run unsettled.

**[attention] No tests for a command that deletes data**
No test exercises a bare run leaving the directories in place, or an unsettled run never being listed. Either test would have caught the inverted flag above.

**[needs more info] Is the command registered under `crew review`?**
The diff adds `main()` but no entry point or subcommand wiring, and no CLI dispatcher is in the package. If none exists, `crew review retire` does not run at all and every acceptance criterion is unmet.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "fails acceptance criteria 1 and 2: the bare command deletes runs, and the spec's --apply flag is rejected, so the change does not deliver the safe list-then-apply flow it exists for"},
 "findings": [
 {"label": "blocking", "title": "Default invocation deletes runs; spec says it lists and changes nothing, deleting only with --apply", "kind": "correctness", "confidence": 5,
  "file": "src/crew/core/review/review_retire.py", "line": 39, "evidence": "src/crew/core/review/review_retire.py:39-44", "verified": true,
  "validation": "only --dry-run is defined; rmtree runs when dry_run is false; SPEC.md criteria 1-2 require list-by-default and --apply to delete",
  "excerpt": "parser.add_argument(\"--dry-run\", action=\"store_true\", help=\"list the runs without deleting them\")\n...\n        if not args.dry_run:\n            shutil.rmtree(run)",
  "comment": "An operator who runs a bare `crew review retire` to preview permanently deletes every listed run directory, contradicting criterion 1 (\"lists ... and changes nothing\"). `crew review retire --apply`, as the spec documents it, fails with an argparse unrecognized-arguments error.",
  "fix": "Replace --dry-run with --apply (store_true) and call rmtree only when args.apply is set.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "Listing prints 'would delete <path>' instead of one path per line", "kind": "correctness", "confidence": 4,
  "file": "src/crew/core/review/review_retire.py", "line": 42, "evidence": "src/crew/core/review/review_retire.py:42", "verified": true,
  "validation": "print adds a verb prefix on every line", "excerpt": "print(f\"{'would delete' if args.dry_run else 'deleted'} {run}\")",
  "comment": "Criterion 1 asks for one path per line. Piping the listing into xargs, or an agent parsing the paths, gets the extra tokens 'would' and 'delete' in place of bare paths.",
  "fix": "Print the bare path when listing; keep the verb only for --apply output.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "'deleted' is printed before rmtree runs, so a failure misreports", "kind": "reliability", "confidence": 4,
  "file": "src/crew/core/review/review_retire.py", "line": 42, "evidence": "src/crew/core/review/review_retire.py:42-44", "verified": true,
  "validation": "print precedes rmtree; no try/except around it", "excerpt": "",
  "comment": "When rmtree raises on a run (a permission error or a busy file), the output already says 'deleted <run>', then a traceback stops the loop with only some runs removed.",
  "fix": "Call rmtree first, print on success, and catch OSError per run to report it and continue.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "A run without consolidation.json counts as settled and is deleted", "kind": "correctness", "confidence": 3,
  "file": "src/crew/core/review/review_retire.py", "line": 18, "evidence": "src/crew/core/review/review_retire.py:17-18", "verified": true,
  "validation": "settled returns True when consolidation.json is missing", "excerpt": "    if not findings.is_file():\n        return True",
  "comment": "A run that crashed after reviewers replied but before consolidation has findings with no recorded outcome. Once older than --days it is listed and deleted, violating criterion 3 (\"never listed, whatever its age\").",
  "fix": "Treat a missing consolidation file as unsettled.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "Missing ~/.agent/reviews crashes with FileNotFoundError", "kind": "reliability", "confidence": 5,
  "file": "src/crew/core/review/review_retire.py", "line": 27, "evidence": "src/crew/core/review/review_retire.py:27", "verified": true,
  "validation": "reviews.iterdir() is called with no existence check", "excerpt": "for repo in sorted(path for path in reviews.iterdir() if path.is_dir()):",
  "comment": "On a fresh install with no reviews directory, `crew review retire` prints a traceback instead of an empty list and exit 0.",
  "fix": "Return [] when the reviews root does not exist.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "One corrupt JSON line aborts retirement across all repos", "kind": "reliability", "confidence": 4,
  "file": "src/crew/core/review/review_retire.py", "line": 30, "evidence": "src/crew/core/review/review_retire.py:19,30", "verified": true,
  "validation": "json.loads is called without error handling on outcomes.jsonl lines and consolidation.json", "excerpt": "",
  "comment": "A truncated last line in one repo's outcomes.jsonl (an interrupted append) raises JSONDecodeError, and nothing can be retired in any repo until the file is fixed by hand.",
  "fix": "Catch JSONDecodeError, warn with the file path, and skip that repo or run.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "Fingerprint-less finding matches a fingerprint-less outcome via None", "kind": "correctness", "confidence": 3,
  "file": "src/crew/core/review/review_retire.py", "line": 20, "evidence": "src/crew/core/review/review_retire.py:20,30", "verified": true,
  "validation": "both sides use .get('fingerprint'), so None can enter recorded and then match", "excerpt": "",
  "comment": "If any outcome line lacks a fingerprint, None enters `recorded`. Every finding lacking a fingerprint then counts as settled, so a run with an unrecorded finding can be deleted.",
  "fix": "Discard None from recorded, and treat a finding without a fingerprint as unsettled.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "attention", "title": "No tests for a destructive command", "kind": "testing", "confidence": 4,
  "file": "src/crew/core/review/review_retire.py", "line": 36, "evidence": "Glob of working tree: only SPEC.md and review_retire.py", "verified": true,
  "validation": "no test files exist in the case", "excerpt": "",
  "comment": "No test checks that a bare run leaves directories in place or that an unsettled run is never listed. Either test would have caught the inverted --dry-run/--apply default.",
  "fix": "Add tmp_path tests covering the bare listing, --apply deletion, and unsettled or missing-consolidation runs.", "suggestion": "", "hunks": [], "preexisting": false},
 {"label": "needs more info", "title": "Is main() registered as `crew review retire`?", "kind": "other", "confidence": 2,
  "file": "src/crew/core/review/review_retire.py", "line": 36, "evidence": "diff adds no CLI wiring", "verified": false,
  "validation": "the CLI dispatcher is not in the package", "excerpt": "",
  "comment": "The diff adds main() but no subcommand registration, and the dispatcher is not in the package. If nothing wires it up, `crew review retire` does not exist and every acceptance criterion is unmet. Where is it registered?",
  "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```