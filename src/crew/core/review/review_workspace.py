"""Where a review writes its artifacts, and what it read, identified by content.

The task directory when writable, `~/.agent/reviews/<repo>` otherwise (a home every harness's sandbox reads; `crew
gc` prunes it), chosen by trying the write. Each changed file is
hashed as a git blob id in Python, so two rounds at the same `HEAD` still differ by content; a missing
file records `None`, which equals only `None`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from crew.core.review.review_vocabulary import Mode

REVIEWS = Path(".agent") / "reviews"  # under HOME: the review directories outside a task
MANIFEST_FILE = "manifest.json"


def _try(base: Path) -> Path | None:
    """A new directory under `base`, named by the time to the microsecond and never one another run holds (two reviews
    of one repository may start in the same second), when it can be created and written; else None."""
    try:
        base.mkdir(parents=True, exist_ok=True)
        while True:
            path = base / datetime.now().strftime("%Y%m%d%H%M%S%f")
            try:
                path.mkdir()
                break
            except FileExistsError:
                continue
        probe = path / ".write-probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        return None
    return path


def review_dir(task_dir: str | None, repo: str | None = None, mode: str = Mode.SELF) -> Path:
    """Create and return a new review directory: `<task>/review/<stamp>`, else (and always for a PR) `REVIEWS/<repo>/<stamp>`."""
    if mode != Mode.PR and task_dir:
        chosen = _try(Path(task_dir) / "review")
        if chosen is not None:
            return chosen
    base = Path.home() / REVIEWS / (repo or "review")
    chosen = _try(base)
    if chosen is None:
        raise OSError(f"no writable review directory under {base}")
    return chosen


def record_task_review(task_dir: str | Path | None, review_dir_path: Path, mode: str = "") -> None:
    """Record the review directory (and mode) in the task's `run.json`, so a gate finds it; a dir with no SPEC.md is left alone."""
    if not task_dir:
        return
    task = Path(task_dir)
    if not (task / "SPEC.md").is_file():
        return
    record = {"review_dir": str(Path(review_dir_path).resolve())}
    if mode:
        record["review_mode"] = mode
    try:
        existing = json.loads((task / "run.json").read_text(encoding="utf-8"))
        if isinstance(existing, dict):
            record = {**existing, **record}
    except (OSError, ValueError):
        pass
    (task / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def claim(path: Path, mode: str, repo: str | None, task_dir: str | None, target: str = "") -> None:
    """Write the run's `run.json`: its mode, repository, task, creation time and `target` (`ledger_target`'s key)."""
    record = {
        "mode": mode,
        "repo": repo or None,
        "task_dir": task_dir or None,
        "target": target or None,
        "created": datetime.now().isoformat(timespec="seconds"),
        "tool": "crew-review-findings.py review-dir",
    }
    (path / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    record_task_review(task_dir, path, mode)


def note_run(path: Path, **values: object) -> None:
    """Add `values` to the run's `run.json`: what prepare learned that finish reports (the recommended lenses, the
    summary, why guidance was withheld)."""
    record = json.loads((path / "run.json").read_text(encoding="utf-8"))
    (path / "run.json").write_text(json.dumps({**record, **values}, indent=2) + "\n", encoding="utf-8")


def read_run(path: Path) -> dict:
    """The run's `run.json`, or {} when it is missing or unreadable."""
    try:
        record = json.loads((path / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def repo_name(repo: str) -> str:
    """The directory name of OWNER/REPO under REVIEWS, case-folded as a close's or a review's target is, so a
    writer and a reader agree on a case-sensitive file system."""
    return repo.split("/")[-1].casefold()


def repo_reviews(repo: str) -> Path:
    """`REVIEWS/<name>` of OWNER/REPO: its PR reviews, their `outcomes.jsonl`, and the closes' records."""
    return Path.home() / REVIEWS / repo_name(repo)


def claimed_by(keep: Callable[[dict], bool], *also: Path) -> list[Path]:
    """The review directories whose `run.json` record `keep` accepts, under REVIEWS, in a task of `~/.agent/tasks` or
    among the `also` run.json paths, oldest first by name (the creation stamp); an unreadable `run.json` is not one."""
    home, found = Path.home(), set()
    for path in [*(home / REVIEWS).glob("*/*/run.json"), *(home / ".agent" / "tasks").glob("*/review/*/run.json"), *also]:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and keep(record):
            found.add(path.parent.resolve())
    return sorted(found, key=lambda directory: directory.name)


def claimed(target: str, mode: str) -> list[Path]:
    """The review directories whose `run.json` records `target` and `mode` (`claimed_by`)."""
    return claimed_by(lambda record: (record.get("target"), record.get("mode")) == (target, mode))


def blob_id(path: Path) -> str | None:
    """The git blob id (`git hash-object`) of a file's current bytes, or None when it is not there."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    header = b"blob %d\0" % len(raw)
    return hashlib.sha1(header + raw).hexdigest()


def manifest(root: Path, paths: list[str]) -> dict:
    """The blob id of each changed path that exists, and the checkout root."""
    files = {}
    for path in paths:
        identifier = blob_id(root / path)
        if identifier is not None:
            files[path] = identifier
    return {"root": str(root.resolve()), "files": files}


def write(review_dir: Path, payload: dict) -> Path:
    """Persist the manifest beside the run's other artifacts."""
    target = review_dir / MANIFEST_FILE
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def read(target: Path) -> dict | None:
    """The manifest at a run directory or at a `manifest.json` path (callers pass either), or None."""
    path = target if target.name == MANIFEST_FILE else target / MANIFEST_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def unchanged_since(root: Path, current: dict, previous: dict) -> set[str]:
    """Paths both manifests name with the same id."""
    old = previous.get("files") or {}
    new = current.get("files") or {}
    return {path for path, identifier in new.items() if old.get(path) == identifier}


def prior_review_dir(review_dir: Path) -> Path | None:
    """The newest sibling run directory (a timestamp holding `run.json`) older than this one, or None."""
    parent = review_dir.parent
    if not parent.is_dir():
        return None
    names = sorted((entry for entry in parent.iterdir() if entry.is_dir() and entry.name.isdigit() and entry != review_dir), reverse=True)
    for candidate in names:
        if candidate.name < review_dir.name and (candidate / "run.json").is_file():
            return candidate
    return None
