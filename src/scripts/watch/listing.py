"""The plain list `elcap watch --once` prints, and the words both it and the screen use for a task."""

from __future__ import annotations

from collections import Counter

from scripts.watch.focus import DONE, group, grouped, says
from scripts.watch.snapshot import DAYS, Cost, Need, Row, Snapshot, ago, title

HEADS: tuple[str, ...] = ("TASK", "STATE", "PR", "COST", "LAST")
NAME = 0  # the one column that is cut to fit
NARROWEST = 16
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


def cells(row: Row, now: float) -> tuple[str, ...]:
    """One task's columns, as `HEADS`."""
    return (row.name, says(row), row.pull, money(row.cost), ago(now - row.last))


def hidden(snapshot: Snapshot) -> int:
    return sum(group(row, snapshot.at) == DONE for row in snapshot.rows)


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
    lines += ["", f"Tasks  {share(snapshot)}" if snapshot.rows else "Tasks", *task_lines(snapshot, width, everything)]
    if snapshot.notes:
        lines += ["", "Not seen here", *(f"  {note}" for note in snapshot.notes)]
    return "\n".join(lines)


def task_lines(snapshot: Snapshot, width: int, everything: bool) -> list[str]:
    if not snapshot.rows:
        return [f"  no session of the last {DAYS} days worked on a branch"]
    groups = [(name, [cells(row, snapshot.at) for row in rows]) for name, rows in grouped(snapshot.rows, snapshot.at, everything)]
    table = [HEADS, *(line for _, held in groups for line in held)]
    sizes = [max(len(line[index]) for line in table) for index in range(len(HEADS))]
    sizes[NAME] = max(NARROWEST, min(sizes[NAME], width - sum(sizes[1:]) - 2 * len(HEADS) - 2))

    def laid_out(line: tuple[str, ...]) -> str:
        return ("    " + "  ".join(cut(cell, size).ljust(size) for cell, size in zip(line, sizes, strict=True))).rstrip()

    lines = [laid_out(HEADS)] if groups else ["  nothing ongoing"]
    for name, held in groups:
        lines += [f"  {name}", *(laid_out(line) for line in held)]
    if not everything and (left := hidden(snapshot)):
        lines.append(f"  and {left} finished or idle: elcap watch --all")
    return lines
