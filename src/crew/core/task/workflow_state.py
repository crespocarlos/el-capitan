"""The build workflow's vocabulary and its one state record, `<task dir>/.task-id`.

Every stage word (`Stage`, owned by `lib/next_steps.py` and re-exported here), scope status and report status is
defined in this module and nowhere else. The record keeps its original keys and gains `schema_version`, `scope`, `worker`
and `report`; `update` is the only writer, so a concurrent writer never loses a key it did not know.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from crew.lib.cli import ToolError
from crew.lib.files import atomic_write
from crew.lib.next_steps import Stage

__all__ = ["SCHEMA_VERSION", "WORKER_STALE_SECONDS", "ReportStatus", "ScopeStatus", "Stage", "new_record", "read", "update", "worker_running"]

TASK_ID_FILE = ".task-id"
SCHEMA_VERSION = 1
WORKER_STALE_SECONDS = 21600  # a worker silent this long is dead (the age `hooks/guard/shell.sh` gives a lock)


class ScopeStatus(StrEnum):
    OPEN = "open"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ReportStatus(StrEnum):
    NONE = "none"
    SAVED = "saved"
    FAILED = "failed"


def new_record(**keys: object) -> dict:
    """A record for a new task: `keys` plus the workflow fields at their starting values."""
    return {
        **keys,
        "schema_version": SCHEMA_VERSION,
        "scope": {"status": ScopeStatus.OPEN.value, "tasks": []},
        "worker": {},
        "report": {"status": ReportStatus.NONE.value},
    }


def _parse(task_dir: Path, text: str) -> dict:
    try:
        record = json.loads(text)
    except ValueError as error:
        raise ToolError(
            "not_a_task", f"{task_dir / TASK_ID_FILE} is not valid JSON ({error})", "task-record", "restore .task-id from the task's PROGRESS.md identity", 2
        ) from error
    if not isinstance(record, dict):
        raise ToolError("not_a_task", f"{task_dir / TASK_ID_FILE} is not a JSON object", "task-record", "restore .task-id", 2)
    version = record.get("schema_version", 0)
    if not isinstance(version, int) or version > SCHEMA_VERSION:
        raise ToolError(
            "config",
            f"{task_dir / TASK_ID_FILE} has schema_version {version!r}; this install reads up to {SCHEMA_VERSION}",
            "task-record",
            "update el-capitan (run install.sh)",
            2,
        )
    return record


def read(task_dir: str | Path) -> dict:
    """The task's record; an unreadable file raises `ToolError` (`not_a_task`), a newer `schema_version` fails closed."""
    directory = Path(task_dir)
    try:
        text = (directory / TASK_ID_FILE).read_text(encoding="utf-8")
    except OSError as error:
        raise ToolError(
            "not_a_task", f"{directory} has no readable {TASK_ID_FILE} ({error})", "task-record", "pass a task directory under ~/.agent/tasks", 2
        ) from error
    return _parse(directory, text)


def update(task_dir: str | Path, mutate: Callable[[dict], object]) -> dict:
    """Apply `mutate` to the record under a directory lock and write it atomically; a missing record starts empty.

    `mutate` edits the dict in place (a returned dict replaces it). Keys it leaves alone, known or not, are kept.
    """
    directory = Path(task_dir)
    directory.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        path = directory / TASK_ID_FILE
        record = _parse(directory, path.read_text(encoding="utf-8")) if path.is_file() else {}
        result = mutate(record)
        record = result if isinstance(result, dict) else record
        atomic_write(path, json.dumps(record, indent=2) + "\n")
        return record
    finally:
        os.close(descriptor)  # closing releases the lock


def worker_running(task_dir: str | Path, now: float | None = None) -> bool:
    """True while the record shows a running scope whose worker started within `WORKER_STALE_SECONDS`."""
    try:
        record = read(task_dir)
    except ToolError:
        return False
    scope, worker = record.get("scope"), record.get("worker")
    if not (isinstance(scope, dict) and isinstance(worker, dict)) or scope.get("status") != ScopeStatus.RUNNING:
        return False
    started = worker.get("started")
    return isinstance(started, (int, float)) and (time.time() if now is None else now) - started < WORKER_STALE_SECONDS
