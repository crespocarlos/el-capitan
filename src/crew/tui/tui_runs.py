"""The runs ledger's standalone runs (`lib/runs.py`, no task) as Runs and its history (`h`) show them; pure. A run with
no end line is `running` while an agent of it is live or its directory moved within `WINDOW`. Past that it is
`stopped (no finish)` at once when the TUI sees its agents (a review whose persona transcripts named its directory),
else (a resolve, a review run in Cursor) `quiet <age>` up to `LOCK_STALE_SECONDS`, then stopped."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from crew.core.task.task_live import Live, Liveness, liveness, real
from crew.lib.clock import ago
from crew.lib.runs import Run

RUN_DONE = "done"  # WHAT of a run that wrote its end line
RUN_STOPPED = "stopped (no finish)"  # WHAT of one with no end line that is neither running nor quiet
RUN_KEPT = 24 * 3600  # seconds: an ended run quiet for longer leaves Runs for the history; an unfinished review's transcripts are watched this long
RUNS_SHOWN = 20  # at most this many standalone runs in the Runs tab


def run_state(run: Run, now: float, live: bool, seen: bool) -> str:
    """WHAT of a run: `done`, `running`, `quiet 20m` or `stopped (no finish)`; `live` when an agent of it runs, `seen`
    when the TUI has seen an agent of it at all, so no live one means none runs."""
    quiet = now - run.last_moved
    state = liveness(quiet)
    if run.outcome:
        return RUN_DONE
    if live or state is Liveness.RUNNING:
        return Liveness.RUNNING.value
    return f"{state.value} {ago(quiet)}" if state is Liveness.QUIET and not seen else RUN_STOPPED


def run_target(run: Run) -> str:
    """TARGET of a run: the recorded one, or its review directory's repository for one written from a cwd of HOME."""
    return Path(run.id).parent.name if run.target == Path.home().name else run.target


@dataclass(frozen=True)
class RunRow:
    """One standalone run as shown: its state, target, table key, cells (KIND, TARGET, WHAT, AGE, NOTE) and links."""

    run: Run
    state: str
    target: str
    key: str
    cells: tuple[str, ...]
    links: dict[str, str]

    @property
    def ended(self) -> bool:
        return self.state in (RUN_DONE, RUN_STOPPED)


def run_row(run: Run, now: float, live: dict[Path, list[Live]], linked: set[str]) -> RunRow:
    """A run's row; NOTE is its outcome and its own report, else its PR, which `links` carries too. `linked` holds the
    real paths of the review directories whose agents the TUI has seen."""
    repo, _, number = run.target.partition("#")
    pr, home = f"https://github.com/{repo}/pull/{number}" if number else "", str(Path.home())
    report = Path(run.report)
    own = report if report.is_absolute() and report.parent == Path(run.id) else None  # an older end line named a shared copy
    note = " · ".join(filter(None, [run.outcome, (str(own) if own else pr).replace(home, "~")]))
    links = {key: url for key, url in (("PR", pr), ("REPORT", own.as_uri() if own else "")) if url}
    seen = Path(run.id).is_absolute() and real(run.id) in linked
    state, target = run_state(run, now, bool(live.get(Path(run.id))), seen), run_target(run)
    return RunRow(run, state, target, f"run {run.id}", (f"{run.kind} {run.mode or 'pr'}", target, state, ago(now - run.started), note), links)


def standalone_rows(runs: list[Run], now: float, live: dict[Path, list[Live]], linked: set[str]) -> list[RunRow]:
    """Every run no task records, newest first."""
    return [run_row(run, now, live, linked) for run in reversed(runs) if not run.task]


def present(rows: list[RunRow], now: float) -> list[RunRow]:
    """What Runs lists: every unfinished run, and per kind and target only the newest ended one, when it moved within
    `RUN_KEPT`."""
    shown, ended = [], set()
    for row in rows:
        key = (row.run.kind, row.target)
        if row.ended and (key in ended or now - row.run.last_moved >= RUN_KEPT):
            continue
        if row.ended:
            ended.add(key)
        shown.append(row)
    return shown[:RUNS_SHOWN]
