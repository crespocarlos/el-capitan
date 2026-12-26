#!/usr/bin/env bash
# The skill gate (`skill-gate` on pre_shell and pre_tool, `skill-seen` on post_tool, `skill-reset` on session_start),
# with its rule in `lib/skill_gate.py` and its table in `lib/skill-gates.json`: a posting `gh` call, gated tool call or
# matching edit of a session and agent whose skill was not loaded is denied, naming the skill to load, up to four times per
# skill; then it passes as a logged skip. A compaction clears the loaded skills. A skill description only offers a
# skill; this is what makes the owner's voice and practices apply. The code-search lookup works the same way
# (`lookup-gate` on pre_read too): an explorer's first shell command or text search waits for a code-index call.
# A shell command naming no `gh`, and a read, pass before Python loads unless an explorer makes them: the agent types
# below are `LOOKUP_AGENTS` in lib/skill_gate.py, kept in step. A rule that fails is skipped with one stderr line.
set -euo pipefail
HOOK_NAME=skill-gate  # one off switch for every event it serves: EL_CAPITAN_GUARD_SKILL_GATE=off
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
case "$HOOK_EVENT" in
  pre_shell) case "$HOOK_INPUT" in *gh*|*'"Explore"'*|*'"reviewer-explorer"'*) ;; *) hook_allow ;; esac ;;
  pre_read) case "$HOOK_INPUT" in *'"Explore"'*|*'"reviewer-explorer"'*) ;; *) hook_allow ;; esac ;;
  post_tool) case "$HOOK_INPUT" in *Skill*|*SKILL.md*|*'"mcp__'*) ;; *) hook_allow ;; esac ;;
  session_start) case "$HOOK_INPUT" in *'"source": "compact"'*|*'"source":"compact"'*) ;; *) hook_allow ;; esac ;;
esac
skills="$HOME/.agent/skills"
[ -d "$skills" ] || hook_allow
verdict=$(printf '%s' "$HOOK_INPUT" | python3 -I "$HOOK_LIB/skill_gate.py" "$HOOK_LIB/skill-gates.json" "$skills" "$HOME/.agent/state/skill-gate" 2>/dev/null) \
  || hook_fail "lib/skill_gate.py gave no verdict; skipped"
case "$verdict" in
  "deny "*) hook_deny "${verdict#deny }" ;;
esac
hook_allow
