"""The `phone-alert` rule (`contract.json`, `needs_you`): hands a session's question to a process of its own
(`harness.runtime.alert`), which messages the owner when it is still open a minute later. The rule only starts that
process: Codex shows its approval dialog once its hooks end. Off until `alerts` in ~/.agent/config.json names a
channel and the config folders whose sessions may alert; it never answers the question."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.config import load_config
from harness.runtime.questions import ancestors, hand_over, processes, session_pid, size
from lib.runtime import RuntimePaths


def allowed(origin: object, folders: list[str]) -> bool:
    """Whether the session's file lies in a folder the owner listed; a session that names none never alerts. Its links are
    not followed: an account whose `projects` links into a listed one is still its own."""
    if not isinstance(origin, str) or not origin:
        return False
    place, *listed = (Path(os.path.abspath(Path(name).expanduser())) for name in (origin, *folders))  # noqa: PTH100 - resolve() follows links
    return any(place.is_relative_to(folder) or place.is_relative_to(folder.resolve()) for folder in listed)


def has_channel(above: list[tuple[int, str]]) -> bool:
    """Whether the session runs a Claude Code channel, whose plugin sends its permission questions itself."""
    return any("--channels" in command.split() for _, command in above)


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    home = Path(env.get("HOME") or Path.home())
    alerts = load_config(RuntimePaths.default(home).agent)["alerts"]
    if not alerts["to"] or not allowed(event.get("origin"), alerts["from"]):
        return {}
    opened = size(event.get("log"))
    above = ancestors(os.getppid(), processes())
    if has_channel(above):
        return {}
    hand_over("harness.runtime.alert", {"event": event, "to": alerts["to"], "pid": session_pid(above), "opened": opened}, env, home)
    return {}
