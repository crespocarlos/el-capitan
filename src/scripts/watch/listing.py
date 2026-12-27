"""The plain list `elcap watch --once` prints, and the words both it and the screen use for a task."""

from __future__ import annotations

from collections import Counter

from harness.sessions.claude_code import ASKED
from scripts.watch.snapshot import DAYS, MOVED_ON, Cost, Need, Row, Snapshot, ago, title

HEADS: tuple[str, ...] = ("TASK", "SESSIONS", "STATE", "PR", "REVIEW", "WRITTEN", "READ", "COST", "LAST")
NAME = 0  # the one column that is cut to fit
NARROWEST = 16
SHORT = {"claude-code": "claude", "codex": "codex", "cursor": "cursor"}
# The first one any of the sessions is in names the task.
STATES = ("needs you", "working", "quiet", "turn failed", ASKED, "turn ended", "stopped", "not available", "closed", MOVED_ON)
SHOWN = 20
CENT, THOUSAND, MILLION = 0.01, 1_000, 1_000_000


def count(number: int) -> str:
    if number >= MILLION:
        return f"{number / MILLION:.1f}M"
    return f"{number // THOUSAND}k" if number >= THOUSAND else str(number)


def read_of(tokens: Counter[str]) -> int:
    """Everything the model was given: new input, and what was written to and read from the cache."""
    return tokens.total() - tokens["output"]


def written_and_read(tokens: Counter[str], measured: bool = True) -> tuple[str, str]:
    return (count(tokens["output"]), count(read_of(tokens))) if measured else ("n/a", "n/a")


def money(cost: Cost) -> str:
    """`$12.30`; with a `+` when some of the tokens have no known price, and `n/a` when none has."""
    if cost.missing and not cost.dollars:
        return "n/a"
    shown = "<$0.01" if 0 < cost.dollars < CENT else f"${cost.dollars:,.0f}" if cost.dollars >= THOUSAND else f"${cost.dollars:.2f}"
    return f"{shown}+" if cost.missing else shown


def state_of(row: Row) -> str:
    found = list(row.states.values())
    return next((state for state in STATES if state in found), found[0] if found else "")


def cells(row: Row, now: float) -> tuple[str, ...]:
    """One task's columns, as `HEADS`. Only Cursor sessions means no tokens, which is not the same as zero."""
    harnesses = Counter(SHORT.get(share.log.harness, share.log.harness) for share in row.shares)
    sessions = " ".join(f"{name} {number}" for name, number in harnesses.items())
    measured = set(harnesses) != {"cursor"}
    review = f"{len(row.findings)} undecided" if row.findings else ""
    used = written_and_read(row.main + row.agents, measured)
    return (row.name, sessions, state_of(row), row.pull, review, *used, money(row.cost), ago(now - row.last))


def cut(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def caveats(need: Need) -> list[str]:
    """What to know before acting on this one."""
    approval = need.harness == "codex" and need.text.startswith("wants")
    return ["(or it was approved and still runs: Codex logs that only at the end)"] if approval else []


def need_lines(need: Need, now: float, width: int) -> list[str]:
    first, *rest = need.text.split("\n")
    head = f"  {ago(now - need.since):>4}  {title(need.harness)} in {need.where} {first}"
    return [cut(line, width) for line in (head, *(f"        {line}" for line in (*rest, *caveats(need))))]


def share(snapshot: Snapshot) -> str:
    total = snapshot.total["output"]
    part = 100 * snapshot.unassigned["output"] / total if total else 0
    return f"{DAYS} days: {money(snapshot.cost)} at API prices, {count(total)} tokens written, {part:.0f}% of them not assigned to a task"


def render(snapshot: Snapshot, width: int, everything: bool = False) -> str:
    lines = ["Needs you"]
    lines += [line for need in snapshot.needs for line in need_lines(need, snapshot.at, width)] or ["  nothing that can be seen from here"]
    shown = snapshot.rows if everything else snapshot.rows[:SHOWN]
    table = [HEADS, *(cells(row, snapshot.at) for row in shown)]
    sizes = [max(len(line[index]) for line in table) for index in range(len(HEADS))]
    sizes[NAME] = max(NARROWEST, min(sizes[NAME], width - sum(sizes[1:]) - 2 * len(HEADS)))
    lines += ["", f"Tasks  {share(snapshot)}" if snapshot.rows else "Tasks"]
    if snapshot.rows:
        lines += [("  " + "  ".join(cut(cell, size).ljust(size) for cell, size in zip(line, sizes, strict=True))).rstrip() for line in table]
        if len(snapshot.rows) > len(shown):
            lines.append(f"  and {len(snapshot.rows) - len(shown)} older ones: elcap watch --all")
    else:
        lines.append(f"  no session of the last {DAYS} days worked on a branch")
    if snapshot.notes:
        lines += ["", "Not seen here", *(f"  {note}" for note in snapshot.notes)]
    return "\n".join(lines)
