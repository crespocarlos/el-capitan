"""The `phone-alert` rule (`contract.json`, `needs_you`): hands a session's question to a process of its own
(`harness.runtime.alert`), which messages the owner when it is still open a minute later. The rule only starts that
process: Codex shows its approval dialog once its hooks end. Off until `alerts` in ~/.agent/config.json names a
channel and the config folders whose sessions may alert; it never answers the question."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.config import load_config
from lib.runtime import RuntimePaths

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "fish"})
PROCESS = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\S.*)$", re.M)  # one `ps` line: pid, parent pid, command


def allowed(origin: object, folders: list[str]) -> bool:
    """Whether the session's file lies in a folder the owner listed; a session that names none never alerts. Its links are
    not followed: an account whose `projects` links into a listed one is still its own."""
    if not isinstance(origin, str) or not origin:
        return False
    place, *listed = (Path(os.path.abspath(Path(name).expanduser())) for name in (origin, *folders))  # noqa: PTH100 - resolve() follows links
    return any(place.is_relative_to(folder) or place.is_relative_to(folder.resolve()) for folder in listed)


def size(log: object) -> int:
    """How long the session's log is now, 0 when there is none."""
    try:
        return Path(log).stat().st_size if isinstance(log, str) and log else 0
    except OSError:
        return 0


def ancestors(pid: int, listing: str) -> list[tuple[int, str]]:
    """The process `pid` and those above it, nearest first, from `ps -Ao pid=,ppid=,command=`."""
    table = {int(own): (int(parent), command) for own, parent, command in PROCESS.findall(listing)}
    found: list[tuple[int, str]] = []
    while pid > 1 and pid in table:
        parent, command = table.pop(pid)
        found.append((pid, command))
        pid = parent
    return found


def has_channel(above: list[tuple[int, str]]) -> bool:
    """Whether the session runs a Claude Code channel, whose plugin sends its permission questions itself."""
    return any("--channels" in command.split() for _, command in above)


def session_pid(above: list[tuple[int, str]]) -> int:
    """The nearest process that is no shell: the harness that ran this hook, or 0."""
    return next((pid for pid, command in above if command.split()[0].lstrip("-").rsplit("/", 1)[-1] not in SHELLS), 0)


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    home = Path(env.get("HOME") or Path.home())
    alerts = load_config(RuntimePaths.default(home).agent)["alerts"]
    if not alerts["to"] or not allowed(event.get("origin"), alerts["from"]):
        return {}
    opened = size(event.get("log"))
    listing = subprocess.run(["ps", "-Ao", "pid=,ppid=,command="], capture_output=True, text=True, check=False, timeout=5).stdout
    above = ancestors(os.getppid(), listing)
    if has_channel(above):
        return {}
    given = json.dumps({"event": event, "to": alerts["to"], "pid": session_pid(above), "opened": opened})
    # Its own session and no inherited pipes, so the harness neither waits for it nor stops it with the hook.
    sender = subprocess.Popen(
        [sys.executable, "-m", "harness.runtime.alert"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=dict(env),
        cwd=home,
        start_new_session=True,
        text=True,
    )
    if sender.stdin:
        with sender.stdin as pipe:  # on stdin, never in the arguments `ps` shows
            pipe.write(given)
    return {}
