"""Filesystem helpers and the on-disk stamp shared by every tool: one durable write, one JSON read, one transcript's
first user line, one AGENTS.md
setting read, the install's write sink (`Writes`), and the one UTC stamp tools write (PROGRESS.md, locks and run
records), with the parser that also reads legacy local stamps."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from crew.lib import git
from crew.lib.markdown import blank_fences
from crew.lib.runtime import RuntimePaths

UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# Local time, written before the UTC stamp (with seconds by tools, without by hand); read, never written.
LEGACY_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")
MINUTE = 60  # seconds in a minute
HOUR_MINUTES = 60
DAY_MINUTES = 24 * HOUR_MINUTES


class Writes:
    """Every change install makes under HOME. With `dry`, each one is printed as `  [dry-run] <verb> <path>` instead of
    made, and remembered, so a later check on the same run (a folder left empty, a parent still missing) sees the
    planned state: the dry run takes the real install's code path with only the writes off."""

    def __init__(self, dry: bool = False) -> None:
        self.dry = dry
        self.gone: set[Path] = set()
        self.made: set[Path] = set()

    def plan(self, line: str, path: Path, gone: bool) -> None:
        print(f"  [dry-run] {line}")
        (self.gone if gone else self.made).add(path)

    def removed(self, path: Path) -> bool:
        return any(part in self.gone for part in (path, *path.parents))

    def lexists(self, path: Path) -> bool:
        return path in self.made or (os.path.lexists(path) and not self.removed(path))

    def empty(self, directory: Path) -> bool:
        return not any(entry.parent == directory for entry in self.made) and all(self.removed(entry) for entry in directory.iterdir())

    def write(self, path: Path, text: str) -> None:
        if self.dry:
            same = path.is_file() and path.read_text(encoding="utf-8") == text
            self.plan(f"write {path}{' (unchanged)' if same else ''}", path, gone=False)
        else:
            atomic_write(path, text)

    def symlink(self, path: Path, target: str) -> None:
        if self.dry:
            self.plan(f"link {path} -> {target}", path, gone=False)
        else:
            path.symlink_to(target)

    def mkdir(self, path: Path) -> None:
        if self.dry:
            if not self.lexists(path):
                self.plan(f"mkdir {path}", path, gone=False)
        else:
            path.mkdir(parents=True, exist_ok=True)

    def unlink(self, path: Path) -> None:
        if self.dry:
            self.plan(f"delete {path}", path, gone=True)
        else:
            path.unlink()

    def rmdir(self, path: Path) -> None:
        if self.dry:
            self.plan(f"delete {path} (left empty)", path, gone=True)
        else:
            path.rmdir()

    def rmtree(self, path: Path) -> None:
        if self.dry:
            self.plan(f"delete {path} and everything in it", path, gone=True)
        else:
            shutil.rmtree(path)


REAL = Writes()  # makes every change; it keeps no state


def agents_setting(root: Path, name: str) -> str:
    """The value of the first `<name>: <value>` line outside fences in `root`'s `AGENTS.md`, or ''."""
    try:
        text = (root / "AGENTS.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = re.search(rf"^{re.escape(name)}:[ \t]*(\S.*?)[ \t]*$", blank_fences(text), re.M | re.I)
    return found.group(1) if found else ""


def atomic_write(path: Path, content: str) -> None:
    """Write a file via a sibling temp file, flushed and fsynced before the rename.

    The fsync is the point: a memory unit, an index, and a review report are written once and
    read by a later step, so a crash between write and rename must not leave the short file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def checkout() -> Path:
    """The el-capitan checkout: the tree this package runs from (`uv run`), else the one ~/.agent/venv was built from."""
    here = Path(__file__).resolve().parents[3]
    return here if (here / "install.sh").is_file() else Path(installed_venv().get("checkout") or here)


def installed_venv() -> dict:
    """The `venv` record of ~/.agent/install-manifest.json (its checkout and revision); {} without one."""
    try:
        return read_json_object(RuntimePaths.default().agent / "install-manifest.json").get("venv") or {}
    except ValueError:
        return {}


def stale_install(venv: dict) -> str:
    """`stale: run <install command>` when the HEAD of the checkout recorded in `venv` (an `installed_venv` record)
    moved past the revision installed from it; "" when they match or either is unknown. The venv is a copy, not an
    editable install, so a pull or a commit reaches the tools and hooks only through a re-install."""
    path, served = venv.get("checkout"), str(venv.get("revision") or "")[:12]
    if not path or not served or not Path(path).is_dir():
        return ""
    try:
        head = git.head_sha(Path(path))
    except git.GitError:
        return ""
    return "" if head.startswith(served) else f"stale: run bash {path}/install.sh"


def first_user_line(path: Path) -> str | None:
    """The raw first user line of a transcript (`type` or `role` `user`), "" when the file has none yet, None when it
    cannot be read."""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and "user" in (item.get("type"), item.get("role")):
                    return line
    except OSError:
        return None
    return ""


def read_json_object(path: Path, key: str | None = None) -> dict:
    """A JSON object (carrying a `key` list when one is named), or ValueError naming the file."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must be a JSON object")
    if key is not None and not isinstance(payload.get(key), list):
        raise ValueError(f"{path} has no {key!r} list")
    return payload


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_stamp(moment: datetime | float | None = None) -> str:
    """`YYYY-MM-DDTHH:MM:SSZ` for `moment` (an aware datetime or epoch seconds), default now."""
    if moment is None:
        moment = utc_now()
    elif not isinstance(moment, datetime):
        moment = datetime.fromtimestamp(moment, UTC)
    return moment.astimezone(UTC).strftime(UTC_FORMAT)


def utc_iso() -> str:
    """Now as an ISO 8601 string with an offset, which `datetime.fromisoformat` reads on Python 3.9."""
    return utc_now().isoformat()


def utc_date() -> str:
    return utc_now().strftime("%Y-%m-%d")


def ago(seconds: float) -> str:
    """A duration as `5m`, `3h` or `2d`."""
    minutes = max(0, int(seconds // MINUTE))
    if minutes < HOUR_MINUTES:
        return f"{minutes}m"
    return f"{minutes // HOUR_MINUTES}h" if minutes < DAY_MINUTES else f"{minutes // DAY_MINUTES}d"


def parse_stamp(text: str) -> datetime | None:
    """Aware UTC from a UTC stamp, a legacy local `YYYY-MM-DD HH:MM[:SS]` stamp, or an offset ISO string; else None."""
    text = text.strip()
    try:
        return datetime.strptime(text, UTC_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        pass
    for legacy in LEGACY_FORMATS:
        try:
            return datetime.strptime(text, legacy).astimezone(UTC)
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None
