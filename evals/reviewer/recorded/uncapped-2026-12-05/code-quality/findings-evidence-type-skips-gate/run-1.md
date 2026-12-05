Read beyond the package: none (the case directory holds only `.agent/tools/review-findings.py`; there are no tests or callers to read)

**Review: reviewed-file gate in `check_strict` now runs only when a finding has evidence**

The change fixes the crash it was written for. Before, a nit with `evidence: None` reached `evidence.split(...)` and raised `AttributeError`; now that nit skips the gate.

The new condition does more than skip absent evidence, though. `isinstance(evidence, str)` also skips evidence that is present but has the wrong type. The block's comment says it only skips findings with "no evidence".

**[attention] A non-string evidence value now silently skips the reviewed-file gate (`review-findings.py:27`)**

- **Scenario:** a reviewer's JSON reply gives a nit `"evidence": ["lib/untouched.py:3"]` (a list), or a `{path, line}` object, and the run uses `persist --strict --files a.py`.
- **Before:** this crashed loudly with `AttributeError`.
- **Now:** `isinstance(evidence, str)` is false, so the whole check is skipped. The nit is emitted citing a file outside the reviewed set, which is exactly what the gate's comment (lines 28–29) says it exists to stop.
- **Who is affected:** only labels with no shape check above. The `blocking`/`attention` branch (lines 17–21) already rejects non-string evidence, so it is nits, `needs more info` and `concern` findings that slip through.
- **Fix:** skip only when evidence is truly absent (`None` or `""`), and raise a `ValueError` naming the finding when evidence is present but not a string. That keeps the unanchored-nit fix without turning a bad type into a pass.

**[needs more info] Regression test for both paths**

There are no tests in the package, so I can't tell whether one exists. Are there tests that run `check_strict` with `files` set on:
- (a) a nit with no `evidence` (must pass), and
- (b) a nit with non-string evidence (must be rejected)?

**Stakes:** without (a), the original `AttributeError` can come back unnoticed. Without (b), the silent skip above stays invisible. **How to settle it:** search the repo's tests for `check_strict(`. If (b) is missing, add both as one parametrised case.

**Assessment:** the fix is in the right place and solves the reported crash. The remaining problem is that the guard is too broad, which is a fix to the condition, not a redesign.

```crew-reply
{"assessment": {"word": "approve", "clause": "the guard at the right layer stops the AttributeError on an unanchored nit; only its isinstance check is too broad and silently passes non-string evidence"},
 "findings": [
  {"label": "attention", "title": "isinstance(evidence, str) makes non-string evidence silently skip the reviewed-file gate", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/review-findings.py", "line": 27, "evidence": ".agent/tools/review-findings.py:27", "verified": true,
   "validation": "Line 27 skips the gate whenever evidence is not a str. Lines 17-21 check evidence type only for blocking/attention, so nit, needs more info and concern findings with list or dict evidence reach line 27 unchecked.",
   "excerpt": "        if files and isinstance(evidence, str) and evidence:",
   "comment": "A nit whose evidence is a list such as [\"lib/untouched.py:3\"] or an object, under `persist --strict --files a.py`, used to crash loudly. Now the isinstance check is false, the reviewed-file gate is skipped, and the nit is emitted citing a file outside the reviewed set, which is the case the gate's comment says it exists to stop. The comment also says only findings with \"no evidence\" are skipped, but wrong-type evidence is skipped too.",
   "fix": "Skip only when evidence is None or empty; when it is present but not a string, raise a ValueError naming the finding instead of passing it.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "No visible regression test for unanchored and non-string evidence under --files", "kind": "testing", "confidence": 2,
   "file": ".agent/tools/review-findings.py", "line": 27, "evidence": ".agent/tools/review-findings.py:27", "verified": true,
   "validation": "The package holds only review-findings.py, so no test file could be read.",
   "excerpt": "", "comment": "Is there a test that runs check_strict with files set on (a) a nit with no evidence, which must pass, and (b) a nit with non-string evidence, which must be rejected? Without (a) the AttributeError fix can regress unnoticed; without (b) the silent skip at line 27 goes unseen. Searching the repo's tests for `check_strict(` settles it.",
   "fix": "Add both cases as one parametrised table in the existing check_strict tests.", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```