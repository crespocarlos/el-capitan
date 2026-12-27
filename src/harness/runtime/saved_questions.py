"""Open questions saved for `elcap watch`: one file per question in ~/.agent/state/questions (folder 0700, files 0600).

The `open-question` rule starts this module as a process of its own. It masks the text, saves it at once, then waits up
to a minute for the session's log to name the call that asks, since only that call's entry shows the answer. Whoever
reads the folder decides what is closed and deletes it: no hook fires for most answers, nor for a session that crashed.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from harness.runtime.alert import SETTLE, asks
from harness.runtime.questions import answers, open_call, plain, rows, started
from lib.files import atomic_write, read_json_object
from lib.runtime import RuntimePaths

NAMING = 60.0  # seconds the log has to name the call: Claude Code can write it many seconds late
TAIL = 2_000_000  # bytes of the log before the question that are searched for the call
KEPT = 14 * 86400.0  # seconds after which a question whose process is unknown is dropped
TURN_ENDS = frozenset({"task_complete", "turn_aborted", "user_message"})  # the Codex entries that follow an answered question


@dataclass
class Saved:
    """One question. `pid` is 0 when its process is unknown; `born` is when that process started, since a pid is reused.
    `call` is empty until the log names the call; `opened` is the log's size when the question opened."""

    harness: str
    session: str
    cwd: str
    text: str
    asked: float
    pid: int
    born: str
    log: str
    opened: int
    call: str = ""


def tail(log: str, start: int, end: int | None = None) -> list[dict]:
    """The log's entries from byte `start` to `end` (the log's own by default); none when it cannot be read."""
    start = max(0, start)
    try:
        with Path(log).open("rb") as handle:
            handle.seek(start)
            return rows(handle.read(-1 if end is None else max(0, end - start)))
    except OSError:
        return []


def moved_on(row: dict) -> bool:
    """Whether this entry shows that the session went on without naming the call: a turn that ended, or a new message."""
    payload, said = row.get("payload"), row.get("message")
    if isinstance(payload, dict):
        return payload.get("type") in TURN_ENDS
    content = said.get("content") if isinstance(said, dict) else None
    typed = isinstance(content, str) or (isinstance(content, list) and any(isinstance(item, dict) and item.get("type") == "text" for item in content))
    return row.get("type") == "user" and typed


def closed(saved: Saved, now: float) -> bool:
    """Answered, or asked by a process that is gone."""
    if saved.pid and started(saved.pid) != saved.born:
        return True
    if not saved.pid and now - saved.asked > KEPT:
        return True
    after = tail(saved.log, saved.opened)
    return any(answers(row, saved.call) if saved.call else moved_on(row) for row in after)


def write(path: Path, saved: Saved) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    atomic_write(path, json.dumps(asdict(saved)))  # its temporary file, and so the file, is 0600


def read(path: Path) -> Saved | None:
    """The question in `path`; None when the file is not one, or another reader has just deleted it."""
    try:
        given = read_json_object(path)
        return Saved(**{field.name: given[field.name] for field in fields(Saved)})
    except (ValueError, KeyError):
        return None


def still_open(folder: Path, now: float) -> list[Saved]:
    """Every open question, longest wait first; the files of closed ones are deleted."""
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        saved = read(path)
        if saved is None or closed(saved, now):
            path.unlink(missing_ok=True)
        else:
            found.append(saved)
    return sorted(found, key=lambda saved: saved.asked)


def follow(given: dict, folder: Path, sleep: Callable[[float], None] = time.sleep) -> None:
    """Save the question `given` by the rule, then name its call once the log does."""
    event, pid, opened = given["event"], given.get("pid") or 0, given.get("opened") or 0
    text = {name: str(event.get(name) or "") for name in ("harness", "session", "cwd", "log")}
    saved = Saved(**text, text=plain(asks(event)), asked=given["asked"], pid=pid, born=given.get("born") or "", opened=opened)
    path = folder / f"{uuid.uuid4().hex}.json"
    write(path, saved)
    before = tail(saved.log, opened - TAIL, opened)
    waited = 0.0
    while waited < NAMING and path.exists():
        # Until the log has settled, its newest call may be a parallel one that runs, whose end would close this question.
        if call := open_call(tail(saved.log, opened - TAIL), event.get("input") or {}, before, exact_only=waited < SETTLE):
            saved.call = call
            if path.exists():  # a reader may have closed it meanwhile
                write(path, saved)
            break
        sleep(1.0)
        waited += 1.0
    still_open(folder, time.time())  # keeps the folder small when nobody runs the list


def main() -> int:
    os.umask(0o077)
    follow(json.loads(sys.stdin.read()), RuntimePaths.default().questions)
    return 0


if __name__ == "__main__":
    sys.exit(main())
