#!/usr/bin/env bash
# The skill gate (`skill-gate` on pre_shell and pre_tool, `skill-seen` on post_tool), with its rule in
# `lib/skill_gate.py` and its table in `lib/skill-gates.json`: the first posting `gh` call, gated tool call or matching
# edit of a session and agent whose skill was not loaded is denied once, naming the skill to load. A skill description
# only offers a skill; this is what makes the owner's voice and practices apply. A shell command naming no `gh` passes
# before Python loads. A rule that fails is skipped with one stderr line.
set -euo pipefail
HOOK_NAME=skill-gate  # one off switch for every event it serves: EL_CAPITAN_GUARD_SKILL_GATE=off
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
case "$HOOK_EVENT" in
  pre_shell) case "$HOOK_INPUT" in *gh*) ;; *) hook_allow ;; esac ;;
  post_tool) case "$HOOK_INPUT" in *Skill*|*SKILL.md*) ;; *) hook_allow ;; esac ;;
esac
skills="$HOME/.agent/skills"
[ -d "$skills" ] || hook_allow
verdict=$(printf '%s' "$HOOK_INPUT" | python3 -I "$HOOK_LIB/skill_gate.py" "$HOOK_LIB/skill-gates.json" "$skills" "$HOME/.agent/state/skill-gate" 2>/dev/null) \
  || hook_fail "lib/skill_gate.py gave no verdict; skipped"
case "$verdict" in
  "deny "*) hook_deny "${verdict#deny }" ;;
esac
hook_allow
