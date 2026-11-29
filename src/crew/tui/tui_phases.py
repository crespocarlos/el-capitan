"""A spec's progress as the dashboard draws it, over the phases `task_phases` reads: `other` counts what sits outside
every phase, so the phases and `other` sum to every checkbox; the bars draw a count; each phase's PRs are matched by
branch (`phase_prs`) and `phase_at` names the one in progress. Pure."""

from __future__ import annotations

from crew.core.task.task_phases import CRITERIA, TASKS, Phase, counted
from crew.core.task.task_state import TaskState
from crew.lib.markdown import sections
from crew.tui.tui_github import Facts

PARENT_BAR, PHASE_BAR = 10, 5  # the bar widths of a task row's and a phase row's PROGRESS


def other(text: str, found: list[Phase]) -> tuple[int, int]:
    """Checked and total checkboxes outside every phase."""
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
