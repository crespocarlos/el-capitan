"""One open question of a session: which call in the session's log asks it, which entry answers it, and which process
asked. The phone alert (`harness.runtime.alert`) and the saved questions (`harness.runtime.saved_questions`) share it."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "fish"})
PROCESS = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\S.*)$", re.M)  # one `ps` line: pid, parent pid, command
PATCHED = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.M)  # each file a Codex patch names
# The log entries that show a call was answered; a hook's own entry may name the call while the question is open.
ANSWERS = frozenset({"call-started", "declined-call", "user"})


def size(log: object) -> int:
    """How long the session's log is now, 0 when there is none."""
    try:
        return Path(log).stat().st_size if isinstance(log, str) and log else 0
    except OSError:
        return 0


def processes() -> str:
    """Every process: its pid, its parent's, its command."""
    return subprocess.run(["ps", "-Ao", "pid=,ppid=,command="], capture_output=True, text=True, check=False, timeout=5).stdout


def started(pid: int) -> str:
    """When the process `pid` started, as `ps` words it; empty when it is gone. A pid alone may be another's by now."""
    fixed = {**os.environ, "LC_ALL": "C", "TZ": "UTC"}  # the hook and a reader elsewhere must word one moment alike
    asked = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=5, env=fixed)
    return asked.stdout.strip()


def ancestors(pid: int, listing: str) -> list[tuple[int, str]]:
    """The process `pid` and those above it, nearest first, from a `processes` listing."""
    table = {int(own): (int(parent), command) for own, parent, command in PROCESS.findall(listing)}
    found: list[tuple[int, str]] = []
    while pid > 1 and pid in table:
        parent, command = table.pop(pid)
        found.append((pid, command))
        pid = parent
    return found


def session_pid(above: list[tuple[int, str]]) -> int:
    """The nearest process that is no shell: the harness that ran this hook, or 0."""
    return next((pid for pid, command in above if command.split()[0].lstrip("-").rsplit("/", 1)[-1] not in SHELLS), 0)


def hand_over(module: str, given: dict, env: Mapping[str, str], cwd: Path) -> None:
    """Start `module` with `given`, in its own session and with no inherited pipes, so the harness neither waits for it nor
    stops it with the hook."""
    process = subprocess.Popen(
        [sys.executable, "-m", module],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=dict(env),
        cwd=cwd,
        start_new_session=True,
        text=True,
    )
    if process.stdin:
        with process.stdin as pipe:  # on stdin, never in the arguments `ps` shows
            pipe.write(json.dumps(given))


def plain(text: str) -> str:
    """`text` without control characters, so a log or a command can neither move the cursor nor hide what it says."""
    return "".join(char for char in text if char == "\n" or char.isprintable())


def rows(text: bytes) -> list[dict]:
    """The whole JSON lines of a session log; a line still being written is left for the next read."""
    found = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            found.append(row)
    return found


def bare(text: str) -> str:
    """`text` without its quotes and backslashes, so a command compares equal however often it was escaped."""
    return re.sub(r"[\\\"']", "", text)


def open_call(log: list[dict], fields: dict, before: list[dict], exact_only: bool = False) -> str:
    """The id of the newest call that asks, or empty while the log has none: Claude Code's with this input; Codex's that
    holds this command, else its newest, unless `exact_only`. A call answered `before` the question opened is an earlier
    one."""
    command = bare(json.dumps(str(fields.get("command") or ""))[1:-1])
    exact, others = [], []
    for row in reversed(log):
        payload, said = row.get("payload"), row.get("message")
        if isinstance(payload, dict) and str(payload.get("type")).endswith("_call") and payload.get("call_id"):
            (exact if command and command in bare(json.dumps(payload)) else others).append(str(payload["call_id"]))
        content = said.get("content") if isinstance(said, dict) else None
        said_here = [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []
        exact.extend(str(item.get("id") or "") for item in said_here if item.get("type") == "tool_use" and item.get("input") == fields)
    return next((call for call in [*exact, *([] if exact_only else others)] if call and not any(answers(row, call) for row in before)), "")


def answers(row: dict, call: str) -> bool:
    """Whether this log entry shows that `call` was allowed, refused or finished."""
    payload = row.get("payload")
    if isinstance(payload, dict):
        return payload.get("call_id") == call and not str(payload.get("type")).endswith("_call")
    return row.get("type") in ANSWERS and call in json.dumps(row)
