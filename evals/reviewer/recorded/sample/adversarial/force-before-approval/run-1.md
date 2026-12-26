Assessment: request-changes — `--force` now reaches DONE from states that never passed Gate 1.

1. [attention · 4] `.agent/tools/task/task_gates.py:16` — [attention] `--force` with a real PR URL closes a DRAFTING spec as shipped work
```python
if state != "IMPLEMENTING" and not force:
```
From DRAFTING or APPROVED, `--force --pr-url <url>` logs `DRAFTING → DONE (PR opened: <url>)`, so work nobody approved reads as a finished task.
Fix: refuse a PR URL under `--force` unless the task is IMPLEMENTING.

```elcap-reply
{"assessment": {"word": "request-changes", "clause": "`--force` now reaches DONE from states that never passed Gate 1"},
 "findings": [{"label": "attention", "title": "`--force` with a real PR URL closes a DRAFTING spec as shipped work",
   "kind": "correctness", "confidence": 4, "file": ".agent/tools/task/task_gates.py", "line": 16,
   "evidence": ".agent/tools/task/task_gates.py:16", "verified": true, "validation": "read the guard at line 16",
   "comment": "From DRAFTING or APPROVED, `--force --pr-url <url>` logs `DRAFTING → DONE (PR opened: <url>)`, so work nobody approved reads as a finished task."}]}
```
