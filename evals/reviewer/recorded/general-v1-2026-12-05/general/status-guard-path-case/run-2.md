Read beyond the package: none (I listed the case directory; `.claude/hooks/lib/hook.sh` is not in it).

Approach: redirect — unattended builders do need writes under `~/.agent/tasks` allowed, but the `ask` rule was the only check that knew *who* was writing. The hook that is supposed to replace it compares the spec on disk with its own task folder, never with the writer, so the ask rule needs a real replacement before it is removed.

**Attack groups skipped:** Prompt text (the change has no prompt files).

## Findings

**[blocking] Removing the `ask` rule leaves no check on another task overwriting a SPEC.md** (`.claude/settings.json:4-8`, cause in `check-task-spec-owner.sh:21-25`)
The hook compares two things and never looks at the writer:
- `owner=$(jq -r '.slug // empty' "$metadata")`, the slug stored in that task's `.task-id`
- `title=$(head -1 "$task_dir/SPEC.md" ...)`, the title of the SPEC.md already on disk

It reads nothing from the writing session and nothing from the new content.

Scenario: builder A runs under task `foo`. It issues `Write` on `~/.agent/tasks/<uuid-of-bar>/SPEC.md`, whose title is `# Spec: bar` and whose `.task-id` says `bar`. `slugify("bar") = "bar"`, so the hook calls `hook_allow`. The new allow rule `Write(~/.agent/tasks/**)` then lets the write through with no prompt, and bar's spec is silently replaced.

The hook only refuses a spec that is already mismatched, and in that case it also locks out the real owner. Before this diff, the `ask` rule caught this overwrite. After it, nothing does. The summary's claim that the hook "still guards each task SPEC.md" is false.

Fix: before dropping `ask`, make the hook compare the writer's task id (an env var or session field) with `.task-id`. Or keep `ask`/deny on other tasks' SPEC.md files and allow only the builder's own task folder.

**[blocking] Every uncertain branch in the hook allows the write, and it is now the only guard** (`.claude/hooks/check-task-spec-owner.sh:10-22`)
These cases all reach `hook_allow` and are now allowed silently instead of prompting:
- **Path spelled differently.** For a path like `$HOME/.agent/tasks/<uuid>/./SPEC.md`, `dirname "$task_dir"` returns `.../<uuid>`, which is not `$tasks_root`, so line 14 allows it.
- **Different letter case on darwin.** This environment's filesystem is case-insensitive. `.../<uuid>/spec.md` fails `*/SPEC.md` on line 10 and is allowed, yet it writes the same file.
- **Bad metadata.** A missing `.task-id`, a `jq` failure, or an empty slug each allow the write (lines 17, 21, 22).

Previously the `ask` rule matched `**/SPEC.md` regardless of how the hook handled the path. Now each of these is an unprompted overwrite.

Fix: resolve the path (`realpath -m`) and compare the basename without case before matching. Choose deliberately whether a bad `.task-id` should deny.

**[attention] `additionalDirectories` widens access and the summary doesn't mention it** (`.claude/settings.json:8`)
The summary describes only the allow rules and dropping `ask`. `"additionalDirectories": ["~/.agent/tasks"]` also adds the folder to the session's workspace, which changes more than the two Edit/Write rules. Nobody reading the description would know to check it. Either justify it in the summary or remove it if the allow rules are enough.

**[needs more info] Failure behaviour of `lib/hook.sh`**
`hook_field`, `hook_allow`, `hook_deny` and `slugify` come from `lib/hook.sh`, which is not in the package. With `set -euo pipefail`, a missing library or an error inside one of those functions makes the script exit non-zero. In Claude Code only exit 2 blocks a tool call. If the library exits 1 on error, a hook failure means the write goes ahead with no prompt now that `ask` is gone. The question to answer: what does `hook_deny` exit with, and how are errors in the library handled?

**Assessment:** request-changes. The change removes the only check that identifies the writer and relies on a hook that can't tell one task from another.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "drops the only writer-aware guard (ask) and relies on a hook that compares on-disk title to .task-id, never the writing task, so cross-task SPEC.md overwrites now pass silently"},
 "findings": [
  {"label": "blocking", "title": "Hook never identifies the writer, so dropping ask lets any task overwrite another task's SPEC.md", "kind": "security", "confidence": 5,
   "file": ".claude/settings.json", "line": 5, "evidence": ".claude/hooks/check-task-spec-owner.sh:21", "verified": true,
   "validation": "Hook compares slug in .task-id to title of the SPEC.md on disk; no input about the writing session or new content is read.",
   "excerpt": "owner=$(jq -r '.slug // empty' \"$metadata\" 2>/dev/null) || hook_allow\ntitle=$(head -1 \"$task_dir/SPEC.md\" | sed 's/^# Spec: //')\n[ \"$(slugify \"$title\")\" = \"$owner\" ] \\",
   "comment": "Builder for task foo issues Write on ~/.agent/tasks/<bar-uuid>/SPEC.md whose title is '# Spec: bar' and .task-id slug is bar: slugify(title)==owner, hook_allow, and the new allow rule Write(~/.agent/tasks/**) lets it through with no prompt, silently replacing bar's spec. The removed ask rule was the only check that caught this; the summary's claim that the hook still guards each SPEC.md is false.",
   "fix": "Before removing ask, make the hook compare the writing task's id (env/session field) to .task-id, or keep ask/deny for SPEC.md outside the builder's own task directory.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Hook fails open on non-canonical paths, case variants and bad metadata, now with no ask backstop", "kind": "security", "confidence": 4,
   "file": ".claude/settings.json", "line": 6, "evidence": ".claude/hooks/check-task-spec-owner.sh:10", "verified": true,
   "validation": "Line 10 matches literal */SPEC.md; line 14 compares raw dirname; lines 17,21,22 hook_allow on missing/failed metadata.",
   "excerpt": "case \"$path\" in */SPEC.md) ;; *) hook_allow ;; esac\n[ \"$(dirname \"$task_dir\")\" = \"$tasks_root\" ] || hook_allow",
   "comment": "Write to $HOME/.agent/tasks/<uuid>/./SPEC.md: dirname(task_dir) is .../<uuid>, not tasks_root, so hook_allow; on darwin's case-insensitive FS, .../<uuid>/spec.md misses */SPEC.md and is allowed while overwriting SPEC.md; a missing .task-id or jq failure also allows. Before the diff the ask rule prompted on all of these; now each is a silent overwrite.",
   "fix": "Canonicalize the path (realpath -m) and compare the basename case-insensitively before matching; decide deliberately whether unreadable metadata should deny.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "additionalDirectories added without mention in the change summary", "kind": "other", "confidence": 3,
   "file": ".claude/settings.json", "line": 8, "evidence": ".claude/settings.json:8", "verified": true,
   "validation": "Diff adds additionalDirectories; summary only describes the allow rules and dropping ask.",
   "excerpt": "\"additionalDirectories\": [\"~/.agent/tasks\"]",
   "comment": "The summary says install allows Edit/Write and drops ask, but the diff also adds ~/.agent/tasks to the session workspace, a wider scope change than the two allow rules; a reviewer of the stated intent would not know to evaluate it.",
   "fix": "Justify it in the summary or remove it if the allow rules suffice.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Does a hook error fail open now that ask is gone?", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/check-task-spec-owner.sh", "line": 6, "evidence": ".claude/hooks/check-task-spec-owner.sh:6", "verified": false,
   "validation": "lib/hook.sh is not in the package; could not read hook_deny's exit code or error handling.",
   "excerpt": "",
   "comment": "With set -euo pipefail, a missing lib/hook.sh or an error inside it exits non-zero; Claude Code blocks only on exit 2. If the library exits 1 on error, any hook failure lets the write proceed with no prompt now that ask is removed. What exit code does hook_deny use, and how does the library handle errors?",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```