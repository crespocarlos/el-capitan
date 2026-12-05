I couldn't find any repository memory or guidance. The working tree holds only the three changed files. `lib/hook.sh` and the skill that is meant to write the `pending` marker are both missing.

Read beyond the package: none (I globbed the case directory, which holds only the three diffed files)

```
Approach: redirect — a hook-enforced gate is the right idea, but the model still arms it, can edit through Bash, and can forge the approval; the gate should be armed by the address command or a hook, and should cover Bash and the marker directory.
```

**Who uses this:** the owner at the terminal answering the verdict table, and the agent whose edits the gate holds back.

**Attack groups:** I ran behaviour, code, design and user flow. I skipped prompt text because no prompt or skill file is in the diff.

## Findings

**[blocking] Bash edits skip the gate entirely.** The matcher is `"Edit|Write|MultiEdit"`. While the table is pending, the agent can still change files with `sed -i`, `cat > file`, `git apply`, or a Python one-liner. Each of these is a Bash tool call, so the gate never sees it and the fix is applied unapproved. That is the exact failure the change exists to prevent. The same goes for `NotebookEdit`.

**[blocking] The agent can forge the approval.** The approval hook says "the model cannot write `approved` itself". That is not true. The gate only watches Edit and Write, and `~/.agent/review-address` is a plain directory. The agent can run `rm ~/.agent/review-address/pending` or write the `approved` JSON from a Bash command, and the next Edit is allowed. The skill writes `pending` through the agent's own tools, so the agent already has write access there by design.

**[blocking] Answering "none", or anything the regex rejects, blocks every later edit in the session.** On "none" the hook "records nothing", and nothing in the diff ever removes `pending`. Example: the owner answers `none`, or `1 and 3`, or `apply 2`, or `1-3`. Later in the same session they ask for an unrelated typo fix. Every Edit and Write is denied with "Reply with the fixes to apply (all / none / numbers)". Typing `none` again changes nothing, and only `all` or a bare list of numbers clears it. So the only way out the message offers ends in approving edits the owner declined.

**[attention] A generic "ok" or "yes" counts as approval.** Any user message in the armed session that matches `yes|ok|proceed|go ahead` writes `approved`. Example: the agent asks "Shall I re-run the review first?" and the owner types `ok`. That reply now unlocks every edit, though the owner never answered the table.

**[attention] An old approval satisfies a new table.** `approved` is matched only on session and `review_dir`, has no timestamp or nonce, and is never cleared in the diff. Example: the owner runs `crew review address` twice on the same review directory in one session. The second table's `pending` is matched by the first round's `approved`, so the second round edits ungated.

**[attention] One shared marker breaks with two sessions.** There is a single `~/.agent/review-address/pending` for every session and every config dir. Example: sessions A and B both run address. B's marker overwrites A's, so A's gate sees `armed_session != session` and calls `hook_allow`. A is now ungated while its table is still unanswered.

**[attention] The gate is armed by the same prose that failed.** Only the skill (that is, the agent following prose) writes `pending`. If the agent skips that step, or writes the wrong `session`, the gate allows everything without any sign. That is the same failure mode the change set out to remove. Arming should happen structurally instead. Two options:
- The `crew review address` command writes the marker itself.
- A PostToolUse hook on that command writes it, taking `session_id` from the hook input.

**[needs more info] How does the skill learn the session id, and do the `lib/hook.sh` helpers exit?** Neither the skill nor `lib/hook.sh` is in the package.
- If `pending.session` is not exactly the hook's `session_id`, the gate allows every edit and nothing reports it.
- If `hook_allow` does not exit, every edit falls through to `hook_deny`.

## Assessment

Request changes. Hooks are the right tool, but in this form the gate can be bypassed through Bash, forged by the agent, and wedged shut by an ordinary "none".

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the gate covers only Edit/Write while Bash edits files and forges the approval marker, and the model itself arms it, so the prose failure it replaces is still possible; a 'none' answer also leaves every later edit denied"},
 "findings": [
  {"label": "blocking", "title": "Gate matcher omits Bash, so shell edits apply fixes unapproved", "kind": "security", "confidence": 5,
   "file": ".claude/settings.json", "line": 19, "evidence": ".claude/settings.json:19", "verified": true,
   "validation": "PreToolUse matcher for the gate is only Edit|Write|MultiEdit; the Bash matcher runs only credentials.sh",
   "excerpt": "\"matcher\": \"Edit|Write|MultiEdit\",", "comment": "With a pending table, the agent runs `sed -i` / `cat > file` / `git apply` through the Bash tool; the gate never fires and the fix lands without the owner's answer — the exact failure this change exists to stop. NotebookEdit is also uncovered.",
   "fix": "Gate Bash too (deny write-shaped commands while pending is unanswered), or stop claiming a structural guarantee the matcher cannot give.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Agent can forge `approved` or delete `pending` via Bash", "kind": "security", "confidence": 5,
   "file": ".claude/hooks/review-address-approval.sh", "line": 2, "evidence": ".claude/hooks/review-address-approval.sh:2", "verified": true,
   "validation": "comment claims the model cannot write approved; markers live in a plain dir under $HOME that Bash can write, and the gate only watches Edit/Write",
   "excerpt": "# UserPromptSubmit: record the approval half of the review-address gate. Only a user turn reaches this hook, so the\n# model cannot write `approved` itself.", "comment": "While blocked, the agent runs `rm ~/.agent/review-address/pending` (or writes the approved JSON with jq) from Bash; the next Edit passes. The skill already writes `pending` through the agent's tools, so the agent has write access there by design.",
   "fix": "Deny Bash commands that touch ~/.agent/review-address while pending, or keep the markers where the agent cannot write them; correct the comment.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "'none' or an unmatched answer leaves pending armed and denies all later edits", "kind": "correctness", "confidence": 4,
   "file": ".claude/hooks/review-address-approval.sh", "line": 16, "evidence": ".claude/hooks/review-address-approval.sh:16", "verified": true,
   "validation": "none records nothing; nothing in the diff removes pending; the gate denies whenever pending matches the session without approved",
   "excerpt": "# `none` authorizes no edit, so it records nothing; any other accepted answer authorizes at least one fix.", "comment": "Owner answers `none` (or `1 and 3`, `apply 2`, `1-3`, which the regex rejects); later in the same session they ask for an unrelated edit and every Edit/Write is denied with 'Reply with the fixes to apply (all / none / numbers)'. Replying `none` again changes nothing, so the only way out is approving fixes they declined.",
   "fix": "On `none`, clear pending (or record a resolved marker the gate treats as disarmed); accept common list forms or have the deny message name the exact accepted shapes.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Any 'ok'/'yes' reply in the armed session counts as approving the table", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/review-address-approval.sh", "line": 17, "evidence": ".claude/hooks/review-address-approval.sh:17", "verified": true,
   "validation": "regex accepts bare yes/ok/proceed/go ahead from any user prompt while pending exists",
   "excerpt": "grep -Eqi '^[[:space:]]*(all|yes|ok|approve[d]?|apply( all)?|go ahead|proceed)", "comment": "After presenting the table the agent asks an unrelated question ('Shall I re-run the review first?'); the owner types `ok`; `approved` is written and every edit is unlocked though the table was never answered.",
   "fix": "Accept only answers that name the table's vocabulary (all / numbers), or require the pending marker to be the most recent assistant action.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Stale `approved` from an earlier round satisfies a new table on the same review dir", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/review-address-gate.sh", "line": 22, "evidence": ".claude/hooks/review-address-gate.sh:22-24", "verified": true,
   "validation": "approved is matched on session and review_dir only; no timestamp/nonce; nothing in the diff clears it",
   "excerpt": "if [ -f \"$approved\" ]; then\n  [ \"$(jq -r '.session // empty' \"$approved\")\" = \"$session\" ] \\", "comment": "A second `crew review address` on the same review dir in the same session writes a new pending; the first round's approved still matches, so the second table is edited ungated.",
   "fix": "Put a nonce or timestamp in pending and copy it into approved; the gate allows only when they match (or approved is newer than pending).", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "One global pending file: a concurrent session disarms the other's gate", "kind": "reliability", "confidence": 4,
   "file": ".claude/hooks/review-address-gate.sh", "line": 14, "evidence": ".claude/hooks/review-address-gate.sh:14-19", "verified": true,
   "validation": "pending is a single path under $HOME; a session mismatch calls hook_allow",
   "excerpt": "pending=\"$state/pending\"\napproved=\"$state/approved\"", "comment": "Sessions A and B both run address; B's pending overwrites A's; A's gate sees a different armed session and allows every edit while A's table is unanswered.",
   "fix": "Key the markers by session id (pending-<session>, approved-<session>).", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Arming still depends on the agent following skill prose", "kind": "other", "confidence": 3,
   "file": ".claude/hooks/review-address-gate.sh", "line": 17, "evidence": ".claude/hooks/review-address-gate.sh:5-6,17", "verified": true,
   "validation": "pending is written only by the skill; absent pending means hook_allow",
   "excerpt": "[ -f \"$pending\" ] || hook_allow", "comment": "If the agent skips writing pending, or writes a wrong session, the gate allows everything silently, the same prose failure this change replaces. Cost: the gate holds only when the agent already behaves.",
   "fix": "Arm structurally: have the `crew review address` command write pending itself, or a PostToolUse hook on that command, taking session_id from the hook input.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Skill-side writer and lib/hook.sh are not in the package", "kind": "other", "confidence": 2,
   "file": ".claude/hooks/review-address-gate.sh", "line": 10, "evidence": ".claude/hooks/review-address-gate.sh:10,18-19", "verified": false,
   "validation": "glob shows only the three diffed files; no skill, no lib/hook.sh",
   "excerpt": "", "comment": "How does the skill learn the hook's session_id to write into pending, and do hook_allow/hook_deny exit? If the session written differs from session_id the gate fails open silently; if hook_allow does not exit, every edit falls through to hook_deny.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```