"""One session log of any harness, read as it grows: the steps in it, where each worked, and what each used.

A reader (`claude_code`, `codex`, `cursor`) finds its harness's logs and turns their entries into `Step`s; `follow`
reads only the lines added since the last look. Nothing here joins sessions or guesses a state.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from lib.files import parse_stamp

ENOUGH = 40  # entries before a log that holds nothing known counts as an unknown format: a session opened and left has fewer


class Touch(NamedTuple):
    """One place a call worked in: a file or folder, whether the call changed something there, the branch when the call
    named it, and, for a worktree the call created, the checkout it was created from."""

    path: str
    changes: bool = False
    branch: str = ""
    base: str = ""


@dataclass(slots=True)
class Step:
    """One reply or call. `key` names the message its `usage` belongs to: a message that repeats counts once. `usage` has
    Claude's field names whatever the harness, and is None for a step that reports none; `model` is who used it."""

    at: float
    cwd: str
    branch: str = ""  # the branch the harness recorded, empty when it records none
    touches: tuple[Touch, ...] = ()
    key: str = ""
    usage: dict | None = None
    model: str = ""


@dataclass
class Log:
    path: Path
    harness: str
    session: str
    account: Path  # the harness's config folder this log is in
    agent: bool = False  # a subagent's log, whose `session` is its parent's
    steps: list[Step] = field(default_factory=list)
    title: str = ""
    cwd: str = ""
    branch: str = ""
    version: str = ""
    turn: str = ""  # `open`, `ended`, `failed` or `stopped`, for a harness whose log tells
    asks: str = ""  # a question the log itself holds open
    asked: float = 0.0
    changed: float = 0.0
    entries: int = 0
    known: int = 0  # entries of a type the reader knows
    replies: int = 0  # replies that should report their tokens
    counted: int = 0  # those that did
    before: dict = field(default_factory=dict)  # what the reader carries from one entry to the next
    offset: int = 0
    inode: int = 0

    def unknown(self) -> bool:
        """Whether this log holds entries but not the ones the reader expects, so its numbers would be wrong."""
        return (self.entries >= ENOUGH and not self.known) or (self.replies > 1 and not self.counted)


def fresh(log: Log) -> Log:
    return Log(log.path, log.harness, log.session, log.account, log.agent)


def follow(log: Log, take: Callable[[Log, dict], None], wanted: tuple[bytes, ...]) -> Log:
    """`log` with the lines added since the last look, or read again from the start when its file shrank or was replaced.
    Only a line that holds one of `wanted` is parsed; one still being written is left for the next look."""
    try:
        stat = log.path.stat()
        if stat.st_size < log.offset or (log.inode and stat.st_ino != log.inode):
            log = fresh(log)
        log.inode, log.changed = stat.st_ino, stat.st_mtime
        if stat.st_size == log.offset:
            return log
        with log.path.open("rb") as handle:
            handle.seek(log.offset)
            for line in handle:
                if not line.endswith(b"\n"):
                    break
                log.offset += len(line)
                log.entries += 1
                if any(mark in line for mark in wanted):
                    read_line(log, line, take)
    except OSError:
        pass  # removed or unreadable: what was read before stays
    return log


def read_line(log: Log, line: bytes, take: Callable[[Log, dict], None]) -> None:
    try:
        row = json.loads(line)
    except ValueError:
        return
    if isinstance(row, dict):
        take(log, row)


def recent(root: Path, patterns: tuple[str, ...], since: float) -> list[Path]:
    """The files under `root` that match and changed at or after `since` (epoch seconds)."""
    found = []
    for pattern in patterns:
        for path in root.glob(pattern):
            try:
                if path.stat().st_mtime >= since:
                    found.append(path)
            except OSError:
                continue
    return found


def moment(stamp: object) -> float:
    """An entry's timestamp as epoch seconds, 0 when it has none."""
    when = parse_stamp(stamp) if isinstance(stamp, str) else None
    return when.timestamp() if when else 0.0


def mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def blocks(message: object) -> list[dict]:
    """The content blocks of a message; none for a plain string."""
    content = mapping(message).get("content")
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
