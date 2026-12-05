#!/usr/bin/env python3
"""The rule of `skill-gate.sh`: one normalised event on stdin.

Usage: python3 -I skill_gate.py <skill-gates.json> <skills dir> <state dir>. Prints `deny <message>` or nothing.

A skill's description cannot make a model load it: the harness only offers it. So the calls that need one are gated.
`pre_shell` and `pre_tool` judge a shell command, an edit or a tool call against `skill-gates.json`; the first
matching call of a session and agent whose skill was not loaded is denied once, naming the skills to load, and the
deny records them as asked (the retry passes, so a harness without a skill tool cannot loop). `post_tool` records a
skill the agent loaded itself: a Skill tool call, or a shell or read call naming its SKILL.md. A skill missing from
the skills dir, an event without a session, or an edit outside the cwd is never gated. State is one small file per
session and agent; files older than `KEEP_DAYS` are removed when one is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

KEEP_DAYS = 3
EDIT_FIELDS = ("file_path", "path", "notebook_path")


def state_file(state: Path, event: dict) -> Path | None:
    session = str(event.get("session") or "")
    if not session:
        return None
    agent = re.sub(r"[^\w.-]", "_", str(event.get("agent_id") or "main"))[:64]
    return state / f"{hashlib.sha256(session.encode()).hexdigest()[:24]}-{agent}.txt"


def loaded(path: Path | None) -> set[str]:
    try:
        return set(path.read_text(encoding="utf-8").split()) if path else set()
    except OSError:
        return set()


def remember(path: Path, names: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text("".join(f"{name}\n" for name in sorted(loaded(path) | names)), encoding="utf-8")
    temporary.replace(path)
    cutoff = time.time() - KEEP_DAYS * 86400
    for old in path.parent.glob("*.txt"):
        prune(old, cutoff)


def prune(path: Path, cutoff: float) -> None:
    """Remove a state file last written before `cutoff`; one another process already removed is no error."""
    try:
        if path.stat().st_mtime < cutoff:
            path.unlink()
    except OSError:
        return


def edited(event: dict) -> str:
    """The edited path relative to the cwd; "" for none, or for one outside the cwd."""
    fields = event.get("input") or {}
    raw = next((str(fields[key]) for key in EDIT_FIELDS if fields.get(key)), "")
    cwd = str(event.get("cwd") or "")
    if not raw or not cwd:
        return ""
    target = Path(raw) if Path(raw).is_absolute() else Path(cwd) / raw
    try:
        return Path(os.path.normpath(target)).relative_to(os.path.normpath(cwd)).as_posix()
    except ValueError:
        return ""


def wanted(event: dict, gates: dict, installed: set[str]) -> list[str]:
    """The installed skills this call needs, in table order."""
    command = str((event.get("input") or {}).get("command") or "")
    tool, path, cwd = str(event.get("tool") or ""), edited(event), str(event.get("cwd") or "")
    found = []
    for name, gate in gates.items():
        if name not in installed or ("repo" in gate and not re.search(gate["repo"], cwd)):
            continue
        if event.get("event") == "pre_shell":
            hit = "shell" in gate and command and re.search(gate["shell"], command)
        else:
            hit = ("tool" in gate and re.search(gate["tool"], tool)) or ("edit" in gate and path and re.search(gate["edit"], path))
        if hit:
            found.append(name)
    return found


def seen(event: dict, gates: dict) -> set[str]:
    """The gated skills a finished call loaded: the Skill tool's `skill`, or a SKILL.md path in a command or read."""
    fields = event.get("input") or {}
    if str(event.get("tool") or "") == "Skill":
        named = str(fields.get("skill") or fields.get("name") or "").rsplit(":", 1)[-1]
        return {named} & set(gates)
    text = " ".join(str(fields.get(key) or "") for key in ("command", *EDIT_FIELDS))
    return {name for name in gates if f"skills/{name}/SKILL.md" in text}


def main(argv: list[str]) -> int:
    gates = json.loads(Path(argv[1]).read_text(encoding="utf-8"))["skills"]
    skills, state = Path(argv[2]), Path(argv[3])
    event = json.loads(sys.stdin.read() or "{}")
    path = state_file(state, event)
    if path is None:
        return 0
    if event.get("event") == "post_tool":
        if found := seen(event, gates):
            remember(path, found)
        return 0
    installed = {name for name in gates if (skills / name / "SKILL.md").is_file()}
    missing = [name for name in wanted(event, gates, installed) if name not in loaded(path)]
    if not missing:
        return 0
    remember(path, set(missing))
    names = ", ".join(f"`{name}`" for name in missing)
    files = ", ".join(str(skills / name / "SKILL.md") for name in missing)
    print(
        f"deny Load the {names} skill{'s' * (len(missing) > 1)} first (the Skill tool, or read {files}), then redo this "
        "call following it. Asked once per session and agent: the retry is not blocked."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
