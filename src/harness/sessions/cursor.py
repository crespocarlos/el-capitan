"""Cursor's sessions: its transcripts, which hold the calls and how each turn ended. They hold no tokens and no time, and
neither they nor its hooks say that an approval waits."""

from __future__ import annotations

from pathlib import Path

from harness.sessions.log import Log, Step, Touch, blocks, follow, mapping, recent
from harness.sessions.touches import full, of_command

NAME = "cursor"
PATTERNS = ("projects/*/agent-transcripts/*/*.jsonl", "projects/*/agent-transcripts/*/subagents/*.jsonl")
WANTED = (b'"role"', b'"turn_ended"')
CHANGING = frozenset({"Write", "StrReplace", "Delete", "EditNotebook"})
QUERY = ("<user_query>", "</user_query>")
TITLE = 60  # characters of the first request that name a session


def logs(home: Path, since: float) -> list[Log]:
    folder, found = home / ".cursor", []
    for path in recent(folder, PATTERNS, since):
        agent = path.parent.name == "subagents"
        found.append(Log(path, NAME, path.parent.parent.name if agent else path.stem, folder, agent))
    return found


def take(log: Log, row: dict) -> None:
    if row.get("type") == "turn_ended":
        log.known += 1
        log.turn = "failed" if row.get("status") == "error" else "ended"
        return
    role = row.get("role")
    if role not in ("user", "assistant"):
        return
    log.known += 1
    log.turn = "open"
    if role == "user":
        log.title = log.title or request(row)
        return
    touches: list[Touch] = []
    for block in blocks(row.get("message")):
        if block.get("type") != "tool_use":
            continue
        given = mapping(block.get("input"))
        folder = full(str(given.get("working_directory") or ""), log.cwd) if given.get("working_directory") else log.cwd
        if folder != log.cwd:
            touches.append(Touch(folder))
        if path := given.get("path") or given.get("target_notebook"):
            touches.append(Touch(full(str(path), folder), block.get("name") in CHANGING))
        if command := given.get("command"):
            touches += of_command(str(command), folder)
    if touches:
        log.steps.append(Step(0.0, log.cwd, "", tuple(touches)))


def request(row: dict) -> str:
    """The first line the user typed, without what Cursor puts around it."""
    text = "\n".join(str(block.get("text") or "") for block in blocks(row.get("message")))
    if QUERY[0] in text:
        text = text.split(QUERY[0], 1)[1].split(QUERY[1], 1)[0]
    return next((line.strip()[:TITLE] for line in text.splitlines() if line.strip()), "")


def read(log: Log) -> Log:
    return follow(log, take, WANTED)


def resume(log: Log, home: Path) -> str:
    return "open it in Cursor"
