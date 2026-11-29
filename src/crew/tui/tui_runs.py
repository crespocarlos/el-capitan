"""The runs ledger's standalone runs (`lib/runs.py`, no task) as Runs and its history (`h`) show them. A run with no
end line is `running` while an agent of it is live or its directory moved within `WINDOW`. Past that it is `stopped (no
finish)` at once when its agents are seen (a review holding a Claude Code persona's provenance record), else (a resolve,
a review run in Cursor) `quiet <age>` up to `LOCK_STALE_SECONDS`, then stopped. Each run's and implement stage's step
`Progress` is here too. Own module: `tui_views` would pass the 400-line cap, and `tui_model` would form an import cycle."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from crew.core.task.task_live import Live, Liveness, liveness
from crew.core.task.task_prepare import tasks
from crew.core.task.task_progress import Entry, metric
from crew.lib.clock import ago
from crew.lib.runs import Run

RUN_DONE = "done"  # WHAT of a run that wrote its end line
RUN_STOPPED = "stopped (no finish)"  # WHAT of one with no end line that is neither running nor quiet
RUN_SETTLED_KEPT = 24 * 3600  # seconds: a settled run unmoved for longer leaves Runs for the history
RUN_WATCHED = 24 * 3600  # seconds: an unfinished review moved within this long has its persona transcripts read
RUNS_SHOWN = 20  # at most this many standalone runs in the Runs tab
STEP_NOUN = {"review": "lenses", "resolve": "threads"}  # what a run's ledgered steps are


@dataclass(frozen=True)
class Progress:
    """A run's or a stage's steps, what they are (`noun`), and the ones done."""

    noun: str
    steps: tuple[str, ...]
    completed: frozenset[str]

    def text(self) -> str:
        """`lenses 3/4`; "" with no steps."""
        return f"{self.noun} {sum(step in self.completed for step in self.steps)}/{len(self.steps)}" if self.steps else ""

    def lines(self) -> list[str]:
        """The detail pane's list: each step with its state, `done` or `open`."""
        return [f"{'done' if step in self.completed else 'open'}  {step}" for step in self.steps]


def run_progress(run: Run) -> Progress:
    """A run's ledgered steps; while a review runs, a lens whose `<persona>.out.md` is saved counts as done, and
    `review_finish`'s ledgered `completed` is the final word once it ends."""
    completed = set(run.completed)
    if run.kind == "review" and not run.outcome and Path(run.id).is_absolute():
        completed |= {step for step in run.steps if (Path(run.id) / f"{step}.out.md").is_file()}
    return Progress(STEP_NOUN.get(run.kind, "steps"), run.steps, frozenset(completed))


def spec_progress(spec: str, entries: list[Entry]) -> Progress:
    """An implement stage's tasks from SPEC.md's ticks: the ids its last `implement_start` recorded, else the whole
    spec, labelled `spec tasks`."""
    listed = tasks(spec)[0]
    started = [given for event, given in map(metric, entries) if event == "implement_start"]
    covered = tuple(filter(None, started[-1].get("tasks", "").split(","))) if started else ()
    done = frozenset(ident for ident, ticked, _ in listed if ticked)
    return Progress("tasks", covered, done) if covered else Progress("spec tasks", tuple(ident for ident, _, _ in listed), done)


def run_state(run: Run, now: float, live: bool, seen: bool) -> str:
    """WHAT of a run: `done`, `running`, `quiet 20m` or `stopped (no finish)`; `live` when an agent of it runs, `seen`
    when its agents can be seen at all, so no live one means none runs."""
    quiet = now - run.last_moved
    state = liveness(quiet)
    if run.outcome:
        return RUN_DONE
    if live or state is Liveness.RUNNING:
        return Liveness.RUNNING.value
    return f"{state.value} {ago(quiet)}" if state is Liveness.QUIET and not seen else RUN_STOPPED


def agents_seen(run: Run) -> bool:
    """Whether the run's review directory holds a persona's provenance record from Claude Code, whose transcripts the
    TUI reads; read from disk, so `--once`, a restarted TUI and a long-open one agree."""
    if not Path(run.id).is_absolute():
        return False
    for path in Path(run.id).glob("*.provenance.json"):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("harness") == "claude-code":
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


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
    def settled(self) -> bool:
        return self.state in (RUN_DONE, RUN_STOPPED)


def run_row(run: Run, now: float, live: dict[Path, list[Live]]) -> RunRow:
    """A run's row; NOTE is its outcome and its own report, else its PR, which `links` carries too."""
    repo, _, number = run.target.partition("#")
    pr, home = f"https://github.com/{repo}/pull/{number}" if number else "", str(Path.home())
    report = Path(run.report)
    own = report if report.is_absolute() and report.parent == Path(run.id) else None  # an older end line named a shared copy
    note = " · ".join(filter(None, [run.outcome, (str(own) if own else pr).replace(home, "~")]))
    links = {key: url for key, url in (("PR", pr), ("REPORT", own.as_uri() if own else "")) if url}
    state, target = run_state(run, now, bool(live.get(Path(run.id))), not run.outcome and agents_seen(run)), run_target(run)
    what = " · ".join(filter(None, [state, run_progress(run).text()]))
    return RunRow(run, state, target, f"run {run.id}", (f"{run.kind} {run.mode or 'pr'}", target, what, ago(now - run.started), note), links)


def standalone_rows(runs: list[Run], now: float, live: dict[Path, list[Live]]) -> list[RunRow]:
    """Every run no task records, newest first."""
    return [run_row(run, now, live) for run in reversed(runs) if not run.task]


def present(rows: list[RunRow], now: float) -> list[RunRow]:
    """What Runs lists: every running or quiet run, and per kind and target the newest done one, plus a newer stopped
    one; a settled run only while it moved within `RUN_SETTLED_KEPT`."""
    shown, done, stopped = [], set(), set()
    for row in rows:  # newest first, so a stopped run met before its key's done one is newer
        key = (row.run.kind, row.target)
        if row.settled:
            if now - row.run.last_moved >= RUN_SETTLED_KEPT or key in done or (not row.run.outcome and key in stopped):
                continue
            (done if row.run.outcome else stopped).add(key)
        shown.append(row)
    return shown[:RUNS_SHOWN]
