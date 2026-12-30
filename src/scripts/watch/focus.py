"""Which tasks are ongoing, and whose move each one is. Worked out anew at every look: nobody pins or closes a task."""

from __future__ import annotations

from harness.sessions.claude_code import ASKED
from scripts.watch.snapshot import MOVED_ON, Row

YOURS, RUNNING, OPEN, DONE = "Your move", "Running", "Open", "Finished or idle"
RECENT = 3 * 86400.0  # seconds a task without an open pull request stays ongoing after its last work
# The first one any of the sessions is in names the task.
STATES = ("needs you", "working", "quiet", "turn failed", ASKED, "turn ended", "stopped", "not available", "closed", MOVED_ON)
TO_LOOK_AT = frozenset({"quiet", "turn failed", ASKED})  # nothing goes on there until its user does something
TO_ACT_ON = frozenset({"changes requested", "approved"})  # what a pull request waits for its author with


def state_of(row: Row) -> str:
    found = list(row.states.values())
    return next((state for state in STATES if state in found), found[0] if found else "")


def group(row: Row, now: float) -> str:
    """An agent at work makes a task ongoing whatever its pull request says; else a finished or old one is not."""
    state, pull = state_of(row), row.pull.partition(" ")[2]
    if state in ("needs you", "working"):
        return YOURS if state == "needs you" else RUNNING
    if row.pending or pull in ("merged", "closed") or (not pull and (row.deleted or now - row.last > RECENT)):
        return DONE
    return YOURS if state in TO_LOOK_AT or pull in TO_ACT_ON or row.findings else OPEN


def grouped(rows: list[Row], now: float, everything: bool = False) -> list[tuple[str, list[Row]]]:
    """The groups that have tasks, in the order to look at them. Each keeps the order of `rows`, after those an agent waits in."""
    found: dict[str, list[Row]] = {name: [] for name in (YOURS, RUNNING, OPEN, DONE)}
    for row in rows:
        found[group(row, now)].append(row)
    found[YOURS].sort(key=lambda row: state_of(row) != "needs you")
    return [(name, held) for name, held in found.items() if held and (everything or name != DONE)]


def says(row: Row) -> str:
    """The task's state, or when nothing more urgent waits, how many review findings wait for a decision, else how many
    files changed since the last review."""
    state = state_of(row)
    if state in TO_LOOK_AT or state in ("needs you", "working"):
        return state
    if row.findings:
        return counted(len(row.findings), "open finding")
    return f"{counted(row.unreviewed, 'file')} unreviewed" if row.unreviewed else state


def counted(number: int, thing: str) -> str:
    return f"{number} {thing}{'s' if number != 1 else ''}"
