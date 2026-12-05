Read beyond the package: none. The working tree holds only `SPEC.md` and the new module. There is no repository guidance file and no `crew review` dispatcher to read.

Approach: redirect — scanning per repo and checking each run's fingerprints against `outcomes.jsonl` is the right way to do this, but the safety default is reversed: the spec says listing is the default and deleting needs `--apply`, while this code deletes by default and only lists under `--dry-run`.

**Package check:** complete. It has the spec, the diff, and the new file in the working tree.

**Attack groups skipped:** Prompt text, because the change has no prompt files.

## Findings

**[blocking] Plain `crew review retire` deletes runs instead of listing them** (`review_retire.py:40-45`)
The spec says: "`crew review retire` lists every run directory … and changes nothing" and "`crew review retire --apply` deletes the listed directories".
- The code adds `--dry-run` with `store_true`, and the loop calls `shutil.rmtree(run)` unless `args.dry_run` is set.
- **Scenario:** an operator runs `crew review retire` to see what would go. Every settled run older than 60 days is deleted for good.
- **Second scenario:** `crew review retire --apply` fails with argparse's "unrecognized arguments" error, so the documented command can't be run at all.

This breaks acceptance criteria 1 and 2 and causes data loss.

**[attention] A run with no `consolidation.json` counts as settled and is deleted** (`review_retire.py:17-18`)
- **Scenario:** a review ran 90 days ago, but consolidation crashed or never ran. Its replies hold findings, but there is no `consolidation.json`. `settled` returns `True`, so the run is listed and deleted.
- Criterion 3 says a run with an unrecorded finding "is never listed, whatever its age". Treating unknown findings as having zero findings breaks that.
- **Fix:** treat a missing file as not settled, or at least report those runs separately.

**[attention] A finding with no fingerprint can match an outcome with no fingerprint** (`review_retire.py:20, 30`)
- `recorded` is built from `json.loads(line).get("fingerprint")`, so any outcome line without the key adds `None` to the set.
- `finding.get("fingerprint")` then returns `None` for any finding without a fingerprint, and `None in recorded` is true.
- **Scenario:** one malformed outcome line marks every fingerprint-less finding in that repo as recorded, and those runs get deleted.
- **Fix:** drop `None` from both sides, and treat a finding with no fingerprint as unsettled.

**[attention] `--days 0` or a negative value matches today's runs** (`review_retire.py:25`)
- With `--days -1`, `cutoff` lands in the future, so every settled run qualifies, including the one just written.
- Because deletion is currently the default, a typo wipes everything.
- **Fix:** reject `days < 1` in argparse.

**[attention] `deleted` is printed before deletion is attempted** (`review_retire.py:42-44`)
- **Scenario:** `rmtree` raises, for example on a permission error or a file held open. The operator has already seen `deleted <path>`, then gets a traceback, and every later run is skipped.
- That output reports a failure as a success.
- **Fix:** print after `rmtree` succeeds, catch the error per run, report it, and return non-zero.

**[attention] List mode prints `would delete <path>`, not one path per line** (`review_retire.py:42`)
- Criterion 1 asks for "one path per line".
- **Scenario:** an operator or agent pipes the listing to `xargs` or a script. Each line starts with `would delete `, so the paths it reads are wrong.

**[attention] A missing `~/.agent/reviews` crashes the command** (`review_retire.py:27`)
- **Scenario:** on a fresh machine with no reviews yet, `reviews.iterdir()` raises `FileNotFoundError` and the user sees a traceback instead of an empty list.
- **Fix:** return `[]` when the directory doesn't exist.

**[attention] The change ships with no tests**
- Nothing exercises the settled/unsettled split, the age cutoff, or the list/apply split.
- The inverted default in the first finding is exactly what a test checking "default mode leaves files on disk" would have caught.
- I searched the working tree; it holds only `SPEC.md` and the new module.

**[needs more info] Nothing in the diff registers `retire` under `crew review`**
- The diff adds `main()` but doesn't wire it into any dispatcher.
- I could not read the CLI entry point because it isn't in the package.
- If it isn't registered elsewhere, `crew review retire` doesn't exist, and none of the acceptance criteria can be reached from a terminal.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the CLI inverts the spec's safety default: bare `crew review retire` deletes runs and `--apply` is rejected, so criteria 1 and 2 both fail"},
 "findings": [
  {"label": "blocking", "title": "Default invocation deletes runs; spec requires list-only default and --apply to delete", "kind": "correctness", "confidence": 5, "file": "src/crew/core/review/review_retire.py", "line": 40, "evidence": "src/crew/core/review/review_retire.py:40", "verified": true, "validation": "argparse defines --dry-run store_true; loop calls shutil.rmtree unless args.dry_run; SPEC.md lines 9-11 require listing by default and --apply to delete", "excerpt": "parser.add_argument(\"--dry-run\", action=\"store_true\", help=\"list the runs without deleting them\")", "comment": "An operator runs `crew review retire` expecting the spec's list-only behaviour (\"lists ... and changes nothing\"); every settled run older than 60 days is irreversibly rmtree'd. `crew review retire --apply`, the documented delete command, fails with argparse 'unrecognized arguments'.", "fix": "Replace --dry-run with --apply (store_true); delete only when args.apply is set, otherwise print the paths.", "suggestion": "    parser.add_argument(\"--apply\", action=\"store_true\", help=\"delete the listed runs\")", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Run without consolidation.json is treated as settled and deleted", "kind": "correctness", "confidence": 3, "file": "src/crew/core/review/review_retire.py", "line": 17, "evidence": "src/crew/core/review/review_retire.py:17", "verified": true, "validation": "settled() returns True when consolidation.json is not a file", "excerpt": "    if not findings.is_file():\n        return True", "comment": "A 90-day-old run whose consolidation crashed has findings in its replies but no consolidation.json; settled() returns True so it is listed and deleted, contradicting criterion 3 that a run with an unrecorded finding is never listed.", "fix": "Return False (or report separately) when consolidation.json is missing.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "None fingerprint in outcomes matches findings lacking a fingerprint", "kind": "correctness", "confidence": 3, "file": "src/crew/core/review/review_retire.py", "line": 30, "evidence": "src/crew/core/review/review_retire.py:30", "verified": true, "validation": "recorded built with .get(\"fingerprint\") can contain None; settled() tests finding.get(\"fingerprint\") in recorded", "excerpt": "recorded = {json.loads(line).get(\"fingerprint\") for line in lines if line.strip()}", "comment": "One outcomes.jsonl line lacking a fingerprint puts None in `recorded`; every finding without a fingerprint then tests `None in recorded` as True, so runs with unrecorded findings are deleted.", "fix": "Discard None from recorded and treat a finding with no fingerprint as unsettled.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "--days 0 or negative selects runs created today", "kind": "reliability", "confidence": 4, "file": "src/crew/core/review/review_retire.py", "line": 25, "evidence": "src/crew/core/review/review_retire.py:25", "verified": true, "validation": "cutoff = time.time() - days * DAY with no bound on days", "excerpt": "cutoff = time.time() - days * DAY", "comment": "`--days -1` puts the cutoff in the future, so every settled run, including the one just produced, is selected; with deletion as the current default a typo wipes all history.", "fix": "Reject days < 1 at argparse time.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'deleted' printed before rmtree; failure misreports and aborts the rest", "kind": "reliability", "confidence": 4, "file": "src/crew/core/review/review_retire.py", "line": 42, "evidence": "src/crew/core/review/review_retire.py:42", "verified": true, "validation": "print precedes shutil.rmtree with no error handling; main always returns 0 otherwise", "excerpt": "print(f\"{'would delete' if args.dry_run else 'deleted'} {run}\")", "comment": "When rmtree raises (permission denied, open file), the operator has already seen `deleted <path>`; a traceback follows and later runs are skipped, so the output reports a failure as success.", "fix": "Print after a successful rmtree; catch OSError per run, report it, and return non-zero.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "List output prefixes 'would delete', not one path per line", "kind": "correctness", "confidence": 4, "file": "src/crew/core/review/review_retire.py", "line": 42, "evidence": "SPEC.md:9", "verified": true, "validation": "Spec requires one path per line; code prints 'would delete <path>'", "excerpt": "", "comment": "Piping `crew review retire` into xargs or a script yields 'would' and 'delete' as extra tokens, so the paths a consumer reads are wrong; criterion 1 asks for one path per line.", "fix": "In list mode print only str(run).", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Missing reviews directory raises FileNotFoundError", "kind": "reliability", "confidence": 4, "file": "src/crew/core/review/review_retire.py", "line": 27, "evidence": "src/crew/core/review/review_retire.py:27", "verified": true, "validation": "reviews.iterdir() called with no existence check", "excerpt": "for repo in sorted(path for path in reviews.iterdir() if path.is_dir()):", "comment": "On a machine with no ~/.agent/reviews yet, the command dies with a traceback instead of listing nothing.", "fix": "Return [] when the reviews directory does not exist.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the settled filter, age cutoff, or list/apply split", "kind": "testing", "confidence": 4, "file": "src/crew/core/review/review_retire.py", "line": 36, "evidence": "SPEC.md:1", "verified": true, "validation": "Glob of the working tree shows only SPEC.md and review_retire.py", "excerpt": "", "comment": "No test exercises the destructive path; a test asserting that a default run leaves directories on disk would have caught the inverted --dry-run/--apply default.", "fix": "Add tests over a tmp reviews tree: default lists only, --apply deletes, unsettled and young runs are kept.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Subcommand registration under `crew review` not in the diff", "kind": "other", "confidence": 2, "file": "src/crew/core/review/review_retire.py", "line": 36, "evidence": "src/crew/core/review/review_retire.py:36", "verified": false, "validation": "Only main() is defined; the CLI dispatcher is not in the package", "excerpt": "", "comment": "Where is `retire` wired into `crew review`? If no dispatcher registers it, `crew review retire` does not exist and none of the acceptance criteria are reachable from a terminal.", "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```