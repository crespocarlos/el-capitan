"""Filesystem helpers shared by every tool: one durable write, one JSON read, one AGENTS.md setting read, and the
install's write sink (`Writes`)."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from crew.lib.markdown import FENCED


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
    """The value of the first `<name>: <value>` line outside a fenced code block in the `AGENTS.md` at
    `root`, or '' when absent.

    The reader of the plain-line settings a repository declares (`src/crew/AGENTS.md`).
    """
    try:
        text = (root / "AGENTS.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = re.search(rf"^{re.escape(name)}:[ \t]*(\S.*?)[ \t]*$", FENCED.sub("", text), re.M | re.I)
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
        return read_json_object(Path.home() / ".agent" / "install-manifest.json").get("venv") or {}
    except ValueError:
        return {}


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
