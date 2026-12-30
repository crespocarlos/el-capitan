"""Cutting a diff between several reviewers of one lens (`split` in `personas.json`): whole files, in diff order, so a
test stays beside its source and every file reaches exactly one of them."""

from __future__ import annotations

MAX_PIECES = 6  # a larger diff gets larger pieces, never more reviewers


def added_lines(text: str) -> int:
    """The added lines of one file's diff: what a conventions check has to read one by one."""
    return sum(line.startswith("+") and not line.startswith("+++ ") for line in text.split("\n"))


def pieces(files: dict[str, str], limit: int) -> list[list[str]]:
    """The paths of `files` (path to its diff) in runs of about `limit` added lines, at most `MAX_PIECES`; a file is
    never cut, so one over the limit fills a piece alone."""
    sizes = {path: added_lines(text) for path, text in files.items()}
    room = max(limit, -(-sum(sizes.values()) // MAX_PIECES))
    while len(found := filled(sizes, room)) > MAX_PIECES:
        room += limit
    return found


def filled(sizes: dict[str, int], room: int) -> list[list[str]]:
    """The paths in order, a new run started when the next file would take the current one past `room`."""
    found: list[list[str]] = []
    used = 0
    for path, size in sizes.items():
        if not found or used + size > room and used:
            found.append([])
            used = 0
        found[-1].append(path)
        used += size
    return found
