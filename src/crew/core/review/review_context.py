"""A PR's files at its head SHA: the changed ones, fetched at prepare (`head_step`, `head_listing`), and any unchanged one
a lens or the verifier asks for with `crew_review_head_read` (`review_verify`), kept under `head/context/` and recorded
in `head/context.json`. Nothing guesses which unchanged files matter: the reader that needs one names it.
"""

from __future__ import annotations

from pathlib import Path

from crew.core.review.review_head import FILES, fetch_head, summary

CONTEXT = "context"  # beside `files/`: the unchanged files a reader asked for, never a changed one
CONTEXT_FILE = "context.json"


def head_step(head: Path, found: dict, paths: list[str]) -> list[str]:
    """PR mode: the changed files at the head under `head/files/`; the summary part."""
    return ["head: " + summary(fetch_head(found["head_repo"], found["sha"], paths, head))]


def head_listing(chosen: Path) -> list[str]:
    """PR mode: each changed head file as `<path> (<n> lines)`, what excerpts may span."""
    files = chosen / "head" / FILES
    return [f"{path.relative_to(files).as_posix()} ({len(path.read_bytes().splitlines())} lines)" for path in sorted(files.rglob("*")) if path.is_file()]


def context_lines(review_dir: Path) -> str:
    """What every PR package says of the unchanged files: none are prefetched, and how to fetch one; "" outside PR mode."""
    if not (review_dir / "head").is_dir():
        return ""
    call = f'crew_review_head_read(review_dir="{review_dir}", paths=[...], reason=...)'
    return f"- None are prefetched. To read one, call `{call}`: it writes the file under `head/context/`.\n"


def head_file(review_dir: Path, path: str) -> Path | None:
    """`path` as held at the PR head: a changed file, else an unchanged one a reader fetched under `head/context/`."""
    for root in (review_dir / "head" / FILES, review_dir / "head" / CONTEXT):
        target = root / path
        if target.resolve().is_relative_to(root.resolve()) and target.is_file():
            return target
    return None
