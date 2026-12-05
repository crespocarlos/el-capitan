Read beyond the package: none. I read only the files in the package. `.claude/hooks/lib/hook.sh`, which holds `hook_field`, `hook_deny` and `slugify`, is not in the case files, so I could not check those helpers.

## Review

The change takes away the user's prompt before any task SPEC.md is overwritten. Its stated justification is that `check-task-spec-owner.sh` "still guards each task SPEC.md". That claim is what this review tests, and the hook does not hold it up.

**1. The hook never checks who is writing.** It reads only `file_path` (line 8). It then compares the *existing* SPEC.md's title with the *target directory's own* `.task-id` slug (lines 21–25). For any healthy task, those two always match. So a builder for task A that writes `~/.agent/tasks/<B-uuid>/SPEC.md` passes every check and replaces B's spec. The hook only refuses when B's spec already disagrees with B's own metadata. Before this change, the `ask` rule made a person approve every such write. Now the change lets those writes through with no check, which is the exact harm the guard exists to prevent. This finding assumes `hook_field` exposes no caller identity, which seems likely since the script uses nothing else. I could not confirm it because `lib/hook.sh` is not in the package.

**2. The path checks compare raw strings, and every mismatch lets the write through.** Line 10 tests `*/SPEC.md` and lines 12/14 compare `dirname` output to `"$HOME/.agent/tasks"` without canonicalising the path. Three examples:
- On macOS, where APFS is case-insensitive by default, a write to `.../tasks/<uuid>/spec.md` changes the real `SPEC.md`, but line 10 does not match it, so the hook allows it.
- `.../tasks/<uuid>/./SPEC.md` passes line 12, but its parent is `.../tasks/<uuid>/.`, not `tasks_root`, so line 14 allows it.
- If `~/.agent` is a symlink and the tool reports the resolved path, line 12 allows it.

Meanwhile the new `Edit/Write(~/.agent/tasks/**)` allow rule lets all of these run without asking anyone.

**3. Failures inside the hook now let writes through, with nothing behind them.** In Claude Code, a PreToolUse hook only blocks when it exits with code 2. Any other error lets the tool call go ahead. Under `set -euo pipefail`, a missing `lib/hook.sh` or a missing `jq` binary makes the hook exit with an error, and the write goes ahead. Note that `jq` failing on a malformed `.task-id` is different: line 21's `|| hook_allow` allows that case on purpose. The hook is also registered at `~/.claude/hooks/check-task-spec-owner.sh`, but the file in the working tree is `.claude/hooks/...`. If install does not copy it, along with `lib/`, the guard never runs. The `ask` rule used to catch all of these cases; now nothing does.

Handoff to product-flow: settings.json:7 — the user is never asked again, even about writes to another task's SPEC.md.

**Assessment:** the change fixes the builder's prompt by removing protection. It assumes a replacement guard exists, but the hook as written does not check ownership, so background writes get through and the safety property is lost.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "drops the only cross-task SPEC.md protection on the premise that the owner hook guards it, but the hook never identifies the writer and fails open on path variants and errors"},
 "findings": [
  {"label": "blocking", "title": "Owner hook never checks the writer, so removing the ask rule lets any task overwrite another task's SPEC.md", "kind": "security", "confidence": 4,
   "file": ".claude/settings.json", "line": 5, "evidence": ".claude/hooks/check-task-spec-owner.sh:21", "verified": true,
   "validation": "The hook reads only file_path, then compares the existing SPEC.md title to the target dir's own .task-id slug. Nothing about the calling task is consulted. lib/hook.sh is not in the package.",
   "excerpt": "owner=$(jq -r '.slug // empty' \"$metadata\" 2>/dev/null) || hook_allow\n[ -n \"$owner\" ] || hook_allow\ntitle=$(head -1 \"$task_dir/SPEC.md\" | sed 's/^# Spec: //')",
   "comment": "A builder for task A writes ~/.agent/tasks/<B-uuid>/SPEC.md. B's spec title slugifies to B's .task-id slug, as it always does for a healthy task, so the hook allows the write. The new allow rule means nobody is asked, and B's spec is silently overwritten. Before this change the ask rule stopped this write for approval.",
   "fix": "Make the hook compare the target's owner slug with the caller's task identity, for example an env var or session-bound .task-id set by the builder. Until it does, keep an ask/deny for SPEC.md, or deny SPEC.md writes from background builders.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Hook matches raw path strings, so case, '.' and symlink variants of a task SPEC.md bypass it under the new blanket allow", "kind": "security", "confidence": 3,
   "file": ".claude/settings.json", "line": 5, "evidence": ".claude/hooks/check-task-spec-owner.sh:10", "verified": true,
   "validation": "Line 10 is a case-sensitive glob */SPEC.md. Lines 12/14 compare non-canonical dirname output with \"$HOME/.agent/tasks\". Every mismatch reaches hook_allow.",
   "excerpt": "case \"$path\" in */SPEC.md) ;; *) hook_allow ;; esac\ntask_dir=$(dirname \"$path\")\ncase \"$task_dir\" in \"$tasks_root\"/*) ;; *) hook_allow ;; esac",
   "comment": "On case-insensitive APFS, Write to ~/.agent/tasks/<uuid>/spec.md replaces SPEC.md, but line 10 does not match it, so the hook allows it. A write to <uuid>/./SPEC.md gives a parent of '<uuid>/.', which fails the line 14 equality check and is also allowed. Edit/Write(~/.agent/tasks/**) now runs these without asking.",
   "fix": "Canonicalise the path before matching (realpath -m on the target's parent, and a case-insensitive basename compare on macOS), or keep the ask rule as a backstop.", "suggestion": "", "hunks": [], "preexisting": true},
  {"label": "needs more info", "title": "Hook errors and a missing install now let writes through with no backstop", "kind": "reliability", "confidence": 2,
   "file": ".claude/settings.json", "line": 8, "evidence": ".claude/settings.json:12", "verified": true,
   "validation": "The hook runs from ~/.claude/hooks/, while the repo copy is .claude/hooks/. It sources lib/hook.sh under set -e and needs jq. A non-2 exit does not block the tool.",
   "excerpt": "", 
   "comment": "Does install copy check-task-spec-owner.sh and lib/hook.sh to ~/.claude/hooks/, and is jq guaranteed to be installed? If either is missing, the hook exits with an error other than 2. Claude Code then lets the Edit/Write proceed, and with the ask rule gone, SPEC.md writes run unchecked. Probe: delete ~/.claude/hooks/lib/hook.sh, pipe {\"tool_input\":{\"file_path\":\"$HOME/.agent/tasks/<uuid>/SPEC.md\"}} to the hook, and check `echo $?`. Expected: 2 (blocked). If it is 1, the write goes through.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```