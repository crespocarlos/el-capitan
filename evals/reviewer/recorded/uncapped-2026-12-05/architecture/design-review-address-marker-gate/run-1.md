Read beyond the package: none. The working directory holds only the three changed files. `lib/hook.sh` and the `crew review address` skill are not in it.

**Approach: endorse.** I would build it this way: a structural gate split between a hook on the user's turn and a hook before each tool call. Prose already failed to hold the gate, and only a user turn should be able to grant approval. The problems are in how the markers are scoped, how long they live, and how much of the edit surface the gate covers.

**Alternatives considered:**
- **Don't build it; tighten the skill's prose.** This misses the stated need: prose already failed to stop edits before approval.
- **Use the harness's own approval step (plan mode / ExitPlanMode).** Its best case is that Claude Code itself enforces "no edits until approved," with no files to manage. It loses here because that approval is yes or no, while the owner answers with a subset ("1, 3"). Whether a model can enter plan mode by itself is unverified (I could not check the docs). And it ties the skill to one harness just as much as this change does.
- **Same design, with per-session marker paths and a hook that arms the gate.** The skill would run a marker command through Bash, and a PreToolUse hook, which already receives `session_id`, would write `pending`. This is the better version of what was built, not a different design. It fixes several findings below.

**Likely next changes and their cost:**
- **Supporting Cursor.** This needs a second pair of hooks in Cursor's own hook config, which uses different event names. The marker format would then have three readers.
- **Clearing markers when address finishes.** No component owns this today, so it lands in the skill's prose, which is the layer that already failed.
- **Running two reviews at once.** This needs the paths re-keyed, because both files sit at one fixed path today.

Keying the paths by session now makes the third change free and the second simpler.

## Findings

**[needs more info] Who writes `pending`, and where does it get `session_id`?** (`.claude/hooks/review-address-gate.sh:18-19`)
- The hooks read `.session` and `.review_dir` from `pending`. Nothing in the diff writes that file: the skill is not changed in this package.
- Hooks get `session_id` in their input, but whether a skill's Bash step can see it depends on the harness and is unverified.
- **Stakes:** if the skill is not updated, or writes the wrong or an empty session, `armed_session != session` holds and the gate allows every edit. The change would silently do nothing, which is the failure it was written to fix.
- Two fixes would remove the question: ship the skill's change with these hooks, or have a hook write `pending`, since a hook sees `session_id`.

**[attention] One shared marker path for every session.** (`review-address-gate.sh:13-15`)
- `pending` and `approved` sit at one fixed path for all sessions.
- **Scenario:** session A shows its table and writes `pending` for A. Session B, in another worktree, runs address and overwrites `pending` with B's session. A's next Edit reads B's session, takes `hook_allow`, and goes through before the owner answered A's table.
- **Fix:** use `$state/$session/{pending,approved}`.

**[attention] Answering `none` blocks every edit for the rest of the session.** (`review-address-approval.sh:16`)
- `none` writes nothing, and nothing in the change ever deletes `pending`.
- **Scenario:** the owner answers `none` and moves on to unrelated work in the same session. From then on, every Edit, Write and MultiEdit is refused with "Reply with the fixes to apply."
- No component owns clearing the markers.

**[attention] An old approval satisfies a new table for the same review directory.** (`review-address-gate.sh:22-25`)
- Nothing removes `approved` when a new `pending` is written.
- **Scenario:** the owner answers `all` and the fixes land. Later in the same session, the review is re-run into the same directory and address shows a new table. The old `approved` still matches on session and directory, so edits go through before the owner has answered.
- **Fix:** delete `approved` when the gate is armed, or bind both markers to a nonce stored in `pending`.

**[attention] Bash is outside the gate, and that contradicts the approval hook's own claim.** (`settings.json:19`)
- The gate matches only `Edit|Write|MultiEdit`.
- During the pending window, the model can still edit files with `sed -i` or a heredoc through Bash.
- It can also run `echo '{"session":…}' > ~/.agent/review-address/approved` through Bash. That breaks the header claim "the model cannot write `approved` itself."
- **Fix:** add a Bash matcher that denies writes under `~/.agent/review-address`, plus the obvious in-place edits; or change the comment to say what the gate actually covers.

**[attention] The gate exists only under Claude Code.** (`settings.json:25`)
- The hooks are registered only in the Claude settings template. The shared practices say these skills also run in Cursor.
- **Scenario:** under Cursor, the skill writes `pending` and nothing reads it, so prose is the only gate there, which is the failure this change exists to fix.
- **Fix:** register the same scripts in Cursor's hook config, or state in the skill that the gate holds only under Claude Code.

Assessment: **comment.** The design is the right one, but the code that writes `pending` is not in the package, so I cannot tell whether the gate ever arms.

```crew-reply
{"assessment": {"word": "comment", "clause": "the gate design is right, but the pending writer (skill change and its source of session_id) is not in the package, so whether the gate ever arms cannot be judged"},
 "findings": [
  {"label": "needs more info", "title": "No producer of the pending marker in the change; unclear how the skill obtains session_id", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/review-address-gate.sh", "line": 18, "evidence": ".claude/hooks/review-address-gate.sh:18-19", "verified": true,
   "validation": "gate reads .session/.review_dir from pending and allows on mismatch; no file in the diff writes pending", "excerpt": "armed_session=$(jq -r '.session // empty' \"$pending\" 2>/dev/null || true)\n[ -n \"$session\" ] && [ \"$armed_session\" = \"$session\" ] || hook_allow",
   "comment": "The hooks define and parse the pending format ({session, review_dir}), but no skill change in this diff writes it, and a skill step may not have the hook's session_id. If the skill is unchanged or writes a wrong/empty session, every edit takes hook_allow and the gate is silently inert. Where is the writer, and what is its source for session_id?", "fix": "Ship the skill change with the hooks, or let a hook (which receives session_id) write pending when the skill runs a marker command.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Markers are one global path shared by all sessions", "kind": "reliability", "confidence": 4,
   "file": ".claude/hooks/review-address-gate.sh", "line": 14, "evidence": ".claude/hooks/review-address-gate.sh:13-15", "verified": true,
   "validation": "state=\"$HOME/.agent/review-address\"; pending=\"$state/pending\" with no session in the path", "excerpt": "state=\"$HOME/.agent/review-address\"\npending=\"$state/pending\"\napproved=\"$state/approved\"",
   "comment": "Session A shows its verdict table (pending=A). Session B, in another worktree, runs address and overwrites pending with B. A's next Edit sees armed_session=B != A, takes hook_allow, and lands before the owner answered A's table.", "fix": "Key both markers by session: $state/$session/pending and $state/$session/approved, in both hooks and the skill.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Answering `none` leaves pending armed and blocks all edits for the rest of the session", "kind": "reliability", "confidence": 4,
   "file": ".claude/hooks/review-address-approval.sh", "line": 16, "evidence": ".claude/hooks/review-address-approval.sh:16-20", "verified": true,
   "validation": "`none` writes nothing; no code in either hook removes pending", "excerpt": "# `none` authorizes no edit, so it records nothing; any other accepted answer authorizes at least one fix.",
   "comment": "The owner answers `none` and continues with unrelated work in the same session. pending stays, approved never appears, so every Edit/Write/MultiEdit for the rest of the session is denied with 'Reply with the fixes to apply'.", "fix": "On `none`, remove pending (or write a resolved marker), and give one component ownership of clearing markers when address finishes.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A stale approved marker satisfies a new verdict table for the same review dir", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/review-address-gate.sh", "line": 22, "evidence": ".claude/hooks/review-address-gate.sh:22-25", "verified": true,
   "validation": "allow condition is only session and review_dir equality; nothing invalidates approved when pending is rewritten", "excerpt": "if [ -f \"$approved\" ]; then\n  [ \"$(jq -r '.session // empty' \"$approved\")\" = \"$session\" ] \\\n    && [ \"$(jq -r '.review_dir // empty' \"$approved\")\" = \"$armed_review\" ] && hook_allow",
   "comment": "The owner approves `all` and the fixes land. Later in the session the review is re-run into the same directory and address presents a new table and rewrites pending. The old approved still matches session and review_dir, so edits proceed before the owner answers the new table.", "fix": "Delete approved when pending is written, or store a nonce in pending that approved must echo.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Gate does not cover Bash, so edits and a self-written approval bypass it", "kind": "correctness", "confidence": 4,
   "file": ".claude/settings.json", "line": 19, "evidence": ".claude/settings.json:19; .claude/hooks/review-address-approval.sh:2", "verified": true,
   "validation": "matcher is Edit|Write|MultiEdit only; approval hook comment claims the model cannot write approved", "excerpt": "\"matcher\": \"Edit|Write|MultiEdit\",",
   "comment": "With pending armed, the model can still edit files with `sed -i` or a heredoc through Bash, or write ~/.agent/review-address/approved through Bash. The gate then allows everything, contrary to the hook's claim that only a user turn can approve.", "fix": "Add a Bash PreToolUse check that denies writes under ~/.agent/review-address while pending is armed (and the obvious in-place edits), or narrow the claim in the comments.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Gate is registered only for Claude Code; the skill also runs under Cursor", "kind": "other", "confidence": 3,
   "file": ".claude/settings.json", "line": 25, "evidence": ".claude/settings.json:10-32", "verified": true,
   "validation": "hooks are registered only in the Claude settings template; no Cursor hook config in the change", "excerpt": "\"UserPromptSubmit\": [",
   "comment": "Under Cursor the skill writes pending but no hook reads it, so prose remains the only gate there, which is the failure this change was made to fix.", "fix": "Register the same scripts in Cursor's hook config (its own event names), or state in the skill that the structural gate holds only under Claude Code.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```