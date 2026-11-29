#!/usr/bin/env python3
"""Bounded task artifacts: each one's text, cut at its edge when over the budget.

The truncation edge per artifact is the interesting part: append-only logs and reports whose
identity fields are appended last keep their tail, everything else keeps its head.
"""

from __future__ import annotations

import re
import stat
from pathlib import Path

from crew.core.task.task_phases import criteria_sections, phase_key, phases
from crew.core.task.task_progress import PROGRESS_FILE
from crew.core.task.task_state import TASK_ID
from crew.core.task.task_status import REVIEW_FILE

CITED = re.compile(rf"(?<![\w.])({TASK_ID})(?!\w)")  # a task id a criterion cites
Criterion = tuple[str, list[str], set[str]]  # an unchecked item, the branches its phase names (none outside one), the ids it cites

# Third field is the truncation edge for an over-budget artifact: `tail` keeps the newest content
# for append-only logs and for reports whose identity fields are appended last. `REVIEW.md` is the one
# report whose identity block is appended by `persist` *after* the findings, so tail keeps the
# decision — verdict, next step, and reviewed commit — rather than the heading it opens with.
ARTIFACTS = (
    (".task-id", "task_id", "head"),
    ("SPEC.md", "spec", "head"),
    (PROGRESS_FILE, "progress", "tail"),
    ("REPORT.md", "report", "head"),
    (REVIEW_FILE, "review", "tail"),
    ("DEFERRED.md", "deferred", "head"),
    ("HANDOFF.md", "handoff", "head"),
    ("SPEC.md", "criteria", "head"),  # the leftover criteria (`leftover_criteria`), not the file's text
    ("SPEC.md", "ticked", "head"),  # the task ids SPEC.md ticks (`ticked_text`), not the file's text
)
ARTIFACT_KEYS = {key for _, key, _ in ARTIFACTS}
DEFAULT_MAX_CHARS = 12_000


def cut(content: str, key: str, max_chars: int) -> str:
    """`content`, or over `max_chars` the part at `key`'s edge under a `(TRUNCATED: ...)` line."""
    if len(content) <= max_chars:
        return content
    tail = next(edge for _, name, edge in ARTIFACTS if name == key) == "tail"
    kept = content[-max_chars:] if tail else content[:max_chars]
    return f"(TRUNCATED: {'last' if tail else 'first'} {max_chars} of {len(content.encode())} bytes)\n{kept}"


def artifact_text(path: Path, key: str, max_chars: int) -> str:
    """One artifact: `(absent)`, `(unreadable: why)`, or its content, cut at its edge (`cut`)."""
    try:
        info = path.stat()
        content = path.read_text(encoding="utf-8", errors="replace") if stat.S_ISREG(info.st_mode) else None
    except FileNotFoundError:
        content = None
    except OSError as error:
        return f"(unreadable: {error})"
    return "(absent)" if content is None else cut(content, key, max_chars)


def newest_report(task_dir: Path) -> Path:
    """The newest of `REPORT.md` and a batched run's `REPORT.part-*.md`, so a batch gate reads the part just saved."""
    found = [path for path in [task_dir / "REPORT.md", *task_dir.glob("REPORT.part-*.md")] if path.is_file()]
    return max(found, key=lambda path: path.stat().st_mtime_ns, default=task_dir / "REPORT.md")


def criteria(spec_text: str) -> tuple[list[Criterion], set[str]]:
    """The unchecked items under `## Acceptance criteria`, read outside code fences, and every branch a phase names: a
    `### Phase` section's items belong to each branch its phase names, in its heading or its `**Phase**` task group."""
    owners = {phase_key(phase.name): phase.branches for phase in phases(spec_text)}
    found: list[Criterion] = []
    for heading, body in criteria_sections(spec_text):
        under = owners.get(phase_key(heading), [])
        items: list[str] = []
        for line in body.splitlines():
            if line.startswith("- ["):
                items.append(line)
            elif items and line.startswith((" ", "\t")):
                items[-1] += "\n" + line
        found += [(item, under, set(CITED.findall(item))) for item in items if item.startswith("- [ ]")]
    return found, {branch for branches in owners.values() for branch in branches}


def owned_criteria(spec_text: str, scope: list[str]) -> list[str]:
    """The unchecked criteria citing a `scope` id, whatever their heading: a scoped builder walks them."""
    return [item for item, _, ids in criteria(spec_text)[0] if ids & set(scope)]


def leftover_criteria(spec_text: str, open_ids: set[str], branch: str) -> tuple[list[str], bool]:
    """The unchecked criteria citing no still-open task id (none, a finished one, or one that is not a task), which crew
    open pr walks: those of a phase naming `branch`, else those of no phase naming a branch, never another phase's;
    and whether the spec's phases name branches and none names `branch`."""
    found, branches = criteria(spec_text)
    named = branch in branches
    return [item for item, under, ids in found if not ids & open_ids and (branch in under if named else not under)], bool(branches) and not named


def criteria_text(task_dir: Path, branch: str) -> str:
    """The task's leftover criteria (`leftover_criteria`), one per line, after a line saying so when no phase heading
    names `branch`; "(none)" without any."""
    from crew.core.task.task_prepare import tasks  # deferred: task_prepare imports this module

    spec = task_dir / "SPEC.md"
    text = spec.read_text(encoding="utf-8") if spec.is_file() else ""
    open_ids = {ident for ident, done, _ in tasks(text)[0] if not done}
    items, unnamed = leftover_criteria(text, open_ids, branch)
    note = [f"(no `### Phase` heading names {branch}: only the criteria under no phase heading)"] if unnamed else []
    return "\n".join([*note, *(items or ["(none)"])])


def ticked_text(task_dir: Path) -> str:
    """The ids of the tasks SPEC.md ticks, space-separated; "(none)" without any."""
    from crew.core.task.task_prepare import tasks  # deferred: task_prepare imports this module

    return " ".join(ident for ident, done, _ in tasks((task_dir / "SPEC.md").read_text(encoding="utf-8"))[0] if done) or "(none)"


def artifact_texts(task_dir: Path, requested: list[str], max_chars: int, branch: str = "") -> dict[str, str]:
    """Each requested artifact of the task, in the canonical order; `report` is the newest report (`newest_report`),
    opened by a `(from <file>)` line, `criteria` the leftovers for `branch`, and `ticked` the ticked task ids."""
    report = newest_report(task_dir)
    found = {}
    for name, key, _ in ARTIFACTS:
        if key == "criteria" and key in requested:
            found[key] = cut(criteria_text(task_dir, branch), key, max_chars)
        elif key == "ticked" and key in requested:
            found[key] = cut(ticked_text(task_dir), key, max_chars)
        elif key in requested:
            found[key] = artifact_text(report if key == "report" else task_dir / name, key, max_chars)
    if "report" in found and report.is_file():
        found["report"] = f"(from {report.name})\n{found['report']}"
    return found
