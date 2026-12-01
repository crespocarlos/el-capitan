"""A builder's report: saved by the subagent-stop hook or the `task-report` verb, and checked against `gates.json`.

From the `## Implementation Report` heading on, a reply that ends with a valid `crew-reply` block goes atomically to
`REPORT.md`, or for a batch to `REPORT.part-<a>-<b>.md` (the final batch: both), each beside `<name>.provenance.json`.
One whose gates differ from `gates.json` is still saved, with one WARN entry in PROGRESS.md; a run it cannot save says why.
Each save (the hook's or the verb's) appends a `builder_report` METRIC (`agent_id`, `part`), which the resume guard and
`crew report` read.
The machine part is the closing `crew-reply` block (`crew.core.replies.BuildReport`); its `gates` must equal the run's.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from crew.core.replies import ReplyError, parse, problem
from crew.core.task.task_progress import BUILDER_REPORT, append_entry, append_metric
from crew.core.task.task_state import TASK_ID
from crew.core.task.task_usage import TASK_LINE, is_task, task_of
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write, utc_stamp
from crew.lib.markdown import render_round_trip, sections

REPORT_HEADING = "## Implementation Report"
SPAN = re.compile(rf"({TASK_ID})-({TASK_ID})")
RANGE_LINE = re.compile(rf"^TASK_RANGE:[ \t]*{SPAN.pattern}([ \t]+final)?[ \t]*$")
BUILDER = "crew-builder"
SCHEMA_VERSION = 1
UNSAVED = "no report saved: "

TaskRange = tuple[str, str, bool]  # first task id, last task id, whether this batch is the final one


def unverified_claims(text: str) -> list[tuple[str, str]]:
    """`(claim, command)` pairs of the block's `unverified_claims`; none without a valid block."""
    try:
        return [(claim.claim, claim.verify) for claim in parse(text, BUILDER).unverified_claims]
    except ReplyError:
        return []


def load_gates(path: Path | None) -> dict[str, int] | None:
    """`{gate name: exit}` from a verify result file, or None when there is no such file."""
    if path is None or not path.is_file():
        return None
    try:
        gates = json.loads(path.read_text(encoding="utf-8")).get("gates", [])
        return {g["name"]: int(g["exit"]) for g in gates}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def problems(text: str, gates: dict[str, int] | None) -> list[str]:
    """Every problem with a report: no valid block, or its `gates` unequal to the verify result."""
    try:
        data = parse(text, BUILDER)
    except ReplyError as error:
        return [f"the report's crew-reply block: {error}"]
    reported = {gate.name: gate.exit for gate in data.gates}
    return [f"the report's gates {reported} differ from the verify result {gates}"] if gates is not None and reported != gates else []


def capped(text: str, limit: int) -> list[str]:
    """The Unverified claims for a confirmation step: at most `limit`, then a pointer to the rest."""
    claims = unverified_claims(text)
    lines = [f"- {claim} — verify: `{command}`" for claim, command in claims[:limit]]
    if len(claims) > limit:
        lines.append(f"(+{len(claims) - limit} more in REPORT.md)")
    return lines


def report_names(task_range: TaskRange | None) -> list[str]:
    """The files one reply is saved as: `REPORT.md`, a batch's part report, or the final batch's part and REPORT.md."""
    if task_range is None:
        return ["REPORT.md"]
    part = f"REPORT.part-{task_range[0]}-{task_range[1]}.md"
    return [part, "REPORT.md"] if task_range[2] else [part]


def save_report(task_dir: Path, reply: str, harness: str, task_range: TaskRange | None = None, agent_id: str | None = None, model: str | None = None) -> str:
    """Save the report part of `reply`; the one line saying what happened."""
    parts = sections(reply)
    start = next((index for index, part in enumerate(parts) if part.heading.rstrip() == REPORT_HEADING), None)
    if start is None:
        return UNSAVED + f"the reply has no `{REPORT_HEADING}` heading"
    if not is_task(task_dir):
        return UNSAVED + f"{task_dir} is not a task directory under ~/.agent/tasks"
    names = report_names(task_range)
    text = render_round_trip(parts[start:]).rstrip() + "\n"
    wrong = problem(text, BUILDER)
    if wrong:
        return UNSAVED + f"the reply has no valid crew-reply block ({wrong})"
    found = problems(text, load_gates(task_dir / "gates.json"))
    for name in names:
        atomic_write(task_dir / name, text)
        record = {
            "schema_version": SCHEMA_VERSION,
            "report": name,
            "harness": harness,
            "agent_id": agent_id or None,
            "model": model or None,
            "time": utc_stamp(),
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "bytes": len(text.encode()),
            "report_check": "fail" if found else "ok",
        }
        atomic_write(task_dir / f"{name.removesuffix('.md')}.provenance.json", json.dumps(record, indent=2) + "\n")
    saved = " and ".join(str(task_dir / name) for name in names)
    if not found:
        return f"saved {saved} (report-check ok)"
    more = f" (+{len(found) - 1} more)" if len(found) > 1 else ""
    append_entry(task_dir, "WARN", f"{names[0]} fails report-check: {found[0]}{more}")
    return f"saved {saved} (report-check FAIL, WARN in PROGRESS.md)"


def header(prompt: str) -> list[str]:
    """The prompt's header: the run of non-blank lines that holds its `crew-task:` line."""
    lines = prompt.splitlines()
    at = next((index for index, line in enumerate(lines) if TASK_LINE.match(line)), None)
    if at is None:
        return []
    start, end = at, at
    while start > 0 and lines[start - 1].strip():
        start -= 1
    while end + 1 < len(lines) and lines[end + 1].strip():
        end += 1
    return lines[start : end + 1]


def task_range_of(prompt: str) -> TaskRange | None:
    """The header's `TASK_RANGE: <a>-<b>[ final]` as `(a, b, final)`, None without one; ValueError for several or an unreadable one."""
    lines = [line for line in header(prompt) if line.startswith("TASK_RANGE:")]
    if len(lines) > 1:
        raise ValueError(f"{len(lines)} TASK_RANGE lines in the prompt's header; write one")
    found = RANGE_LINE.match(lines[0]) if lines else None
    if lines and not found:
        raise ValueError(f"unreadable TASK_RANGE {lines[0]!r}; write TASK_RANGE: <id>-<id>[ final], as in T1-T6")
    return (found.group(1), found.group(2), bool(found.group(3))) if found else None


def capture_builder(payload: dict, prompt: str, reply: str, model: str | None, harness: str = "claude-code") -> str:
    """The hook's save for a `crew-builder` run, into the task its `crew-task:` line names; "" for any other agent.
    `payload` carries `agent_type` and `agent_id` in either harness (`review_capture.normalized`)."""
    if str(payload.get("agent_type") or "").rsplit(":", 1)[-1] != BUILDER:
        return ""
    task_dir = task_of(prompt, None)
    if task_dir is None:
        return UNSAVED + "the dispatch prompt has no `crew-task: <TASK_DIR>` line"
    try:
        task_range = task_range_of(prompt)
    except ValueError as error:
        return UNSAVED + str(error)
    agent_id = str(payload.get("agent_id") or "")
    return recorded(task_dir, save_report(task_dir, reply, harness, task_range, agent_id, model), agent_id, task_range)


def recorded(task_dir: Path, line: str, agent_id: str, task_range: TaskRange | None) -> str:
    """`line`, the outcome of `save_report`; after a save, its `builder_report` METRIC is appended, and a failed append
    adds a warning line after the `saved` line, which stays."""
    if not line.startswith("saved "):
        return line
    part = f"{task_range[0]}-{task_range[1]}" if task_range else "final"
    try:
        append_metric(task_dir, " ".join([BUILDER_REPORT, *([f"agent_id={agent_id}"] if agent_id else []), f"part={part}"]))
    except (OSError, ValueError) as error:
        return f"{line}\nwarning: {BUILDER_REPORT} not recorded: {error}"
    return line


@dataclass
class ReportCheck:
    """`task-report`'s answer: what `save` wrote, the unverified `claims`, whether it matches the run, and in `completed` the task ids SPEC.md ticks."""

    saved: str
    claims: list[str]
    matches: bool
    completed: list[str] = field(default_factory=list)


def task_report(
    task_dir: Path, action: Literal["check", "claims", "save"], reply: str = "", task_range: str = "", final: bool = False, limit: int = 5, agent_id: str = ""
) -> ReportCheck:
    """A builder's report: `check` a draft or REPORT.md against gates.json, its unverified `claims`, or `save` a reply.

    Args:
        action: check (a `mismatch` error names each difference), claims (at most `limit`), or save (as the hook saves it)
        reply: check: the draft (default REPORT.md); save: the builder's final reply
        task_range: save: the batch's TASK_RANGE, FIRST-LAST
        final: save with task_range: the final batch, saved as REPORT.md too
        limit: claims: how many to list
        agent_id: save: the builder's agent id, recorded in its `builder_report` METRIC as the hook records it
    """
    if not is_task(task_dir):
        raise ToolError("not_a_task", f"{task_dir} is not a task directory", "task_dir", "pass the TASK_DIR from task-context", 2)
    if action == "save":
        bounds = SPAN.fullmatch(task_range) if task_range else None
        if (task_range and not bounds) or (final and not bounds):
            raise ToolError("usage", "task_range is FIRST-LAST, task ids such as T1-T6, and final needs it", "task_range", exit=2)
        span = (bounds[1], bounds[2], final) if bounds else None
        line = recorded(task_dir, save_report(task_dir, reply, "main-session", span, agent_id), agent_id, span)
        if not line.startswith("saved "):
            raise ToolError("refused", line, "save")
        return ReportCheck(line, [], "report-check ok" in line)
    text = reply or ((task_dir / "REPORT.md").read_text(encoding="utf-8") if (task_dir / "REPORT.md").is_file() else "")
    if not text:
        raise ToolError("unavailable", f"no REPORT.md in {task_dir}", "report")
    if action == "claims":
        return ReportCheck("", capped(text, limit), True)
    found = problems(text, load_gates(task_dir / "gates.json"))
    if found:
        raise ToolError("mismatch", "; ".join(found), "check", "make the report's crew-reply gates equal gates.json")
    from crew.core.task.task_prepare import tasks  # deferred: the save hook never loads the prepare stack

    return ReportCheck("", [], True, [ident for ident, done, _ in tasks((task_dir / "SPEC.md").read_text(encoding="utf-8"))[0] if done])
