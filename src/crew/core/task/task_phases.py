"""The spec's phase grammar, its one owner: a `### Phase N` heading under `## Acceptance criteria` holds the phase's
criteria, a `**Phase N**` group under `## Tasks` its tasks, and either can name the phase's branches in backticks.
`crew open pr`'s criteria (`task_artifacts`) and the dashboard's phase rows (`tui_phases`) both read `phases`. Pure."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from crew.core.task.task_state import DONE_ITEM, OPEN_ITEM
from crew.lib.markdown import sections

PHASE_ID = re.compile(r"Phase[ \t]+([0-9A-Za-z.]+)")
GROUP = re.compile(r"\*\*(Phase[ \t]+[^*\n]+?):?\*\*(.*)")  # a task group: **Phase 5c** (PRs `a`, then `b`; …)
TAIL = re.compile(r"[ \t]*\(([^()\n]*)\)[ \t]*$")  # a heading's or group's closing parenthetical
SPAN = re.compile(r"`([^`\n]+)`")
CRITERIA, TASKS = "## Acceptance criteria", "## Tasks"


def counted(text: str) -> tuple[int, int]:
    """Checked and total checkboxes in `text`."""
    done = len(DONE_ITEM.findall(text))
    return done, done + len(OPEN_ITEM.findall(text))


def added(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    return a[0] + b[0], a[1] + b[1]


@dataclass
class Phase:
    """One phase: its name, the branches its heading or group names, and checked and total tasks and criteria."""

    name: str
    branches: list[str] = field(default_factory=list)
    tasks: tuple[int, int] = (0, 0)
    criteria: tuple[int, int] = (0, 0)

    @property
    def done(self) -> int:
        return self.tasks[0] + self.criteria[0]

    @property
    def total(self) -> int:
        return self.tasks[1] + self.criteria[1]


def phase_key(label: str) -> str:
    """The id a `### Phase` heading and a `**Phase**` group share (`3b` for `Phase 3b: live`); "" for no phase."""
    match = PHASE_ID.match(label)
    return match.group(1).lower() if match else ""


def named(text: str) -> tuple[str, list[str]]:
    """A heading's or group's name and branches: the backtick spans of its closing parenthetical ("PRs `a`, then
    `b`"), else its last backtick span; none for neither."""
    if tail := TAIL.search(text):
        return text[: tail.start()].strip().rstrip(":"), SPAN.findall(tail.group(1))
    spans = list(SPAN.finditer(text))
    return (text[: spans[-1].start()].strip().rstrip(":"), [spans[-1].group(1)]) if spans else (text.strip().rstrip(":"), [])


def task_groups(body: str) -> list[tuple[str, str, str]]:
    """The `**Phase N**` groups of a `## Tasks` body: label, the rest of its line, and its lines up to the next bold
    line at the margin or heading."""
    found: list[list[str]] = []
    for line in body.splitlines(keepends=True):
        if line.startswith(("**", "#")):
            match = GROUP.match(line.rstrip("\n"))
            found += [[match.group(1), match.group(2), ""]] if match else [["", "", ""]]
        elif found:
            found[-1][2] += line
    return [(label, rest, text) for label, rest, text in found if label]


def criteria_sections(text: str) -> list[tuple[str, str]]:
    """The `### ` sections of `## Acceptance criteria`: heading text without `### `, and body."""
    body = next((part.body for part in sections(text) if part.heading.strip() == CRITERIA), "")
    return [(sub.heading.removeprefix("### ").strip(), sub.body) for sub in sections(body, 3)]


def phases(text: str) -> list[Phase]:
    """The spec's phases in heading order (a `### Phase` heading under `## Acceptance criteria` only, so no checkbox
    counts twice), then any found only as a `## Tasks` group; keyed by `phase_key`."""
    found: dict[str, Phase] = {}

    def entry(label: str, branches: list[str]) -> Phase:
        phase = found.setdefault(phase_key(label), Phase(label))
        phase.branches += [branch for branch in branches if branch not in phase.branches]
        return phase

    for heading, body in criteria_sections(text):
        if phase_key(heading):
            phase = entry(*named(heading))
            phase.criteria = added(phase.criteria, counted(body))
    for part in (part for part in sections(text) if part.heading.strip() == TASKS):
        for label, rest, body in task_groups(part.body):
            phase = entry(label.strip(), named(rest)[1])
            phase.tasks = added(phase.tasks, counted(body))
    return list(found.values())
