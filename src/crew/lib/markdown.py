"""Markdown structure in one place: fenced code blocks and frontmatter read, documents of sections written.

`frontmatter` parses the block with PyYAML (agents and skills are YAML); a Cursor rule's frontmatter is
not YAML (`globs: **/*.ts`), so a rule reads `frontmatter_text`. PyYAML loads only when asked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

FENCED = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.M | re.S)  # group 1: the info string; 2: the body
FRONTMATTER = re.compile(r"\A---\n(.*?\n)?---(?:\n|\Z)", re.S)
FENCE_OPENERS = ("```", "~~~")
RULE = "\n---\n\n"  # what separates a package's sections


@dataclass
class Section:
    """One part of a document: a heading line (empty when the body carries its own) and its body."""

    heading: str
    body: str


def render(parts: list[Section], separator: str | None = RULE) -> str:
    """The one writer of documents of sections: each opens with `separator`, its heading set off by a blank line, and
    an empty body drops it; with `separator=None` the parts are written as `sections` read them (a round trip)."""
    if separator is None:
        return "".join(f"{part.heading}\n{part.body}" if part.heading else part.body for part in parts)
    return "".join(f"{separator}{part.heading}\n\n{part.body}" if part.heading else f"{separator}{part.body}" for part in parts if part.body)


def sections(text: str, level: int = 2) -> list[Section]:
    """The text split at its level-`level` headings outside code fences: the text before the first heading is a
    section with an empty heading, and each heading line owns what follows it up to the next."""
    found, heading, body, fenced = [], "", [], False
    for line in text.splitlines(keepends=True):
        fenced = fenced != line.lstrip().startswith(FENCE_OPENERS)
        if not fenced and line.startswith("#" * level + " "):
            found.append(Section(heading, "".join(body)))
            heading, body = line.rstrip("\n"), []
        else:
            body.append(line)
    found.append(Section(heading, "".join(body)))
    return [part for part in found if part.heading or part.body]


def plural(count: int, noun: str) -> str:
    """`1 duplicate`, `2 duplicates`."""
    return f"{count} {noun}{'' if count == 1 else 's'}"


def fenced_blocks(text: str, info: str | None = None) -> list[str]:
    """The bodies of the fenced code blocks, in order; with `info`, only the blocks whose info string it is."""
    return [body for tag, body in FENCED.findall(text) if info is None or tag.strip() == info]


def frontmatter_text(text: str) -> tuple[str | None, str]:
    """`(block, "")`, the text between the opening and closing `---`, or `(None, why)` when missing or unclosed."""
    if not text.startswith("---\n"):
        return None, "add YAML frontmatter at the start of the file"
    found = FRONTMATTER.match(text)
    return (found.group(1) or "", "") if found else (None, "close YAML frontmatter")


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
