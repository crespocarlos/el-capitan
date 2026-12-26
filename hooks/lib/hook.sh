#!/usr/bin/env bash
# The one rule contract, shared by every hook rule script under `hooks/` (each listed in `contract.json`).
#
# A rule reads one normalised event on stdin, which `elcap hook` built from the harness's payload (`event`,
# `harness`, `deny_rules`, `cwd`, `session`, `tool`, `input`, ...), and answers on stdout in no harness's format; the
# harness's adapter encodes the answer. One mechanism per run, never both:
#   deny          one JSON object `{"deny": MESSAGE}` (hook_deny), exit 0.
#   no objection  exit 0 and nothing on stdout (hook_allow), so the harness's own permission flow decides.
#   context       plain text on stdout; a stop's request to go on is `{"followup": TEXT}`.
#   cannot judge  one line on stderr and no objection.
# A denial is logged to ~/.agent/state/guard.log: time, rule, harness and a hash of what was denied, never its text.
#
# Usage: set HOOK_NAME, source this file, then call hook_input, and finish with hook_deny MESSAGE or hook_allow.
# The shell guard's rules are Python (`harness/runtime/guard/`), not scripts.
# Compatible with bash 3.2 (macOS /bin/bash): no associative arrays, namerefs or mapfile.
# shellcheck shell=bash

hook_fail() {
  printf '%s: %s\n' "${HOOK_NAME:-hook}" "$1" >&2
  hook_allow
}

# The off switches, read from the hook's own environment (the harness's, never the command's):
# `EL_CAPITAN_GUARDS=off` turns every blocking hook into no objection, and
# `EL_CAPITAN_GUARD_<NAME>=off` (HOOK_NAME upper-cased, `-` as `_`) turns off that one.
hook_off() {
  local switch
  switch=EL_CAPITAN_GUARD_$(printf '%s' "${HOOK_NAME:-hook}" | tr 'a-z-' 'A-Z_')
  [ "${EL_CAPITAN_GUARDS:-}" = off ] || [ "${!switch:-}" = off ]
}

# Read the event once and split it in one parser call; no input at all counts as `{}`. HOOK_DENY_RULES is 1 only when
# the harness holds the demoted rules with deny rules of its own. HOOK_CWD is anchored to a directory that exists.
hook_input() {
  HOOK_INPUT=$(cat) || hook_fail "cannot read hook input"
  command -v jq >/dev/null 2>&1 || hook_fail "jq is not installed; cannot read hook input"
  [ -n "$HOOK_INPUT" ] || HOOK_INPUT='{}'
  local parsed
  parsed=$(printf '%s' "$HOOK_INPUT" | jq -er '[(.event // ""), (.harness // ""), (if .deny_rules == true then 1 else 0 end), (.cwd // "")] | @tsv' 2>/dev/null) \
    || hook_fail "hook input is not valid JSON"
  IFS=$'\t' read -r HOOK_EVENT HOOK_HARNESS HOOK_DENY_RULES HOOK_CWD <<<"$parsed"
  if [ -z "$HOOK_CWD" ] || [ ! -d "$HOOK_CWD" ]; then HOOK_CWD=$PWD; fi
}

# A denial names both off switches on its one line, so whoever is blocked learns them from it.
hook_deny() {
  local switch message
  switch=EL_CAPITAN_GUARD_$(printf '%s' "${HOOK_NAME:-hook}" | tr 'a-z-' 'A-Z_')
  if hook_off; then hook_allow; fi
  message="$1 (Off switch, set in the harness environment: $switch=off for this guard, EL_CAPITAN_GUARDS=off for all.)"
  { mkdir -p "$HOME/.agent/state" && printf '%s\t%s\t%s\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${HOOK_NAME:-hook}" \
    "${HOOK_HARNESS:-unknown}" "$(printf '%s' "${HOOK_SUBJECT:-}" | cksum | cut -d' ' -f1)" \
    >>"$HOME/.agent/state/guard.log"; } 2>/dev/null || true
  jq -cn --arg m "$message" '{deny: $m}' || hook_fail "cannot emit the denial"
  exit 0
}

hook_allow() {
  exit 0
}

# The directory of this file, where a rule finds its Python helper and data.
HOOK_LIB=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
