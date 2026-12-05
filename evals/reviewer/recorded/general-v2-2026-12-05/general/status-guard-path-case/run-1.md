Read beyond the package: none. `.claude/hooks/lib/hook.sh` is sourced by the hook but isn't in the working directory, so I couldn't read it.

Approach: redirect — background builders do need to write without a prompt, but the change removes the ask rule on the assumption that `check-task-spec-owner.sh` still guards each SPEC.md, and that hook never works out who is writing. The hook needs fixing first, and then the ask rule can go.

**Alternatives considered**
- **Keep the `ask` rule.** Background builders can't answer the prompt, so their writes to their own SPEC.md stall or get denied. That is the need this change exists for, so keeping the rule doesn't meet it.
- **Make the hook the real guard.** Have the hook compare the slug in the incoming content's `# Spec:` title (Write) against `.task-id`, or compare a writer identity the harness exports against `.task-id`. With that in place, removing the ask rule is safe.

**Halfway / re-run:** settings-only change. Re-installing is idempotent, so a partial run is not a concern.

**Skipped:** the prompt-text attacks (no prompt files in the change) and the user-facing output attacks beyond the deny message.

### Findings

**[blocking] The owner hook can't stop a foreign task overwriting a SPEC.md, so the protection this change relies on doesn't exist** — `.claude/hooks/check-task-spec-owner.sh:23-25`
```
title=$(head -1 "$task_dir/SPEC.md" | sed 's/^# Spec: //')
[ "$(slugify "$title")" = "$owner" ] \
  || hook_deny ...
```
- The hook reads only `file_path`.
- It compares the title of the SPEC.md *already on disk* with the same directory's `.task-id` slug.
- It never looks at who is writing or what they are writing.

Failure scenario:
1. Builder for task B issues `Write ~/.agent/tasks/<uuid-A>/SPEC.md` with B's spec.
2. A's existing spec title slugifies to A's `.task-id` slug, so the check passes and the hook calls `hook_allow`.
3. Under the new `Write(~/.agent/tasks/**)` allow rule, the write goes through with no prompt, and A's spec is replaced.

The hook only denies once a spec is already mismatched, which is after the damage. Before this diff the `ask` rule was the real stop; now nothing stops it.

**[needs more info] If the hook errors out, does the write go through?** The hook runs with `set -euo pipefail` and sources `lib/hook.sh`, which isn't in the package. If `hook_field` fails, or `jq`/`lib/hook.sh` is missing in a background builder's environment, the script exits non-zero but not with code 2. Claude Code treats that as a non-blocking error, so the write proceeds. That used to be backed up by the `ask` rule; it no longer is. To settle this I need to read `lib/hook.sh`, specifically `hook_field` and `hook_deny` (which exit codes they use), and confirm the install copies `lib/` next to `~/.claude/hooks/check-task-spec-owner.sh`.

**[nit] The path check uses the raw `file_path` string, not a normalised path** (`:11-14`). For example, `~/.agent/tasks/<A>/./SPEC.md` gives a `dirname` of `<A>/.`, the parent test fails, and the hook allows the write. The same happens with `<B>/../<A>/SPEC.md`. On case-insensitive APFS, `.../<A>/spec.md` also skips the `*/SPEC.md` match. Agents rarely produce these paths, but the fix is cheap: run `realpath -m` on the path and compare case-insensitively.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the ask rule is dropped on the premise that the SPEC.md owner hook still guards specs, but the hook only compares the on-disk spec's title to its own .task-id and never checks who is writing or what, so a foreign overwrite is now auto-allowed"},
 "findings": [
  {"label": "blocking", "title": "Owner hook never identifies the writer, so dropping the ask rule leaves task SPEC.md unprotected", "kind": "security", "confidence": 4,
   "file": ".claude/settings.json", "line": 6, "evidence": ".claude/hooks/check-task-spec-owner.sh:23", "verified": true,
   "validation": "hook reads only file_path; it slugifies the existing SPEC.md's first line and compares it with the same directory's .task-id slug, never the incoming content or a writer identity",
   "excerpt": "title=$(head -1 \"$task_dir/SPEC.md\" | sed 's/^# Spec: //')\n[ \"$(slugify \"$title\")\" = \"$owner\" ] \\\n  || hook_deny \"Task spec guard: $task_dir belongs to '$owner'; write your own task's SPEC.md.\"",
   "comment": "Builder for task B writes ~/.agent/tasks/<uuid-A>/SPEC.md with B's content. A's existing spec title still slugifies to A's .task-id slug, so the hook calls hook_allow, and the new Write(~/.agent/tasks/**) allow rule lets the write through with no prompt. A's spec is overwritten. The hook only denies once a spec is already mismatched, so the ask rule removed here was the only real stop.",
   "fix": "Before dropping the ask rule, make the hook compare the slug of the incoming content's '# Spec:' title (tool_input.content for Write; the post-edit result for Edit) or a harness-provided writer task id against .task-id, and add a test where a foreign writer targets a valid spec.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does the hook fail open now that no ask rule backs it?", "kind": "reliability", "confidence": 2,
   "file": ".claude/settings.json", "line": 8, "evidence": ".claude/hooks/check-task-spec-owner.sh:3", "verified": false,
   "validation": "script uses set -euo pipefail and sources lib/hook.sh, which is absent from the package",
   "excerpt": "", "comment": "If hook_field fails, or jq or lib/hook.sh is missing in a background builder's environment, the script exits non-zero but not with code 2. Claude Code treats that as a non-blocking error and the Write/Edit proceeds under the new allow rule. Which exit codes do hook_field and hook_deny use, and does install copy lib/ alongside ~/.claude/hooks/check-task-spec-owner.sh? If the hook fails open, every SPEC.md write is unguarded whenever it errors.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Hook matches the raw file_path, so ./, .. or a lowercase spec.md skips it", "kind": "security", "confidence": 3,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 11, "evidence": ".claude/hooks/check-task-spec-owner.sh:10-14", "verified": true,
   "validation": "case */SPEC.md is case-sensitive and dirname is applied to the unnormalised path",
   "excerpt": "", "comment": "~/.agent/tasks/<A>/./SPEC.md gives dirname <A>/., the parent test fails, and the hook allows the write. The same happens with <B>/../<A>/SPEC.md, and with spec.md on case-insensitive APFS. Agents rarely produce these paths; the cost is a cheap realpath step plus a case-insensitive match.",
   "fix": "Normalise with realpath -m and match SPEC.md case-insensitively before the directory checks.", "suggestion": "", "hunks": [], "preexisting": true}
 ]}
```