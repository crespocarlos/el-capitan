#!/usr/bin/env bash
# The shell guard: the `pre_shell` rule (contract.json). It reads the event once and normalises the command once
# (lib/hook.sh), then runs each rule below in its own subshell, cheapest first; the first objection denies, naming
# that rule's off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is skipped with one stderr line.
# Everywhere: too-complex (a command the parser cannot read); `owner-only`, `launchers`, `destructive-git`, `pr-draft`,
# `commit-format`, `source-edit` and the demoted `local-pr-ref` and `pr-repo` run before it, in `elcap hook`'s own process (`shell-guard-py`, which parses the command first and denies too-complex alike),
# and `credentials` after it (`shell-credentials-py`, which fails closed);
# a deny rule matches the command's prefix and misses `git -C <tree>`, the cwd and a write's target, which these parse.
# shellcheck disable=SC2329 # `rule` calls each `rule_*` function by a built name, and they call the helpers
set -uo pipefail
HOOK_NAME=shell
# shellcheck source=../lib/hook.sh
. "$(dirname "$0")/../lib/hook.sh"
hook_input
cmd=$(hook_field command)
[ -n "$cmd" ] || hook_allow
HOOK_SUBJECT=$cmd
# A rule's objection: its message on stdout, and the rule's subshell ends.
deny() {
  printf '%s\n' "$1"
  exit 0
}

# Run rule $1 in its own subshell unless its off switch is set ($2: the switch's suffix); deny on its objection.
# A rule that fails is skipped with one stderr line.
# A rule's own stderr is discarded; a line it means to show goes to fd 3. The substitution stands alone, not in an
# `||` list: bash 5.2 ignores `set -e` inside a substitution there, so errexit would hold on one platform only.
rule() {
  local out rc switch=EL_CAPITAN_GUARD_$2
  [ "${!switch:-}" != off ] || return 0
  out=$(set -e; "rule_${1//-/_}" 3>&2 2>/dev/null)
  rc=$?
  HOOK_NAME=$1
  [ -z "$out" ] || hook_deny "$out"
  [ "$rc" = 0 ] || printf '%s: rule %s failed (exit %s); skipped\n' shell "$1" "$rc" >&2
}

HOOK_NAME=too-complex
hook_segments "$cmd"
[ -z "$HOOK_UNPARSED" ] || hook_deny "Blocked: the guard could not parse this command $HOOK_UNPARSED."
hook_allow
