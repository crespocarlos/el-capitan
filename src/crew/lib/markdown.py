"""The one markdown reader and writer: CommonMark blocks (markdown-it-py), frontmatter, and documents of sections.

markdown-it-py loads on the first block parse only. A Cursor rule's frontmatter is not YAML, so a rule reads
`frontmatter_text`; PyYAML loads only in `frontmatter`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache, lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

FRONTMATTER = re.compile(r"\A---\n(.*?\n)?---(?:\n|\Z)", re.S)
FRONTMATTER_FENCE = "---\n"
RULE = "\n---\n\n"  # what separates a package's sections
FENCE_MARKS = ("```", "~~~")
LINE_END = re.compile(r"(?<=\n)")


@dataclass
class Section:
    """One part of a document: a heading line (empty when the body carries its own) and its body."""

    heading: str
    body: str


@dataclass
class Heading:
    """An ATX heading as the parser reads it: its 0-based line, its level and its words."""

    line: int
    level: int
    words: str


@dataclass
class Fence:
    """A fenced code block: its info string, its body, and its lines `[start, end)`, the delimiters included."""

    info: str
    body: str
    start: int
    end: int


def render(parts: list[Section], separator: str | None = RULE, lead: bool = True) -> str:
    """The non-empty parts after (or, without `lead`, between) `separator`s; `None` writes them as `sections` read them."""
    if separator is None:
        return "".join(f"{part.heading}\n{part.body}" if part.heading else part.body for part in parts)
    written = [f"{part.heading}\n\n{part.body}" if part.heading else part.body for part in parts if part.body]
    return "".join(separator + text for text in written) if lead else separator.join(written)


@cache
def parser() -> MarkdownIt:
    """CommonMark's block rules for fences and ATX headings; no HTML blocks, so a heading after `<guidance …>` opens."""
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark").disable(["inline", "text_join", "html_block", "table", "reference", "hr", "lheading"])


@lru_cache(maxsize=64)
def blocks(text: str) -> tuple[Token, ...]:
    """The block tokens of `text`, parsed once per text."""
    return tuple(parser().parse(text))


def lines_of(text: str) -> list[str]:
    """The lines as markdown-it numbers them, each with its newline."""
    return LINE_END.split(text)


def atx_headings(text: str) -> list[Heading]:
    """The top-level ATX headings, in order."""
    if "#" not in text:
        return []
    tokens = blocks(text)
    return [
        Heading(token.map[0], len(token.markup), tokens[index + 1].content)
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.level == 0 and token.markup.startswith("#") and token.map
    ]


def heading_words(line: str) -> str:
    """The words of one ATX heading line, without its indent and `#` marks; "" when it is not a heading."""
    found = atx_headings(line)
    return found[0].words if found else ""


def heading_lines(text: str, level: int | None = None) -> list[int]:
    """The 0-based numbers of the top-level ATX heading lines, of `level` alone when given."""
    return [found.line for found in atx_headings(text) if level in (None, found.level)]


def headings(text: str) -> list[str]:
    """The top-level ATX heading lines, in order."""
    lines = lines_of(text)
    return [lines[number].rstrip("\n") for number in heading_lines(text)]


def sections(text: str, level: int = 2) -> list[Section]:
    """The text split at its top-level ATX headings of `level`; the text before the first is a section with no heading."""
    starts = heading_lines(text, level)
    lines = lines_of(text)
    ends = [*starts, len(lines)]
    found = [Section("", "".join(lines[: ends[0]]))]
    found += [Section(lines[start].rstrip("\n"), "".join(lines[start + 1 : end])) for start, end in zip(starts, ends[1:], strict=True)]
    return [part for part in found if part.heading or part.body]


def runs_off_the_end(found: Fence, line_count: int) -> bool:
    """True for a fence with no closing marker that markdown-it runs to the end of the document."""
    body_lines = found.body.count("\n") + (bool(found.body) and not found.body.endswith("\n"))
    return found.end == line_count and body_lines == found.end - found.start - 1


def fences(text: str) -> list[Fence]:
    """Every closed fenced code block, nested ones included, in order; an unclosed one hides nothing (fails closed)."""
    if not any(mark in text for mark in FENCE_MARKS):
        return []
    line_count = text.count("\n") + (not text.endswith("\n"))
    found = [Fence(token.info.strip(), token.content, *token.map) for token in blocks(text) if token.type == "fence" and token.map]
    return [block for block in found if not runs_off_the_end(block, line_count)]


def fence(body: str, info: str = "", ticks: int = 3) -> str:
    """`body` in a fence of `ticks` backticks, the info string on the opener."""
    marker = "`" * ticks
    return f"{marker}{info}\n{body}\n{marker}"


def fenced_blocks(text: str, info: str | None = None) -> list[str]:
    """The bodies of the fenced code blocks, in order; with `info`, only those whose info string it is."""
    return [found.body for found in fences(text) if info is None or found.info == info]


def fence_lines(text: str) -> set[int]:
    """The 0-based numbers of the lines inside fenced blocks, delimiters included."""
    return {number for found in fences(text) for number in range(found.start, found.end)}


def blank_fences(text: str) -> str:
    """The text with every fenced line's characters as spaces: offsets and line numbers stay put."""
    inside = fence_lines(text)
    if not inside:
        return text
    return "".join(re.sub(r"[^\n]", " ", line) if number in inside else line for number, line in enumerate(lines_of(text)))


def plural(count: int, noun: str) -> str:
    """`1 duplicate`, `2 duplicates`."""
    return f"{count} {noun}{'' if count == 1 else 's'}"


def frontmatter_text(text: str) -> tuple[str | None, str]:
    """`(block, "")`, the text between the opening and closing `---`, or `(None, why)` when missing or unclosed."""
    if not text.startswith(FRONTMATTER_FENCE):
        return None, "add YAML frontmatter at the start of the file"
    found = FRONTMATTER.match(text)
    return (found.group(1) or "", "") if found else (None, "close YAML frontmatter")


def after_frontmatter(text: str) -> str:
    """The text after its frontmatter block; the whole text when it has none."""
    found = FRONTMATTER.match(text)
    return text[found.end() :] if found else text


def with_frontmatter(block: str, body: str) -> str:
    """`block` (newline-ended lines) between `---` lines, then `body`."""
    return f"{FRONTMATTER_FENCE}{block}{FRONTMATTER_FENCE}{body}"


def frontmatter(text: str) -> tuple[dict | None, str]:
    """`(fields, "")`, the YAML frontmatter as a map, or `(None, why)`."""
    block, error = frontmatter_text(text)
    if block is None:
        return None, error
    import yaml

    try:
        fields = yaml.safe_load(block)
    except yaml.YAMLError as problem:
        return None, f"frontmatter is not YAML: {str(problem).splitlines()[0]}"
    return (fields, "") if isinstance(fields, dict) else (None, "frontmatter is not a YAML map")
