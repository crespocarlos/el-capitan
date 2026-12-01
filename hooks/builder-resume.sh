#!/usr/bin/env bash
# The `pre_agent_message` rule (contract.json), one process per message that resumes a subagent, with its rule in
# `crew.core.task.task_builder_resume`, run on the venv's Python (python3 on PATH when there is no venv):
#   builder-resume  a message to a builder whose report was saved: a `builder_report` METRIC naming its id in any
#                   ~/.agent/tasks/*/PROGRESS.md (a final or a part report). Its context is a finished run's, so a fix
#                   round is a fresh `crew implement` with `tasks=`, never a resume.
# Any other target (a builder with no report, a reviewer, an unknown id) passes. The rule fails open: a missing tasks
# directory, a PROGRESS.md it cannot read, or no verdict from Python allows the message with one stderr line.
set -euo pipefail
HOOK_NAME=builder-resume
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
to=$(hook_field to)
case "$to" in "" | *[!A-Za-z0-9_-]*) hook_allow ;; esac  # agent ids are `a<hex>`; any other text names no builder run
tasks="$HOME/.agent/tasks"
[ -d "$tasks" ] || hook_fail "no tasks directory at $tasks; allowed"
py="$HOME/.agent/venv/bin/python"
[ -x "$py" ] || py=python3
verdict=$("$py" -I -m crew.core.task.task_builder_resume "$tasks" "$to" 2>/dev/null) \
  || hook_fail "crew.core.task.task_builder_resume gave no verdict; allowed"
case "$verdict" in
  deny)
    HOOK_SUBJECT=$to
    hook_deny "Builder $to already reported, so resuming it re-reads a finished run's context. Run \`crew implement\` with \`tasks=\` naming the tasks to redo; new fixes go through crew-address-review's task route (labelled \`T<n>:\` lines) first." ;;
  "unread "*) hook_fail "cannot read ${verdict#unread }; allowed" ;;
esac
hook_allow
