#!/usr/bin/env bash
# The `pre_read` rule (contract.json), one process per Read, Grep, Glob or code-search MCP call, with its rule in `lib/pr_reads.py`:
#   pr-review-reads  a reviewer persona (not the probe) reading or searching the local checkout an open PR review
#                    recorded in ~/.agent/state/runs.jsonl. A PR review's evidence is its package and `head/`, the
#                    files at the PR head; the checkout holds another branch, so a claim read there is not the PR's.
#                    A persona whose own dispatch marker names a review in mode self, changes, spec or idea reads
#                    freely; an unknown dispatch or any other mode is judged as a PR review's.
# Any other agent, or no open PR review, passes before Python loads. A rule that fails is skipped with one stderr line.
set -euo pipefail
HOOK_NAME=pr-review-reads
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
agent=$(printf '%s' "$HOOK_INPUT" | jq -r '.agent_type // ""' 2>/dev/null) || hook_fail "cannot read agent_type from hook input"
case "$agent" in reviewer-*) ;; *) hook_allow ;; esac
ledger="$HOME/.agent/state/runs.jsonl"
[ -f "$ledger" ] || hook_allow
verdict=$(printf '%s' "$HOOK_INPUT" | python3 -I "$HOOK_LIB/pr_reads.py" "$ledger" 2>/dev/null) \
  || hook_fail "lib/pr_reads.py gave no verdict; skipped"
case "$verdict" in
  "deny "*)
    HOOK_SUBJECT=$agent
    hook_deny "${verdict#deny }" ;;
esac
hook_allow
