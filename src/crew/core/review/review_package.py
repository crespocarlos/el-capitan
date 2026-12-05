"""A reviewer's evidence package, one page per call: `crew_package`.

Read with a file tool, a large package comes in pieces of the agent's own choosing and fails past the tool's size
limit. Pages here are cut between sections and diff files, and page 1 says what each one holds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from crew.lib.cli import ToolError

PAGE = 60_000  # bytes: under an MCP result's limit, and a package this size comes in one call
BOUNDARY = re.compile(r"(?m)^(?=# |diff --git )")


@dataclass
class Page:
    page: int
    pages: int
    contents: str  # page 1 of several: what each page holds
    text: str


def split(text: str) -> list[str]:
    """The text in pages of at most `PAGE` bytes; a block larger than that is cut between lines."""
    pages, current = [], ""
    for block in BOUNDARY.split(text):
        for part in [block] if len(block.encode()) <= PAGE else block.splitlines(keepends=True):
            if current and len((current + part).encode()) > PAGE:
                pages.append(current)
                current = ""
            current += part
    return [*pages, current] if current else pages


def named(page: str) -> str:
    """The sections and diff files that start on a page."""
    names = [line.rpartition(" b/")[2] if line.startswith("diff ") else line[2:60] for line in page.splitlines() if line.startswith(("# ", "diff --git "))]
    return "; ".join(names) or "(continued)"


def package(review_dir: Path, lens: str, page: int = 1) -> Page:
    """Your review package, a page at a time. Start with page 1; it lists what the other pages hold.

    Args:
        review_dir: the review run's directory, as your dispatch prompt gives it
        lens: your lens, such as general or architecture
        page: which page, from 1
    """
    path = review_dir / f"{lens}.in.md"
    if not re.fullmatch(r"[a-z-]+", lens) or not path.is_file():
        found = ", ".join(sorted(item.name.removesuffix(".in.md") for item in review_dir.glob("*.in.md"))) or "none"
        raise ToolError("usage", f"no package for {lens} in {review_dir}", "lens", f"packages there: {found}", 2)
    pages = split(path.read_text(encoding="utf-8"))
    if not 1 <= page <= len(pages):
        raise ToolError("usage", f"page {page} of {len(pages)}", "page", f"pass 1 to {len(pages)}", 2)
    contents = "\n".join(f"{number}: {named(part)}" for number, part in enumerate(pages, 1)) if page == 1 and len(pages) > 1 else ""
    return Page(page, len(pages), contents, pages[page - 1])
