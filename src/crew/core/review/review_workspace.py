"""Where a review writes its artifacts, and what it read, identified by content.

The task directory when writable, `~/.agent/reviews/<repo>` otherwise (a home every harness's sandbox reads; `crew
gc` prunes it), chosen by trying the write. Each changed file is
hashed as a git blob id in Python, so two rounds at the same `HEAD` still differ by content; a missing
file records `None`, which equals only `None`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from crew.core.memory.memory_paths import task_remotes
from crew.core.review.review_records import JOURNAL, owner, read_journal
from crew.core.review.review_vocabulary import Mode
from crew.lib.files import parse_stamp, utc_now
from crew.lib.git import GitError, remote_url, repo_name_from_url, slug_from_url
from crew.lib.runtime import RuntimePaths

REVIEWS = Path(chr(46) + "agent") / "reviews"
MANIFEST_FILE = "manifest.json"
PRIOR_OUTCOMES_FILE = "prior-outcomes.md"  # the prior-outcome lines prepare writes and every persona package carries
PRIOR_OUTCOMES_CAP = 10
PRIOR_OUTCOMES_DAYS = 90  # an older decision is history, not a constraint on this round
REPO_KEY = "repo_key"  # in `run.json`: the reviewed repository (`remote_key`), which prior outcomes match on
PRIOR_KEPT = ("rejected", "deferred")  # the decisions a lens must not raise again without new evidence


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


def review_dir(task_dir: str | None, repo: str | None = None, mode: str = Mode.SELF, paths: RuntimePaths | None = None) -> Path:
    """Create and return a new review directory: `<task>/review/<stamp>`, else (and always for a PR) `REVIEWS/<repo>/<stamp>`."""
    if mode != Mode.PR and task_dir:
        chosen = _try(Path(task_dir) / "review")
        if chosen is not None:
            return chosen
    base = (paths or RuntimePaths.default()).reviews / (repo or "review")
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


def repo_reviews(repo: str, paths: RuntimePaths | None = None) -> Path:
    """`REVIEWS/<name>` of OWNER/REPO: its PR reviews, their `outcomes.jsonl`, and the closes' records."""
    return (paths or RuntimePaths.default()).reviews / repo_name(repo)


def claimed_by(keep: Callable[[dict], bool], *also: Path, paths: RuntimePaths | None = None) -> list[Path]:
    """The review directories whose `run.json` record `keep` accepts, under REVIEWS, in a task of `~/.agent/tasks` or
    among the `also` run.json paths, oldest first by name (the creation stamp); an unreadable `run.json` is not one."""
    runtime = paths or RuntimePaths.default()
    found = set()
    for path in [*runtime.reviews.glob("*/*/run.json"), *runtime.tasks.glob("*/review/*/run.json"), *also]:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and keep(record):
            found.add(path.parent.resolve())
    return sorted(found, key=lambda directory: directory.name)


def claimed(target: str, mode: str, paths: RuntimePaths | None = None) -> list[Path]:
    """The review directories whose `run.json` records `target` and `mode` (`claimed_by`)."""
    return claimed_by(lambda record: (record.get("target"), record.get("mode")) == (target, mode), paths=paths)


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


def remote_key(url: str) -> str:
    """A repository's identity across checkouts: OWNER/REPO of a hosted remote, a local remote's last path segment."""
    return (slug_from_url(url) or repo_name_from_url(url) or "").casefold()


def run_key(run: Path) -> str:
    """The repository a review run recorded (`REPO_KEY`), else a PR run's OWNER/REPO from its target; "" when neither."""
    try:
        record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(record, dict):
        return ""
    target = str(record.get("target") or "")
    return str(record.get(REPO_KEY) or (target.split("#")[0] if "#" in target else "")).casefold()


def repo_records(key: str, paths: RuntimePaths | None = None) -> list[tuple[Path, dict]]:
    """`(run, record)` of every outcome a review of repository `key` recorded: a run whose `run.json` names `key`
    (`run_key`), in any task's journal or under REVIEWS; and in a task whose remote is `key`, a run that names none."""
    runtime = paths or RuntimePaths.default()
    tasks = task_remotes(paths=runtime)
    found = [
        (run, record)
        for directory, url in tasks.items()
        for record in read_journal(directory / "review" / JOURNAL)
        if (named := run_key(run := owner(directory / "review" / JOURNAL, record))) == key or (not named and remote_key(url) == key)
    ]
    loose = runtime.reviews / repo_name(key) / JOURNAL
    return found + [(run, record) for record in read_journal(loose) if run_key(run := owner(loose, record)) == key]


def prior_outcomes(key: str, paths: list[str], skip: Path | None = None) -> list[str]:
    """One line per finding an earlier review of repository `key` rejected or deferred on one of `paths` within
    `PRIOR_OUTCOMES_DAYS`, newest first and capped at `PRIOR_OUTCOMES_CAP`. As in `review_records.decisions`, a
    finding's last record wins, here across runs by its time, so a later `fixed` hides an earlier `rejected`; a
    finding whose last record is in the run `skip` (the round `## Already reported` repeats) is left out."""
    latest: dict[str, tuple[Path, dict, datetime]] = {}
    for run, record in repo_records(key):
        stamp = parse_stamp(str(record.get("ts") or ""))
        fingerprint = str(record.get("fingerprint") or "")
        if fingerprint and stamp is not None and (fingerprint not in latest or stamp >= latest[fingerprint][2]):
            latest[fingerprint] = (run, record, stamp)
    since, wanted, rows = utc_now() - timedelta(days=PRIOR_OUTCOMES_DAYS), set(paths), []
    passed = skip.resolve() if skip else None
    for fingerprint, (run, record, stamp) in latest.items():
        if str(record.get("outcome") or "").lower() not in PRIOR_KEPT or stamp < since or run == passed:
            continue
        found = consolidated(run).get(fingerprint) or {}
        if found.get("file") in wanted:
            title = " ".join(str(found.get("title") or "").split())
            rows.append((stamp, f"- [{record['outcome']}] `{found['file']}:{found.get('line') or ''}` {title}: {record.get('reason') or ''}"))
    return [line for _, line in sorted(rows, key=lambda row: row[0], reverse=True)[:PRIOR_OUTCOMES_CAP]]


def write_prior_outcomes(review_dir: Path, repo: str, root: Path | None, paths: list[str]) -> None:
    """Record the run's repository in its `run.json` and write `PRIOR_OUTCOMES_FILE`, empty when no repository is known.
    The repository is OWNER/REPO `repo` (a PR's target), else the checkout `root`'s `upstream` remote, else its `origin`:
    upstream first, as a PR targets it, so a fork's self review and its PR review share a key."""
    key = repo.casefold()
    if not key and root is not None:
        with contextlib.suppress(GitError):
            key = next((remote_key(url) for name in ("upstream", "origin") if (url := remote_url(root, name))), "")
    lines = []
    if key:
        note_run(review_dir, **{REPO_KEY: key})
        lines = prior_outcomes(key, paths, prior_review_dir(review_dir))
    (review_dir / PRIOR_OUTCOMES_FILE).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def consolidated(run: Path) -> dict[str, dict]:
    """Fingerprint → finding from a finished run's `consolidation.json`, or {} when it has none."""
    try:
        items = json.loads((run / "consolidation.json").read_text(encoding="utf-8")).get("findings") or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(item.get("fingerprint")): item for item in items if isinstance(item, dict) and item.get("fingerprint")}
