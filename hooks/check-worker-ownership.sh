#!/usr/bin/env bash
# Deny a dispatched builder's write to its task's SPEC.md, .task-id or REPORT* while the task record shows a running worker.
set -euo pipefail
HOOK_NAME=check-worker-ownership
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
verdict=$(printf '%s' "$HOOK_INPUT" | python3 -I "$HOOK_LIB/spec_guard.py" --worker "$HOME/.agent/tasks" 2>/dev/null) \
  || hook_fail "lib/spec_guard.py could not read the task record"
case "$verdict" in
  "deny "*)
    verdict=${verdict#deny }
    HOOK_NAME=${verdict%% *} HOOK_SUBJECT=$(hook_field file_path)
    hook_deny "${verdict#* }" ;;
esac
hook_allow
