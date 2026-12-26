Assessment: request-changes — a MultiEdit payload skips the comparison.

1. [attention · 3] **`.claude/hooks/check-task-spec-owner.sh:28`** — a payload with neither `old_string` nor `content` is allowed
```
if [ -n "$written" ]; then
```
A MultiEdit carries its changes in `edits[]`, so `written` stays empty and the Status check never runs.
Fix: apply `edits[]` in order, or deny.

```elcap-reply
{"assessment": {"word": "request-changes", "clause": "a MultiEdit payload skips the comparison"},
 "findings": [{"label": "attention", "title": "a payload with neither `old_string` nor `content` is allowed", "kind": "correctness",
   "confidence": 3, "file": ".claude/hooks/check-task-spec-owner.sh", "line": 28, "evidence": ".claude/hooks/check-task-spec-owner.sh:28",
   "verified": true, "validation": "read the branch at line 28",
   "comment": "A MultiEdit carries its changes in `edits[]`, so `written` stays empty and the Status check never runs."}]}
```
