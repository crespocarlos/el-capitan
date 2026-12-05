Read beyond the package: src/crew/core/review/review_vocabulary.py (the package names it as an unchanged file, but it is the label owner, so I read it); a directory listing of the case (it holds only these two files)

**Approach: endorse.** A small read-only function that sums each repository's existing `outcomes.jsonl` is the right size for a weekly look back. It adds no new store and no new format, and it changes nothing other code depends on.

**Alternatives considered:**
- **Don't build it; use a `jq` one-liner over `~/.agent/reviews/*/outcomes.jsonl`.** This loses because it doesn't skip a half-written last line from an interrupted writer, it has no fixed label order, and the owner has to rebuild it every week. The need is something to run each week, so a command earns its place.
- **A general reader for `outcomes.jsonl` that the digest and future reports share.** This is the stronger design once a second report needs the same records, for example a per-repository or per-`kind` breakdown. With only one use today, the engineering practices say to wait for a third use before abstracting. The digest wins for now, as long as it takes its labels from the shared vocabulary so that a later move only changes where the file is read.

**Next changes and their cost:**
- **A per-repository or per-`kind` breakdown.** This is cheap: change the `Counter` key to a tuple.
- **A new label added to `Label`.** This should cost nothing. Under this diff it means editing two places, and the copy that is missed drops that label from the output without any warning. That is the finding below.

**Contract check:** the diff adds one new module and changes no export, flag, file format or other key. I found 0 consumers that could break.

## Findings

**[blocking] `LABELS` is a second copy of `Label`, and it already leaves out `concern`**

`review_digest.py:9` declares its own tuple: `LABELS = ("blocking", "attention", "nit", "needs more info")`. But `review_vocabulary.py:1-2` says *"Every module that names a label imports it from here,"* and the `Label` enum there has five members, including `CONCERN = "concern"` between `ATTENTION` and `NIT`.

**What goes wrong:** spec and idea reviews record findings labelled `concern`. `label_counts` counts them, but `digest` prints only the labels in `LABELS`, so those findings never appear in the output. The owner's weekly digest under-reports, and nothing in the output says so. The same thing will happen to the next label added to `Label`.

**Fix:** import the enum (`from crew.core.review.review_vocabulary import Label`), loop over `Label` (its definition order is already most severe first), and delete `LABELS`.

```crew-reply
{"assessment": {"word": "approve", "clause": "a small read-only sum over the existing outcomes.jsonl is the right design; it must take its label set from the shared vocabulary instead of a copy that already omits concern"},
 "findings": [{"label": "blocking", "title": "LABELS duplicates the Label enum and omits `concern`, so concern findings vanish from the digest", "kind": "correctness", "confidence": 5,
   "file": "src/crew/core/review/review_digest.py", "line": 9, "evidence": "src/crew/core/review/review_vocabulary.py:15", "verified": true,
   "validation": "Label has five members including CONCERN = \"concern\"; the module docstring says every module that names a label imports it from here; the digest's tuple lists four and omits concern",
   "excerpt": "    ATTENTION = \"attention\"\n    CONCERN = \"concern\"\n    NIT = \"nit\"",
   "comment": "The label set now has two owners. Spec and idea reviews record findings labelled `concern`; `label_counts` counts them, but `digest` prints only the labels in `LABELS`, so those findings never appear in the owner's weekly digest and nothing in the output says so. The same thing will happen to the next label added to `Label`. The vocabulary module states that every module naming a label imports it from there.",
   "fix": "Import Label from crew.core.review.review_vocabulary, loop over Label (its definition order is already most severe first), and delete the LABELS tuple.",
   "suggestion": "", "hunks": [], "preexisting": false}]}
```