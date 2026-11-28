"""Where a review writes its artifacts, and what it read, identified by content.

The task directory when writable, `~/.agent/reviews/<repo>` otherwise (a home every harness's sandbox reads; `crew
gc` prunes it), chosen by trying the write. Each changed file is
hashed as a git blob id in Python, so two rounds at the same `HEAD` still differ by content; a missing
file records `None`, which equals only `None`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

REVIEWS = Path(".agent") / "reviews"  # under HOME: the review directories outside a task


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


def review_dir(task_dir: str | None, repo: str | None = None, mode: str = "self") -> Path:
    """Create and return a new review directory: `<task>/review/<stamp>`, else (and always for a PR) `REVIEWS/<repo>/<stamp>`."""
    if mode != "pr" and task_dir:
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


def claim(path: Path, mode: str, repo: str | None, task_dir: str | None) -> None:
    """Write the run's `run.json`: its mode, repository, task and creation time."""
    record = {
        "mode": mode,
        "repo": repo or None,
        "task_dir": task_dir or None,
        "created": datetime.now().isoformat(timespec="seconds"),
        "tool": "crew-review-findings.py review-dir",
    }
    (path / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    record_task_review(task_dir, path, mode)


MANIFEST_FILE = "manifest.json"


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


def collapse_reviewed(diff: str, parsed: dict, reviewed: set[str], stamp: str) -> str:
    """`package.diff` with each file an earlier round read byte for byte collapsed to a note naming that round
    (opt-in: `--since-last-review`); every hunk id stays citable."""
    by_file: dict[str, list[str]] = {}
    for entry in parsed["files"]:
        if entry["path"] in reviewed and entry.get("hunkIds"):
            by_file[entry["path"]] = entry["hunkIds"]
    if not by_file:
        return diff
    additions = {hunk["id"]: (hunk["additions"], hunk["deletions"]) for hunk in parsed["hunks"]}
    out: list[str] = []
    current = ""
    skipping = False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            current = _header_new_path(line)
            skipping = current in by_file
            if skipping:
                ids = by_file[current]
                added = sum(additions.get(i, (0, 0))[0] for i in ids)
                removed = sum(additions.get(i, (0, 0))[1] for i in ids)
                out.append(
                    f"# {current}: already reviewed at {stamp}, +{added}/-{removed} lines omitted ({', '.join(ids)}); unchanged since, so read it only if a finding here would depend on it"
                )
        if not skipping:
            out.append(line)
    return "\n".join(out)


def _header_new_path(line: str) -> str:
    """The new-side path from a `diff --git` header, quoted form included."""
    from crew.core.review.review_parse import header_paths

    return header_paths(line)[1]
