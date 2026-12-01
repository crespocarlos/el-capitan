"""Encode and decode the single-line notes used for collapsed deleted files."""

from __future__ import annotations

import json
import re

DELETION_NOTE = re.compile(
    r'^# (?P<path>"(?:[^"\\]|\\.)*"|.+): deleted, -(?P<removed>\d+) lines omitted '
    r"\((?P<ids>[^)]*)\); read it only if it matters$"
)
CONTROL_CHAR_LIMIT = 32


def is_note_shaped(line: str) -> bool:
    """Whether a line claims to be a deletion note, well-formed or not."""
    return line.startswith("# ") and ": deleted, -" in line and "lines omitted (" in line


def encode_path(path: str) -> str:
    """Quote a path when its literal form cannot safely occupy one note line."""
    if any(char in '"\\' or ord(char) < CONTROL_CHAR_LIMIT or len(char.splitlines()) > 1 for char in path):
        return json.dumps(path, ensure_ascii=True)
    return path


def decode_path(path: str) -> str:
    """Decode a JSON-quoted path, leaving ordinary paths unchanged."""
    if path.startswith('"') and path.endswith('"'):
        try:
            value = json.loads(path)
        except json.JSONDecodeError:
            return path
        return value if isinstance(value, str) else path
    return path


def deletion_note(path: str, removed: int, ids: list[str]) -> str:
    """Render one deletion note with a safe, complete identity."""
    return f"# {encode_path(path)}: deleted, -{removed} lines omitted ({', '.join(ids)}); read it only if it matters"


def parse_deletion_note(line: str) -> tuple[str, int, list[str]] | None:
    """Parse one deletion note and decode its path."""
    match = DELETION_NOTE.fullmatch(line)
    if not match:
        return None
    ids = [item.strip() for item in match.group("ids").split(",")]
    if any(not item for item in ids):
        return None
    return decode_path(match.group("path")), int(match.group("removed")), ids


def removed_count(path: str, ids: object, by_id: dict[str, dict]) -> tuple[int, list[str]]:
    """The removed-line total and the hunk IDs of a deleted file; ValueError names the first defect in its hunks.json record."""
    if not isinstance(ids, list) or any(not isinstance(item, str) for item in ids):
        raise ValueError(f"hunks.json deleted file {path} has missing or non-list hunkIds")
    if not ids or len(set(ids)) != len(ids):
        raise ValueError(f"hunks.json deleted file {path} has empty or duplicate hunkIds: {ids!r}")
    missing = [item for item in ids if item not in by_id]
    if missing:
        raise ValueError(f"hunks.json deleted file {path} references missing hunk IDs: {', '.join(missing)}")
    counts = [by_id[item].get("deletions") for item in ids]
    invalid = [item for item, count in zip(ids, counts, strict=True) if not isinstance(count, int) or isinstance(count, bool)]
    if invalid:
        raise ValueError(f"hunks.json deleted file {path} references hunks with non-integer deletions: {', '.join(invalid)}")
    return sum(counts), ids  # type: ignore[arg-type]
