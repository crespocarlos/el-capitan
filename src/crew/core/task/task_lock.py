"""The worker-tree rule over the task records, and the BLOCKED line.

A running worker is a `.task-id` record whose `scope` is `running` and whose `worker` names the tree it works in and when
it started (`workflow_state`, `workflow.start`); it guards that tree for `WORKER_STALE_SECONDS`. `read_locks` reads the
workers of some task directories for `crew ls --json` and the TUI; another task's live worker refuses a stage in its tree
(`worker_tree`). `python -m crew.core.task.task_lock <tasks root> <tree>` answers the bash guard `guard/shell.sh`:
`<task> <age seconds>` when a live worker holds the tree, nothing otherwise. `blocked` appends one BLOCKED line `crew ls`
shows.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from crew.core.task.task_progress import append_blocked, blocked_reason
from crew.core.task.workflow_state import WORKER_STALE_SECONDS, ScopeStatus, read
from crew.lib.cli import ToolError
from crew.lib.git import GitError, output

BLOCKED = "BLOCKED: "
LOCK_STALE_SECONDS = WORKER_STALE_SECONDS  # `STALE_SECONDS` of hooks/guard/shell.sh: an older worker does not guard


@dataclass(frozen=True)
class Lock:
    """A running worker: the tree it guards, its task, and its start (POSIX seconds)."""

    tree: Path
    task: str
    started: float


def tasks_root() -> Path:
    return Path.home() / ".agent" / "tasks"


def read_locks(task_dirs: Iterable[Path]) -> list[Lock]:
    """The running workers recorded in `task_dirs`, live or stale (`LOCK_STALE_SECONDS` tells which)."""
    found = []
    for directory in task_dirs:
        try:
            record = read(directory)
        except ToolError:
            continue
        scope, worker = record.get("scope"), record.get("worker")
        if not (isinstance(scope, dict) and isinstance(worker, dict)) or scope.get("status") != ScopeStatus.RUNNING:
            continue
        started = worker.get("started")
        if worker.get("tree") and isinstance(started, (int, float)):
            found.append(Lock(Path(str(worker["tree"])), directory.name, float(started)))
    return found


def lock_owner(task: str) -> str:
    """The name a worker records for a task: its task directory's last segment, whether `task` is a path or that segment."""
    return Path(task).name if task else ""


def live_locks(tree: Path, root: Path | None = None, now: float | None = None) -> list[Lock]:
    """The live workers of any task under `root` (default `~/.agent/tasks`) whose tree is `tree`."""
    moment = time.time() if now is None else now
    every = [path for path in (root or tasks_root()).glob("*") if path.is_dir()]
    return [lock for lock in read_locks(every) if lock.tree.resolve() == tree.resolve() and moment - lock.started < LOCK_STALE_SECONDS]


def foreign_lock(tree: Path, own: str) -> Lock | None:
    """The live worker on `tree` when a task other than `own` (or `CREW_WORKER_TASK`) holds it: the worker-tree rule."""
    mine = {lock_owner(own), lock_owner(os.environ.get("CREW_WORKER_TASK", ""))} - {""}
    return next((lock for lock in live_locks(tree) if lock.task not in mine), None)


def worker_tree(tree: Path, own: str) -> None:
    """Refuse when another task's live worker holds the checkout around `tree`: two stages in one tree would race."""
    try:
        root = Path(output(tree, ["rev-parse", "--show-toplevel"]).strip())
    except (GitError, OSError):
        return  # not a checkout: no worker tree to guard
    lock = foreign_lock(root, own)
    if lock:
        raise ToolError("worker_tree", f"task {lock.task} holds {root} with a live worker", "worker-tree", "wait for that worker, or work in another tree")


def blocked_lines(tasks: list[tuple[str, Path]]) -> list[str]:
    """`<task>  BLOCKED: <reason>` for each `(name, task dir)` that is blocked, after a blank line."""
    shown = [f"{label}  {BLOCKED}{reason}" for label, directory in tasks if (reason := blocked_reason(directory))]
    return ["", *shown] if shown else []


def blocked(task_dir: Path, reason: str) -> str:
    """Append one BLOCKED line `crew ls` shows; the status does not change."""
    if not task_dir.is_dir():
        raise ToolError("not_a_task", f"blocked: task_dir does not exist: {task_dir}", "block")
    append_blocked(task_dir, reason)
    return ""


def main(argv: list[str]) -> int:
    """The bash guard's question: `<task> <age seconds>` of a live worker in the tree, nothing when there is none."""
    for lock in live_locks(Path(argv[1]), Path(argv[0])):
        print(f"{lock.task} {int(time.time() - lock.started)}")
        break
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
