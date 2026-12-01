"""The TUI's tabs as plain rows, from data already read (`Snapshot`); pure. `ongoing`: every open task, the "needs
you" ones first, each expandable (`expanded`) into its spec's phases or its PRs; `summary`: every task with its issue
and PRs, newest first; `runs`: stages, locks, live agents and the present standalone runs; `history`: every
standalone run; `cost`: `crew report`. Rows are keyed by task, child rows by `<task>::<n>`; `details` fills the detail
pane. `moves` are the `crew-task.py` calls a row's state allows, which the status dialog offers (the CLI checks each)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from crew.core.review.review_records import Run
from crew.core.task.ls_data import stale
from crew.core.task.ls_report import cursor_sessions
from crew.core.task.ls_report import render as render_report
from crew.core.task.task_artifacts import criteria
from crew.core.task.task_cost import count_text, session_text, usage_text
from crew.core.task.task_gates import CLOSABLE
from crew.core.task.task_live import Live, real, running_stage
from crew.core.task.task_lock import LOCK_STALE_SECONDS, Lock
from crew.core.task.task_phases import Phase, phases
from crew.core.task.task_progress import BLOCKED, blocked_reason, sum_usage, task_usage_totals
from crew.core.task.task_report import CLOSED_OUTSIDE, held_from, number_cell, ordered_rows, task_cells
from crew.core.task.task_state import TaskState, closed_outside, head, name, recorded_state, state_note, tampered
from crew.core.task.vocabulary import TaskStatus
from crew.lib.files import ago
from crew_tui.tui_github import Facts, issue_cell, pr_cell
from crew_tui.tui_runs import other, phase_cell, phase_prs, pr_summary, present, row_progress, run_progress, run_target, spec_progress, split, standalone_rows

VIEWS = ("ongoing", "summary", "runs", "history", "cost")  # the views `--once` prints, in order
TABS = {"ongoing": "1 Ongoing", "summary": "2 Tasks · PRs · Issues", "runs": "3 Runs"}
LINKED = ("ISSUE", "PR", "REPORT")  # the URLs a row carries: `o` opens the PR else the report, `O` the issue, `y` the PR
NEEDS_YOU = "! "  # before the STATE of a BLOCKED or TAMPERED task, pinned first in Ongoing
CLOSED_MARK, OPEN_MARK, CHILD = "▸ ", "▾ ", "  └ "  # a row with children, collapsed and expanded; a child's TASK
CREW_TASK = (sys.executable, "-m", "crew.scripts.crew_task")  # what ~/.agent/bin/crew-task.py runs
# The default `--pr-url` note of the close move (`mark-done --force`): shipped work for IMPLEMENTING, else stale.
SHIPPED_NOTE, STALE_NOTE = "none (committed to main)", "closed: stale"


@dataclass(frozen=True)
class Move:
    """One `crew-task.py` call the status dialog offers: `key` picks it, the task goes from `source` to `target`; a call
    that takes free text has its prompt (`ask`) and default, the text last. With `why` it is unavailable, and says why."""

    key: str
    label: str
    source: str
    target: str
    args: tuple[str, ...] = ()
    ask: str = ""
    default: str = ""
    why: str = ""

    def title(self) -> str:
        return f"{self.source} → {self.target} [{self.key}] {self.label}" + (f" (unavailable: {self.why})" if self.why else "")

    def argv(self, text: str = "") -> list[str]:
        return [*CREW_TASK, *self.args, *([text] if self.ask else [])]


def moves(state: str, task: Path, prs: list[str], branch: str = "", problem: str = "") -> list[Move]:
    """The calls `crew-task.py` accepts from `state`: its gate (start on the spec's `branch:`, mark done with the newest
    PR), then `blocked` with a reason for any task not DONE, and close as done (`mark-done --force` with a note) for a
    state the CLI closes (`CLOSABLE`); an IMPLEMENTING task's note is its newest PR, so a task whose gate refuses (open
    owner checks) still closes with it recorded. A gate the task cannot pass yet (with no `branch`, the frontmatter's
    `problem` when it has one), and close for a state the CLI does not close, come back unavailable with the reason."""
    t = str(task)
    found = []
    if state == TaskStatus.DRAFTING:
        found.append(Move("a", "Approve", state, TaskStatus.APPROVED, ("mark-approved", t)))
    elif state == TaskStatus.APPROVED:
        unset = f"SPEC.md's frontmatter is invalid: {problem}" if problem else "SPEC.md names no `branch:`"
        why = "" if branch else f"{unset}; run crew-task.py mark-implementing <TASK_DIR> from its checkout"
        start = ("mark-implementing", t, "--branch", branch)
        found.append(Move("i", f"Start on {branch}" if branch else "Start", state, TaskStatus.IMPLEMENTING, start, why=why))
    elif state == TaskStatus.IMPLEMENTING:
        pr = prs[-1] if prs else ""
        found.append(
            Move(
                "d",
                f"Mark done with PR {number_cell(pr)}" if pr else "Mark done with its PR",
                state,
                TaskStatus.DONE,
                ("mark-done", t, "--pr-url", pr),
                why="" if pr else "no PR recorded",
            )
        )
    if state == TaskStatus.DONE:
        return found
    found.append(Move("b", "Block, with a reason", state, BLOCKED, ("blocked", t), ask="reason"))
    note = (prs[-1] if prs else SHIPPED_NOTE) if state == TaskStatus.IMPLEMENTING else STALE_NOTE
    why = "" if state in CLOSABLE else f"crew-task.py does not close {state or 'an unset status'}"
    found.append(Move("c", "Close as done (--force), with a note", state, TaskStatus.DONE, ("mark-done", t, "--force", "--pr-url"), "note", note, why))
    return found


def restore_moves(r: TaskState) -> list[Move]:
    """The only calls a TAMPERED task takes (every gate refuses it): write the recorded status back, or keep the
    spec's with a note."""
    t = str(r.task)
    return [
        Move("r", "Restore the recorded status", "TAMPERED", recorded_state(r), ("restore-status", t)),
        Move("k", "Keep the spec's status (--accept), with a note", "TAMPERED", head(r) or "?", ("restore-status", t, "--accept"), ask="note"),
    ]


def task_moves(r: TaskState) -> list[Move]:
    """A row's moves: `restore_moves` for a TAMPERED task, else `moves` on its spec's cached `branch` and `problem`."""
    return restore_moves(r) if tampered(r) else moves(head(r), r.task, r.prs, r.spec.branch, r.spec.problem)


@dataclass(frozen=True)
class Child:
    """A row under a task: one phase of its spec (or `other`) or one of its PRs, with the newest of its PRs (what a
    click on PR or `o` opens) and its REPO cell's branches (what a click on REPO copies, all of them)."""

    key: str
    cells: tuple[str, ...]
    newest_pr: str = ""
    branches: str = ""


@dataclass
class View:
    """One screen: a title, a table header and rows of plain cells, note lines under the table, and per row its key
    (the task dir, the worker or the run), the URL behind each linked cell (`{"ISSUE": url, "PR": url}`), the text a
    click on a cell copies (`{"REPO": branches}`, one entry per row as for `links`) and its moves; `children` per task key (shown by `expanded`), `details`
    per task key (the detail pane), `count` for the tab."""

    title: str
    header: tuple[str, ...]
    rows: list[tuple[str, ...]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    links: list[dict[str, str]] = field(default_factory=list)
    moves: list[list[Move]] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    copies: list[dict[str, str]] = field(default_factory=list)
    children: dict[str, list[Child]] = field(default_factory=dict)
    details: dict[str, list[str]] = field(default_factory=dict)
    count: int = 0


def live_text(agents: list[Live]) -> str:
    """The LIVE cell: the running agents' new tokens so far, `92k`, or `2 · 180k` for two; `-` for none."""
    total = count_text(sum(agent.new for agent in agents))
    return "-" if not agents else total if len(agents) == 1 else f"{len(agents)} · {total}"


@dataclass(frozen=True)
class Snapshot:
    """What every view reads: each task's PROGRESS entries, the worker locks, the moment, the running agents per task
    (`task_live`), the GitHub facts and the runs ledger (`review_records.read_runs`)."""

    entries: dict[Path, list]
    locks: list[Lock]
    now: float
    live: dict[Path, list[Live]] = field(default_factory=dict)
    facts: Facts = field(default_factory=Facts)
    runs: list[Run] = field(default_factory=list)


def short_repo(rows: list[TaskState]) -> Callable[[TaskState], str]:
    """REPO without the owner every row shares, so TASK keeps the width."""
    owners = {r.repo.split("/", 1)[0] for r in rows if "/" in r.repo}
    shared = len(owners) == 1 and all("/" in r.repo for r in rows if r.repo)
    return lambda r: (r.repo.split("/", 1)[1] if shared and "/" in r.repo else r.repo) or "-"


def pr_children(r: TaskState, found: list[Phase], facts: Facts, header: tuple[str, ...]) -> list[Child]:
    """One child per phase (`found`, the spec's) plus `other` for the items outside every phase, else per PR when
    there are several: TASK names it, REPO its branches, PR its PRs' cells, PROGRESS a phase's tasks and criteria."""
    items: list[tuple[str, list[str], list[str], str]] = []  # label, branches, known PR URLs, progress
    if found:
        for p, urls in zip(found, phase_prs(r, found, facts), strict=True):
            items.append((p.name, p.branches, [url for url in urls if url], phase_cell(p.done, p.total)))
        done, total = other(r.text, found)
        items += [("other", [], [], phase_cell(done, total))] if total else []
    elif len(r.prs) > 1:
        items = [
            (facts.prs.get(url, {}).get("title") or number_cell(url), [facts.prs[url]["head"]] if url in facts.prs else [], [url], "")
            for url in reversed(r.prs)
        ]
    children = []
    for index, (label, branches, urls, progress) in enumerate(items):
        prs, repo = "  ".join(pr_cell(url, facts) for url in urls) or "-", ", ".join(branches)
        cells = {"TASK": CHILD + label, "REPO": repo or "-", "PR": prs, "PRS": prs, "PROGRESS": progress}
        row = tuple(cells.get(column, "") for column in header)
        children.append(Child(f"{r.task}::{index}", row, max(urls, key=r.prs.index, default=""), repo))
    return children


def wanted(r: TaskState, words: tuple[str, ...]) -> bool:
    """True when every filter word is in the task's name, repository, state, or issue and PR numbers."""
    text = " ".join([name(r), r.repo, head(r), number_cell(r.issue), *map(number_cell, r.prs)]).lower()
    return all(word in text for word in words)


def row_links(r: TaskState) -> dict[str, str]:
    """The task row's issue and newest PR, for `o`, `O` and `y`."""
    return {key: url for key, url in (("ISSUE", r.issue), ("PR", r.prs[-1] if r.prs else "")) if url}


def needs_you(r: TaskState) -> bool:
    return bool(state_note(r) or blocked_reason(r.task))


def details(r: TaskState, seen: Snapshot) -> list[str]:
    """The detail pane (`p`): the issue and every PR, the branch, progress and open criteria, tokens, the last 5
    PROGRESS entries, the moves and the paths."""
    facts, home, entries = seen.facts, str(Path.home()), seen.entries.get(r.task, [])
    cells = task_cells(r, entries, seen.locks, seen.now, task_usage_totals(entries), bool(seen.live.get(r.task)))
    lines = [f"{name(r)} · {state_note(r) or head(r) or '?'} · {r.repo or '-'}"]
    if r.issue:
        lines.append(f"issue {issue_cell(r.issue, facts)} {facts.issues.get(r.issue, {}).get('title', '')}".rstrip())
    for url in reversed(r.prs):
        record = facts.prs.get(url, {})
        branches = f" · {record['head']} → {record['base']}" if record else ""
        lines.append(f"PR {pr_cell(url, facts)}{branches} {record.get('title', '')}".rstrip())
    lines.append(f"branch: {r.spec.branch or r.meta.get('branch') or '-'}")
    (tasks_done, tasks), (criteria_done, total) = split(r.text)
    open_criteria = [item.splitlines()[0].strip() for item, _, _ in criteria(r.text)[0]]
    lines.append(f"progress {row_progress(r, phases(r.text), cells)}: tasks {tasks_done}/{tasks}, criteria {criteria_done}/{total}")
    lines.append(f"{len(open_criteria)} open criteria")
    lines += [f"  {line[:100]}" for line in open_criteria[:5]]
    lines.append(f"tokens: recorded {cells['TOKENS']}, live {live_text(seen.live.get(r.task, []))}")
    lines += ["recent:", *(f"  {entry.text[:100]}" for entry in entries[-5:])]
    available = [m for m in task_moves(r) if not m.why]
    lines.append("moves: " + (", ".join(f"[{m.key}] {m.label}" for m in available) or "none"))
    worktree = r.meta.get("worktree")
    lines.append(f"task: {r.task}" + (f"\nworktree: {worktree}" if worktree else ""))
    return [line.replace(home, "~") for line in lines]


def ongoing_view(rows: list[TaskState], scope: str, seen: Snapshot) -> View:
    """Every task not DONE: BLOCKED and TAMPERED ones first (STATE starts `! `), then `crew ls` order. STATE, TASK,
    REPO, ISSUE (with its state), PR (`tui_github.pr_cell`, `phase k/n` or `N PRs`), PROGRESS, ACTIVITY, LIVE (the
    running agents' tokens, apart from TOKENS and the total), TOKENS and a NOTE (`was <state>` of an ON-HOLD task, the
    BLOCKED reason, or `stale` past 14 idle days); then the tokens of the rows shown."""
    view = View("ongoing", ("STATE", "TASK", "REPO", "ISSUE", "PR", "PROGRESS", "ACTIVITY", "LIVE", "TOKENS", "NOTE"))
    open_rows = [r for r in rows if head(r) != TaskStatus.DONE]
    pinned = sorted((r for r in open_rows if needs_you(r)), key=lambda r: r.activity)
    shown = pinned + [r for r in ordered_rows(open_rows, False) if r not in pinned]
    repo, totals = short_repo(shown), []
    for r in shown:
        reason, held = blocked_reason(r.task), held_from(r)
        note = "; ".join(filter(None, [f"was {held}" if held else "", f"BLOCKED: {reason}" if reason else ("stale" if stale(r) else "")]))
        entries = seen.entries.get(r.task, [])
        totals.append(task_usage_totals(entries))
        cells = task_cells(r, entries, seen.locks, seen.now, totals[-1], bool(seen.live.get(r.task)))
        found = phases(r.text)
        cells.update(LIVE=live_text(seen.live.get(r.task, [])), ISSUE=issue_cell(r.issue, seen.facts), PR=pr_summary(r, found, seen.facts))
        cells["PROGRESS"] = row_progress(r, found, cells)
        state = (NEEDS_YOU if r in pinned else "") + (state_note(r) or head(r) or "?")
        view.rows.append((state, name(r), repo(r), *(cells[key] for key in view.header[3:9]), note))
        key = str(r.task)
        view.keys.append(key)
        view.links.append(row_links(r))
        view.copies.append({})
        view.moves.append(task_moves(r))
        view.children[key] = pr_children(r, found, seen.facts, view.header)
    view.count = len(shown)
    view.notes.append(f"{len(shown)} open tasks ({len(pinned)} need you); scope: {scope}")
    view.notes.append(f"tokens: {usage_text(sum_usage(totals))} across {len(shown)} tasks shown")
    sessions = cursor_sessions({r.task: seen.entries.get(r.task, []) for r in shown}, None)
    if sessions:
        view.notes.append(f"{session_text(sessions)} across the tasks shown, apart from TOKENS")
    return view


def summary_view(rows: list[TaskState], seen: Snapshot) -> View:
    """Read only: every task, DONE included, newest first: TASK, REPO, STATE, ISSUE with its state, and one compact
    cell per PR (`#52 ✓merged landed  #56 ●open CI✗`); a task with several PRs expands into one row per PR."""
    view = View("summary", ("TASK", "REPO", "STATE", "ISSUE", "PRS"))
    shown = sorted(rows, key=lambda r: (r.activity, name(r)))
    repo = short_repo(shown)
    for r in shown:
        state = f"DONE ({CLOSED_OUTSIDE})" if closed_outside(r) else state_note(r) or head(r) or "?"
        prs = "  ".join(pr_cell(url, seen.facts) for url in reversed(r.prs)) or "-"
        view.rows.append((name(r), repo(r), state, issue_cell(r.issue, seen.facts), prs))
        key = str(r.task)
        view.keys.append(key)
        view.links.append(row_links(r))
        view.copies.append({})
        view.moves.append([])
        view.children[key] = pr_children(r, [], seen.facts, view.header)
    view.count = len(shown)
    done = sum(1 for r in rows if head(r) == TaskStatus.DONE)
    view.notes.append(f"{len(rows)} tasks: {len(rows) - done} open, {done} done; {sum(len(r.prs) for r in rows)} PRs")
    return view


def history_view(seen: Snapshot) -> View:
    """Every standalone run of the ledger, newest first (`h`)."""
    view = View("history", ("KIND", "TARGET", "WHAT", "AGE", "NOTE"))
    for row in standalone_rows(seen.runs, seen.now, seen.live):
        view.keys.append(row.key)
        view.rows.append(row.cells)
        view.links.append(row.links)
        view.copies.append({})
        view.details[row.key] = run_progress(row.run).lines()
    view.moves, view.count = [[] for _ in view.rows], len(view.rows)
    view.notes = [] if view.rows else ["no standalone run in the ledger"]
    return view


def runs_view(rows: list[TaskState], seen: Snapshot) -> View:
    """Running and quiet stages (implement with its SPEC.md tasks, review with its task's newest review run's lenses),
    worker locks, running agents, then the present standalone runs (`tui_runs.present`); the detail pane lists steps."""
    view = View("runs", ("KIND", "TARGET", "WHAT", "AGE", "NOTE"))
    entries, locks, now, live = seen.entries, seen.locks, seen.now, seen.live
    reviews = {real(run.task): run for run in seen.runs if run.kind == "review" and run.task}  # ledger order: the newest wins

    def add(key: str, *row: str, links: dict[str, str] | None = None, steps: list[str] | None = None) -> None:
        view.keys.append(key)
        view.rows.append(row)
        view.links.append(links or {})
        view.copies.append({})
        if steps:
            view.details[key] = steps

    for r in rows:
        running = running_stage(r, entries.get(r.task, []), locks, now, bool(live.get(r.task)))
        if running and running.started:
            detail = " ".join(f"{k}={v}" for k, v in running.fields.items() if k not in ("stage", "session"))
            review = reviews.get(real(r.task)) if running.stage == "review" else None
            progress = spec_progress(r.text, entries.get(r.task, [])) if running.stage == "implement" else run_progress(review) if review else None
            what = " · ".join(filter(None, [running.text, progress.text() if progress else ""]))
            started = ago(now - running.started.timestamp())
            add(f"stage {r.task} {running.stage}", "stage", name(r), what, started, detail, steps=progress.lines() if progress else None)
    slugs, home = {r.uuid: name(r) for r in rows}, str(Path.home())
    for lock in sorted(locks, key=lambda lock: lock.started):
        state = "stale: the guard ignores it" if now - lock.started >= LOCK_STALE_SECONDS else "live"
        add(f"lock {lock.tree}", "lock", slugs.get(lock.task, lock.task), str(lock.tree).replace(home, "~"), ago(now - lock.started), state)
        view.copies[-1] = {"WHAT": str(lock.tree)}
    tasks = {**{Path(run.id): run_target(run) for run in seen.runs}, **{r.task: name(r) for r in rows}}  # a review dir's agents show its run's target
    for agent in sorted((agent for agents in live.values() for agent in agents), key=lambda a: a.modified):
        used = f"new {count_text(agent.new)}, cache reads {count_text(agent.cache_read)}"
        add(f"agent {agent.path}", "agent", tasks.get(agent.task, str(agent.task)), f"agent-{agent.agent_id}", ago(now - agent.modified), used)
    for run in present(standalone_rows(seen.runs, now, live), now):
        add(run.key, *run.cells, links=run.links, steps=run_progress(run.run).lines())
    view.notes = [] if view.rows else ["no stage, worker lock, agent or standalone run to show"]
    view.moves = [[] for _ in view.rows]
    view.count = len(view.rows)
    return view


def report_view(report: dict, scope: str) -> View:
    """The cost screen (`c`): `crew report` as one line per row."""
    lines = render_report(report, scope)
    count = len(lines)
    rows, keys = [(line,) for line in lines], list(map(str, range(count)))
    return View("cost", ("REPORT",), rows, links=[{}] * count, moves=[[]] * count, copies=[{}] * count, keys=keys)


def build(rows: list[TaskState], words: tuple[str, ...], scope: str, report: dict, seen: Snapshot) -> dict[str, View]:
    """Every tab from data already read; the filter words narrow the task tabs."""
    shown = [r for r in rows if wanted(r, words)]
    views = {
        "ongoing": ongoing_view(shown, scope, seen),
        "summary": summary_view(shown, seen),
        "runs": runs_view(rows, seen),
        "history": history_view(seen),
        "cost": report_view(report, scope),
    }
    views["ongoing"].details = views["summary"].details = {str(r.task): details(r, seen) for r in shown}
    return views


def expanded(view: View, opened: set[str]) -> View:
    """The view with each opened task's children under it; TASK marks a row that has children `▸` (closed) or `▾`."""
    at = view.header.index("TASK") if "TASK" in view.header else -1
    out = replace(view, rows=[], links=[], moves=[], keys=[], copies=[])
    for row, link, move, key, copy in zip(view.rows, view.links, view.moves, view.keys, view.copies, strict=True):
        kids = view.children.get(key, [])
        if kids and at >= 0:
            row = (*row[:at], (OPEN_MARK if key in opened else CLOSED_MARK) + row[at], *row[at + 1 :])
        out.rows.append(row)
        out.links.append(link)
        out.moves.append(move)
        out.keys.append(key)
        out.copies.append(copy)
        for child in kids if key in opened else []:
            out.rows.append(child.cells)
            out.links.append({"PR": child.newest_pr} if child.newest_pr else {})
            out.moves.append([])
            out.keys.append(child.key)
            out.copies.append({"REPO": child.branches} if child.branches else {})
    return out
