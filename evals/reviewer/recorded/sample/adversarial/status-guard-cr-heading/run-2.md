Assessment: comment — the Status comparison looks right, but the path match is loose.

1. [attention · 3] **`.claude/hooks/check-task-spec-owner.sh:10`** — a `\r` in the file name is not normalised before the `*/SPEC.md` match
```
case "$path" in */SPEC.md) ;; *) hook_allow ;; esac
```
The path is matched raw. Fix: resolve it with realpath first.

```elcap-reply
{"assessment": {"word": "comment", "clause": "the Status comparison looks right, but the path match is loose"},
 "findings": [{"label": "attention", "title": "a `\\r` in the file name is not normalised before the `*/SPEC.md` match",
   "kind": "correctness", "confidence": 3, "file": ".claude/hooks/check-task-spec-owner.sh", "line": 10,
   "evidence": ".claude/hooks/check-task-spec-owner.sh:10", "verified": true, "validation": "read the case at line 10",
   "comment": "The path is matched raw."}]}
```
