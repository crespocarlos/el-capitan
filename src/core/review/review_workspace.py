"""Where a review writes its artifacts, and what it read, identified by content.

`~/.agent/reviews/<repo>` (a home every harness's sandbox reads; `elcap gc` prunes it), checked by trying the write.
Each changed file is
hashed as a git blob id in Python, so two rounds at the same `HEAD` still differ by content; a missing
file records `None`, which equals only `None`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from core.review.review_records import JOURNAL, owner, read_journal
from core.review.review_status import REVIEW_FILE
from lib.files import parse_stamp, utc_now
from lib.git import GitError, base_ref, fork_point, head_sha, merge_base, output, remote_url, repo_name_from_url, rev_parse, slug_from_url
from lib.runtime import RuntimePaths

MANIFEST_FILE = "manifest.json"
PRIOR_OUTCOMES_FILE = "prior-outcomes.md"  # the prior-outcome lines prepare writes and every persona package carries
PR_CONTRACT_FILE = "pr-contract.md"  # a PR review's title, description and links, which every persona package carries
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


def review_dir(repo: str | None = None, paths: RuntimePaths | None = None) -> Path:
    """Create and return a new review directory, `<reviews>/<repo>/<stamp>` (`RuntimePaths.reviews`)."""
    base = (paths or RuntimePaths.default()).reviews / (repo or "review")
    chosen = _try(base)
    if chosen is None:
        raise OSError(f"no writable review directory under {base}")
    return chosen


def claim(path: Path, mode: str, repo: str | None, target: str = "") -> None:
    """Write the run's `run.json`: its mode, repository, creation time and `target` (`ledger_target`'s key)."""
    record = {
        "mode": mode,
        "repo": repo or None,
        "target": target or None,
        "created": datetime.now().isoformat(timespec="seconds"),
        "tool": "elcap review-findings review-dir",
    }
    (path / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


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
    """The directory name of OWNER/REPO under the reviews home, case-folded as a close's or a review's target is, so a
    writer and a reader agree on a case-sensitive file system."""
    return repo.split("/")[-1].casefold()


def repo_reviews(repo: str, paths: RuntimePaths | None = None) -> Path:
    """`<reviews>/<name>` of OWNER/REPO: its PR reviews, their `outcomes.jsonl`, and the closes' records."""
    return (paths or RuntimePaths.default()).reviews / repo_name(repo)


def claimed_by(keep: Callable[[dict], bool], *also: Path, paths: RuntimePaths | None = None) -> list[Path]:
    """The review directories whose `run.json` record `keep` accepts, under the reviews home or among the `also` run.json
    paths, oldest first by name (the creation stamp); an unreadable `run.json` is not one."""
    runtime = paths or RuntimePaths.default()
    found = set()
    for path in [*runtime.reviews.glob("*/*/run.json"), *also]:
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
    """The id git gives a path's current content: a file's or a symlink's blob, a submodule's checked-out commit; None
    when it is not there."""
    try:
        if path.is_dir() and not path.is_symlink():
            return head_sha(path) if (path / ".git").exists() else None
        raw = os.fsencode(path.readlink()) if path.is_symlink() else path.read_bytes()
    except (OSError, GitError):
        return None
    header = b"blob %d\0" % len(raw)
    return hashlib.sha1(header + raw).hexdigest()


def manifest(root: Path, paths: list[str], staged: bool = False) -> dict:
    """The blob id of each changed path that exists, in the working tree or, `staged`, in the index, and the checkout root."""
    if staged:
        rows = output(root, ["--literal-pathspecs", "ls-files", "--stage", "-z", "--", *paths]).split("\0") if paths else []
        entries = [row.partition("\t") for row in rows if row]
        return {"root": str(root.resolve()), "files": {path: entry.split()[1] for entry, _, path in entries if entry.endswith(" 0")}}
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


def ran_light(run: Path) -> bool:
    """Whether the run's `assemble.json` records a light tier."""
    try:
        return bool(json.loads((run / "assemble.json").read_text(encoding="utf-8")).get("light"))
    except (OSError, ValueError, AttributeError):
        return False


def finished_prior(review_dir: Path, target: str, report: str, full_only: bool = False) -> Path | None:
    """The newest earlier run of the same `target` whose `report` file exists (a finished review) and that recorded a
    manifest, or None: the round a follow-up review is measured from. With `full_only`, one that did not run light:
    the review the drift of light rounds is measured from."""
    parent = review_dir.parent
    if not target or not parent.is_dir():
        return None
    names = sorted((entry for entry in parent.iterdir() if entry.is_dir() and entry.name.isdigit() and entry.name < review_dir.name), reverse=True)
    for candidate in names:
        finished = (candidate / report).is_file() and (candidate / MANIFEST_FILE).is_file() and read_run(candidate).get("target") == target
        if finished and not (full_only and ran_light(candidate)):
            return candidate
    return None


def changed_since(root: Path, prior: Path, paths: list[str]) -> list[str]:
    """Of `paths`, those whose content differs from what the `prior` round's manifest recorded (a path it did not
    record counts as changed)."""
    same = unchanged_since(root, manifest(root, paths), read(prior) or {})
    return [path for path in paths if path not in same]


def finished(root: Path, branch: str, paths: RuntimePaths | None = None) -> list[dict]:
    """The manifests of the finished reviews of the checkout `root` on `branch`, newest first; one that names no branch
    is none of them."""
    parent, at = (paths or RuntimePaths.default()).reviews / root.name, str(root.resolve())
    seen = [read(run) or {} for run in sorted(parent.glob("[0-9]*"), reverse=True) if (run / REVIEW_FILE).is_file()] if branch else []
    return [each for each in seen if (each.get("root"), each.get("branch")) == (at, branch)]


def lasting_base(root: Path, base: str) -> str:
    """`base` in a form that names the same start after later commits: another branch or a tag by its name, which may be
    rebased, and what moves with this branch (`HEAD~2`, the branch itself) as the commit it is now."""
    if not base:
        return ""
    name, own = (output(root, ["rev-parse", "--symbolic-full-name", ref]).strip() for ref in (base, "HEAD"))
    return base if name.startswith("refs/") and name != own else rev_parse(root, f"{base}^{{commit}}")


def not_reviewed(root: Path, branch: str, paths: RuntimePaths | None = None) -> list[str]:
    """The tracked files `branch`, checked out at `root`, changes whose content is not what the last finished review that
    read them saw, [] when it has no review: a review of the staged files alone leaves what earlier ones read reviewed.
    They are counted from the base the last review of the whole branch was given, else (none given, or it is gone)
    from the fork point."""
    reviews = finished(root, branch, paths)
    if not reviews:
        return []
    start, base = "", next((str(each["base"]) for each in reviews if "base" in each), "")
    if base:
        with contextlib.suppress(GitError):
            start = merge_base(root, base)
    start = start or fork_point(root, base_ref(root))
    changed = output(root, ["diff", "--name-only", "--no-renames", "--diff-filter=d", "-z", start, "--"]).split("\0")
    read_as = {path: next((files[path] for each in reviews if path in (files := each.get("files") or {})), "") for path in changed if path}
    return [path for path, identifier in read_as.items() if blob_id(root / path) != identifier]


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
    (`run_key`), in the repository's journal under the reviews home."""
    runtime = paths or RuntimePaths.default()
    loose = runtime.reviews / repo_name(key) / JOURNAL
    return [(run, record) for record in read_journal(loose) if run_key(run := owner(loose, record)) == key]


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


def write_prior_outcomes(review_dir: Path, repo: str, root: Path | None, paths: list[str], round_repeated: bool = True) -> None:
    """Record the run's repository in its `run.json` and write `PRIOR_OUTCOMES_FILE`, empty when no repository is known.
    The repository is OWNER/REPO `repo` (a PR's target), else the checkout `root`'s `upstream` remote, else its `origin`:
    upstream first, as a PR targets it, so a fork's self review and its PR review share a key. The newest earlier round
    is left out when the package repeats it (`round_repeated`: self and changes reviews); a PR review does not, so its
    decisions stay here."""
    key = repo.casefold()
    if not key and root is not None:
        with contextlib.suppress(GitError):
            key = next((remote_key(url) for name in ("upstream", "origin") if (url := remote_url(root, name))), "")
    lines = []
    if key:
        note_run(review_dir, **{REPO_KEY: key})
        lines = prior_outcomes(key, paths, prior_review_dir(review_dir) if round_repeated else None)
    (review_dir / PRIOR_OUTCOMES_FILE).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def consolidated(run: Path) -> dict[str, dict]:
    """Fingerprint → finding from a finished run's `consolidation.json`, or {} when it has none."""
    try:
        items = json.loads((run / "consolidation.json").read_text(encoding="utf-8")).get("findings") or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(item.get("fingerprint")): item for item in items if isinstance(item, dict) and item.get("fingerprint")}
