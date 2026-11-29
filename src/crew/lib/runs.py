"""The runs ledger, `~/.agent/state/runs.jsonl`: JSON lines when a review or a PR resolve starts, ends or completes a
step, so the TUI's Runs tab shows each run and its progress. A line opens with its UTC stamp (`at`), which `task_gc`
prunes after `sessions_days`. Lines of one run share an `id` (a review's directory, or the `resolve
owner/repo#N@<stamp>-<hex>` a threads read returns); a later line updates the earlier ones, except `completed`, which
adds up."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path

from crew.lib.clock import parse_stamp, utc_stamp


@dataclass(frozen=True)
class Run:
    """One run, its lines merged; times in POSIX seconds, `outcome` and `report` empty until it ends; `steps` its step
    ids and `completed` those done, in the order they were."""

    id: str
    started: float
    last_moved: float
    kind: str = ""
    mode: str = ""
    target: str = ""
    task: str = ""
    outcome: str = ""
    report: str = ""
    steps: tuple[str, ...] = ()
    completed: tuple[str, ...] = ()


def ledger() -> Path:
    return Path.home() / ".agent" / "state" / "runs.jsonl"


def append_run(run_id: str, event: str, **values: str | list[str]) -> None:
    """Append one line (`event` is `start`, `steps` or `end`); a write that fails never fails the run it records."""
    line, path = json.dumps({"at": utc_stamp(), "id": run_id, "event": event, **values}, separators=(",", ":")), ledger()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def read_runs(path: Path | None = None) -> list[Run]:
    """Each run once, its lines merged in file order, oldest first."""
    merged: dict[str, dict] = {}
    try:
        lines = (path or ledger()).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("id"):
            run = merged.setdefault(record["id"], {"started": record.get("at", ""), "completed": []})
            done = run["completed"] + [step for step in ids(record.pop("completed", [])) if step not in run["completed"]]
            run.update(record, completed=done)
    return [run_of(record) for record in merged.values()]


def ids(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def run_of(record: dict) -> Run:
    """The `Run` of one run's merged lines."""
    text = {item.name: str(record.get(item.name, "")) for item in fields(Run) if item.default == ""}
    steps, completed = tuple(ids(record.get("steps"))), tuple(record["completed"])
    return Run(record["id"], seconds(record["started"]), last_moved(record["id"], record.get("at", "")), **text, steps=steps, completed=completed)


def seconds(stamp: str) -> float:
    parsed = parse_stamp(stamp)
    return parsed.timestamp() if parsed else 0.0


def last_moved(run_id: str, at: str) -> float:
    """The newest of the run's last line and the top-level entries of its review directory (an id that is a path)."""
    try:
        changed = [entry.stat().st_mtime for entry in os.scandir(run_id)] if Path(run_id).is_absolute() else []
    except OSError:  # no such directory, or an entry renamed away while it was read
        changed = []
    return max([seconds(at), *changed])


def open_run(prefix: str) -> str:
    """The id of the newest run started as `<prefix>@<stamp>`, for its end line; `prefix` when none was."""
    ids = [run.id for run in read_runs() if run.id.startswith(prefix + "@")]
    return ids[-1] if ids else prefix
