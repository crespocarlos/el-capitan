#!/usr/bin/env bash
# The `memory-session` rule (`session_start`): the five memory units of this repository with the best track record, as
# context, because agents told to call `crew_mem_recall` mostly do not (16% of recorded sessions). The listing is
# `crew-mem.py context --mode session`; the agent reads one unit in full with `crew_mem_read`. Never blocks: a missing
# install, an empty store, a failed listing or a compaction (the context survives it) prints nothing.
set -uo pipefail
HOOK_NAME=memory-session
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
case "$HOOK_INPUT" in *'"source": "compact"'* | *'"source":"compact"'*) hook_allow ;; esac
tool="$HOME/.agent/bin/crew-mem.py"
[ -x "$tool" ] || hook_allow
list=$(cd "$HOOK_CWD" && "$tool" context --mode session --limit 5 --max-chars 700 2>/dev/null) || hook_allow
case "$list" in "" | "memory: no relevant entries") hook_allow ;; esac
printf 'Memory of this repository, best record first. Read one with crew_mem_read; recall more with crew_mem_recall.\n%s\n' "$list"
