"""Progress as the dashboard draws it: the runs ledger's standalone runs (no task) as Runs and its history (`h`) show
them, each run's and implement stage's step `Progress`, and a spec's phases (`task_phases`) as bars, where `other`
counts what sits outside every phase. A run with no end line is `running` while an agent of it is live or its
directory moved within `WINDOW`; past that `stopped (no finish)` once its agents are seen, else `quiet <age>` up to
`LOCK_STALE_SECONDS`, then stopped. Pure; apart from `tui_views`, which would pass the 400-line cap."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from crew.core.review.review_records import Run
from crew.core.task.task_live import Live, Liveness, liveness
from crew.core.task.task_phases import CRITERIA, TASKS, Phase, counted
from crew.core.task.task_prepare import tasks
from crew.core.task.task_progress import Entry, metric
from crew.core.task.task_state import TaskState
from crew.lib.files import ago
from crew.lib.github import pr_url
from crew.lib.markdown import sections
from crew.tui.tui_github import Facts, pr_cell

RUN_DONE = "done"  # WHAT of a run that wrote its end line
RUN_STOPPED = "stopped (no finish)"  # WHAT of one with no end line that is neither running nor quiet
RUN_SETTLED_KEPT = 24 * 3600  # seconds: a settled run unmoved for longer leaves Runs for the history
RUN_WATCHED = 24 * 3600  # seconds: an unfinished review moved within this long has its persona transcripts read
RUNS_SHOWN = 20  # at most this many standalone runs in the Runs tab
STEP_NOUN = {"review": "lenses", "resolve": "threads"}  # what a run's ledgered steps are
PARENT_BAR, PHASE_BAR = 10, 5  # the bar widths of a task row's and a phase row's PROGRESS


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
    """TARGET of a run: a PR's `repo#pr`, a self review's checkout name, or its review directory's repository for one
    run from HOME."""
    if not Path(run.target).is_absolute():
        return run.target
    return Path(run.id).parent.name if Path(run.target) == Path.home() else Path(run.target).name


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
    pr, home = pr_url(repo, number) if number else "", str(Path.home())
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


def other(text: str, found: list[Phase]) -> tuple[int, int]:
    """Checked and total checkboxes outside every phase, so the phases and `other` sum to every checkbox."""
    done, total = counted(text)
    return done - sum(p.done for p in found), total - sum(p.total for p in found)


def split(text: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """Checked and total under `## Tasks`, then under `## Acceptance criteria`."""
    bodies = {part.heading.strip(): part.body for part in sections(text)}
    return counted(bodies.get(TASKS, "")), counted(bodies.get(CRITERIA, ""))


def bar(done: int, total: int, width: int) -> str:
    """`████░░`: full only when every item is checked."""
    filled = min(round(width * done / total), width - (done < total)) if total else 0
    return "█" * filled + "░" * (width - filled)


def parent_cell(done: int, total: int) -> str:
    """The task row's PROGRESS: `████████░░ 79%  126/160`, `-` for none."""
    if not total:
        return "-"
    percent = min(round(100 * done / total), 99 if done < total else 100)
    return f"{bar(done, total, PARENT_BAR)} {percent}%  {done}/{total}"


def phase_cell(done: int, total: int) -> str:
    """A phase row's PROGRESS: `███░░ 3/5`, `-` for none."""
    return f"{bar(done, total, PHASE_BAR)} {done}/{total}" if total else "-"


def phase_prs(r: TaskState, found: list[Phase], facts: Facts) -> list[list[str]]:
    """Each phase's PR per branch among the task's, matched by `headRefName` in the facts; "" for none known yet."""
    by_branch = {facts.prs[url]["head"]: url for url in r.prs if url in facts.prs}
    return [[by_branch.get(branch, "") for branch in phase.branches] for phase in found]


def phase_at(found: list[Phase], prs: list[list[str]], facts: Facts) -> int:
    """The 1-based phase in progress: the first not finished (with a PR known, every branch's PR merged; with none,
    every item checked); the last when every phase is."""
    for index, (phase, urls) in enumerate(zip(found, prs, strict=True)):
        known = [url for url in urls if url]
        merged = known and len(known) == len(urls) and all(facts.prs.get(url, {}).get("state") == "MERGED" for url in known)
        if not (merged or (not known and phase.total and phase.done == phase.total)):
            return index + 1
    return len(found)


def pr_summary(r: TaskState, found: list[Phase], facts: Facts) -> str:
    """A task row's PR cell: `phase k/n` for a spec with phases, the one PR's cell, `N PRs`, or `-`."""
    if found:
        return f"phase {phase_at(found, phase_prs(r, found, facts), facts)}/{len(found)}"
    return pr_cell(r.prs[0], facts) if len(r.prs) == 1 else f"{len(r.prs)} PRs" if r.prs else "-"


def row_progress(r: TaskState, found: list[Phase], cells: dict[str, str]) -> str:
    """A task's PROGRESS: with phases (`found`) the bar over tasks and criteria, the sum of its phase rows and `other`;
    else the `crew ls` cell."""
    return parent_cell(r.done, r.done + r.open) if found else cells["PROGRESS"]
