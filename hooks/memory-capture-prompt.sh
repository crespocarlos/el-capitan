#!/usr/bin/env bash
# The `stop` rule: queue a memory-capture review for the turn that just ended; it drafts, never asks.
#
# The agent writes inbox drafts and asks nothing: the one approval question is the closing
# confirmation of `crew open pr`, and a subagent's question would never reach a human anyway.
# The `mem-inbox` verb lists the queued review; the next session start and `crew ls` show it.
#
# It stays silent while the session's task is IMPLEMENTING: a build turn ends many times and the review fits its end.
#
# The guard file is written only after the queue entry exists, so an interrupted run retries rather
# than marking itself prompted for a review nobody saw.
set -euo pipefail
HOOK_NAME=memory-capture-prompt
. "$(dirname "$0")/lib/hook.sh"
hook_input
INPUT="$HOOK_INPUT" python3 - <<'PY'
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

event = json.loads(os.environ["INPUT"])
session_id = hashlib.sha256(str(event.get("session") or "unknown").encode()).hexdigest()[:24]
root = Path(os.environ.get("CREW_MEMORY_DIR", Path.home() / ".agent" / "memory"))
events_path = root / ".sessions" / f"{session_id}.jsonl"
guard_path = root / ".sessions" / f"{session_id}.memory-prompted"
queue_path = root / ".sessions" / "review-queue.jsonl"


def finish(payload: dict) -> None:
    if payload:
        print(json.dumps(payload))
    raise SystemExit


def implementing(cwd: str) -> bool:
    """True when the session's checkout is a task's worktree (or its branch) and the task's status is IMPLEMENTING."""
    if not cwd:
        return False
    here = os.path.realpath(cwd)
    try:
        branch = subprocess.run(["git", "-C", here, "branch", "--show-current"], capture_output=True, text=True,
                                timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        branch = ""
    for record_path in (Path.home() / ".agent" / "tasks").glob("*/.task-id"):
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
            spec = (record_path.parent / "SPEC.md").read_text(encoding="utf-8")
        except (OSError, json.JSONDecodeError):
            continue
        tree = os.path.realpath(record.get("worktree") or "") if record.get("worktree") else ""
        mine = (tree and (here == tree or here.startswith(tree + os.sep))) or (branch and record.get("branch") == branch)
        if mine and re.search(r"^status:\s*IMPLEMENTING\b", spec, re.MULTILINE):
            return True
    return False


if guard_path.exists() or not events_path.exists() or implementing(str(event.get("cwd") or "")):
    finish({})
try:
    records = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
except (OSError, json.JSONDecodeError):
    finish({})

failure_count = sum(record.get("failure") for record in records)
substantive_actions = {"file-edit", "commit", "push", "pull-request"}
substantive_count = sum(record.get("action") in substantive_actions for record in records)
if failure_count < 2 and substantive_count == 0:
    finish({})

# Queue first: the entry is what a human sees, so it must exist before the guard suppresses a retry.
entry = json.dumps({"session": session_id, "failures": failure_count,
                    "substantive": substantive_count}) + "\n"
try:
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    with queue_path.open("a", encoding="utf-8") as handle:
        handle.write(entry)
except OSError:
    finish({})
guard_path.write_text("prompted\n", encoding="utf-8")

message = (
    "Memory capture check: this session had "
    + (f"{failure_count} repeated tool failure(s)" if failure_count >= 2
       else f"{substantive_count} substantive action(s)")
    + ". Review it for at most three durable, non-derivable lessons, then draft each with "
      "`crew_mem_write(draft=true)` (type, scope, title, body, evidence). Ask nothing about importing them: "
      "the closing confirmation of `crew open pr` and the next session start show the drafts. If "
      "nothing qualifies, reply `nothing to persist`."
)
finish({"followup": message})
PY
