Read beyond the package: src/crew/core/review/review_vocabulary.py, plus a repo-wide search for `outcomes.jsonl`, `digest` and `"ts"`

Approach: redirect. Reading the per-repository `outcomes.jsonl` files is the right data source, but the module keeps its own copy of the label set. It should build the list from `review_vocabulary.Label`.

**Summary:** the digest silently drops every `concern` finding, because the module copies the label list instead of importing it. That needs fixing before this ships.

**1. [blocking] `LABELS` is a stale copy of the label vocabulary, so `concern` findings disappear** (`review_digest.py:9`)
- **What's wrong:** `review_vocabulary.py` says: "Every module that names a label imports it from here." It defines five labels: `blocking`, `attention`, `concern`, `nit`, `needs more info`. The digest hardcodes `LABELS = ("blocking", "attention", "nit", "needs more info")`, which leaves out `concern`.
- **Failure scenario:** a spec review records three `concern` findings this week. `label_counts` counts them, but `digest` only prints the labels in `LABELS`. The owner's weekly digest shows nothing for them, as if no concerns were raised.
- **Fix:** build the rows from `Label`. It is already ordered most severe first, so the order stays correct when the vocabulary changes.

**2. [attention] Records whose label isn't in the list are counted, then never shown** (`review_digest.py:21`)
- **What's wrong:** `counts[str(record.get("label"))]` turns a missing label into the key `"None"` and keeps any unknown label as it is. `digest` prints only the labels in `LABELS`, so those counts are thrown away with no warning.
- **Failure scenario:** an outcome written with a bracketed `"[blocking]"` label, or with no `label` field, is counted and then dropped. The digest totals come out lower than the real number of findings, with no hint that anything is missing.
- **Fix:** add an "other" row, or print a warning with the count of unrecognised labels.

**3. [attention] `since` is compared as raw text** (`review_digest.py:20`)
- **What's wrong:** `str(record.get("ts", "")) >= since` only works when `since` is exactly `YYYY-MM-DD` and `ts` is an ISO string.
- **Failure scenario:** an operator types `--since 12/01/2026`. Every timestamp starting with `"2026-"` sorts above `"12/..."`, so the digest counts all of history and still looks like a valid weekly result. The reverse case matters too: if `ts` were stored as an epoch number, `str(1764...)` sorts below `"2026-..."` and every record would be dropped.
- **Fix:** parse `since` with `date.fromisoformat` and reject anything that doesn't parse. I could not see the writer that sets `ts`, so its format is unconfirmed.

**4. [needs more info] The CLI wiring and tests aren't in the package**
The description promises a `crew review digest --since <date>` command. This package contains only the module: the search found no other reference to `digest`, and no CLI file or test file is included.
- **Question:** is the subcommand registered, and are there tests in another change?
- **Stakes:** if the command isn't registered, the operator gets an unknown-command error. And without tests, nothing would have caught the missing `concern` label in finding 1.

Not reviewed:
- **Prompt-text checks:** the change contains no prompt files.
- **Security:** there is no input surface beyond local files.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the digest hardcodes a label list that omits `concern`, contrary to the vocabulary module's own rule, so the weekly count silently undercounts; derive it from Label"},
 "findings": [
  {"label": "blocking", "title": "LABELS copies the vocabulary and omits `concern`, so concern findings never appear in the digest", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/review/review_digest.py", "line": 9, "evidence": "src/crew/core/review/review_vocabulary.py:10", "verified": true,
   "validation": "Label enum has BLOCKING, ATTENTION, CONCERN, NIT, NEEDS_MORE_INFO; its docstring says every module naming a label imports it from here; the digest's tuple lacks concern",
   "excerpt": "    ATTENTION = \"attention\"\n    CONCERN = \"concern\"\n    NIT = \"nit\"",
   "comment": "A week with three spec-review `concern` findings: label_counts tallies them, but digest() only prints rows for LABELS, which omits `concern`, so the owner's digest shows no concerns at all. This also breaks the vocabulary module's rule that every module naming a label imports it from `review_vocabulary`.",
   "fix": "Drop the local tuple and iterate `Label` from review_vocabulary (already ordered most severe first).",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Records with an unlisted or missing label are counted, then dropped from the output", "kind": "correctness", "confidence": 4,
   "file": "src/crew/core/review/review_digest.py", "line": 21, "evidence": "src/crew/core/review/review_digest.py:21", "verified": true,
   "validation": "counts keyed by str(record.get(\"label\")) -> 'None' for missing; digest() prints only LABELS keys",
   "excerpt": "            counts[str(record.get(\"label\"))] += 1",
   "comment": "An outcome with no `label` field (counted as \"None\") or a label outside the list is tallied and then never printed, so the digest totals come out lower than the real number of findings, with no hint that anything is missing.",
   "fix": "Print an 'other' row or warn with the count of unrecognised labels.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "`since` is compared as an unvalidated string", "kind": "correctness", "confidence": 3,
   "file": "src/crew/core/review/review_digest.py", "line": 20, "evidence": "src/crew/core/review/review_digest.py:20", "verified": true,
   "validation": "plain str >= comparison; no parsing of since or ts",
   "excerpt": "        if isinstance(record, dict) and str(record.get(\"ts\", \"\")) >= since:",
   "comment": "`--since 12/01/2026` makes every \"2026-...\" timestamp compare as later, so the digest counts all of history and still looks like a valid weekly result. A numeric epoch `ts` would instead sort below any ISO date and every record would be dropped.",
   "fix": "Parse since with date.fromisoformat and reject invalid input; compare against a parsed ts.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No CLI registration or tests for `crew review digest` in the package", "kind": "testing", "confidence": 2,
   "file": "src/crew/core/review/review_digest.py", "line": 25, "evidence": "src/crew/core/review/review_digest.py:25", "verified": true,
   "validation": "repo-wide grep for 'digest' finds only this module; no test file present",
   "excerpt": "def digest(reviews: Path, since: str) -> list[str]:",
   "comment": "Is the subcommand wired up, and are there tests in another change? If it isn't registered, the operator gets an unknown-command error. Without tests, nothing would have caught the missing `concern` row.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```