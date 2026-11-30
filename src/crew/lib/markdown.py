"""The one markdown reader and writer: CommonMark blocks (markdown-it-py), frontmatter, documents of sections, and
`fill`, the model-facing prose of a `<package>/prompts/*.md` template (Jinja2, `PackageLoader`, `StrictUndefined`).

markdown-it-py loads on the first block parse only, Jinja2 on the first fill. A Cursor rule's frontmatter is not YAML,
so a rule reads `frontmatter_text`; python-frontmatter's YAML handler loads only in `frontmatter` and `frontmatter_block`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache, lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jinja2 import Environment
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

FRONTMATTER = re.compile(r"\A---\n(.*?\n)?---(?:\n|\Z)", re.S)
FRONTMATTER_FENCE = "---\n"
FRONTMATTER_WIDTH = 1_000_000
RULE = "\n---\n\n"  # what separates a package's sections
FENCE_MARKS = ("```", "~~~")
LINE_END = re.compile(r"(?<=\n)")
LONE_CR = re.compile(r"\r(?!\n)")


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


def written(parts: list[Section]) -> list[str]:
    """Each part with a body: its heading, a blank line and the body; the body alone when it has no heading."""
    return [f"{part.heading}\n\n{part.body}" if part.heading else part.body for part in parts if part.body]


def render_document(parts: list[Section], separator: str = RULE) -> str:
    """The parts with a body, each after a `separator`: a package's sections, each after a `---` rule."""
    return "".join(separator + text for text in written(parts))


def render_joined(parts: list[Section], separator: str = RULE) -> str:
    """The parts with a body, with `separator` (a `---` rule by default) between them and nothing before the first."""
    return separator.join(written(parts))


def render_section(part: Section) -> str:
    """One part as `written` writes it; empty when it has no body."""
    return "".join(written([part]))


def render_spaced(parts: list[Section], blank_lines: int = 1) -> str:
    """Each part's heading directly on its body, the parts `blank_lines` empty lines apart, newline-ended; this layout
    owns every gap, so a body's trailing newlines are dropped and a part with neither heading nor body writes nothing."""
    texts = [text for part in parts if (text := "\n".join(filter(None, (part.heading, part.body.rstrip("\n")))))]
    return ("\n" * (blank_lines + 1)).join(texts) + "\n" if texts else ""


def render_round_trip(parts: list[Section]) -> str:
    """Every part as `sections` reads it: the heading line, then the body as is; a part with no body keeps its heading."""
    return "".join(f"{part.heading}\n{part.body}" if part.heading else part.body for part in parts)


@cache
def parser() -> MarkdownIt:
    """CommonMark's block rules for fences and ATX headings; no HTML blocks, so a heading after `<guidance …>` opens."""
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark").disable(["inline", "text_join", "html_block", "table", "reference", "hr", "lheading"])


@lru_cache(maxsize=64)
def blocks(text: str) -> tuple[Token, ...]:
    """The block tokens of `text`, parsed once per text; a lone `\\r` parses as a space, so token lines are `lines_of`'s."""
    return tuple(parser().parse(LONE_CR.sub(" ", text)))


def lines_of(text: str) -> list[str]:
    """The lines as markdown-it numbers them, each with its newline; a newline-ended text ends with an extra `""`."""
    return LINE_END.split(text)


def atx_headings(text: str) -> list[Heading]:
    """The top-level ATX headings, in order; a heading under the opener of a fence run to the end still counts (fails closed)."""
    if "#" not in text:
        return []
    tokens = blocks(without_stray_openers(text))
    return [
        Heading(token.map[0], len(token.markup), tokens[index + 1].content)
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.level == 0 and token.markup.startswith("#") and token.map
    ]


def headed(text: str, level: int = 2) -> list[tuple[str, Section]]:
    """Each section of `sections(text, level)` that has a heading, after its heading's words, from the one parse."""
    words = [found.words for found in atx_headings(text) if found.level == level]
    return list(zip(words, [part for part in sections(text, level) if part.heading], strict=True))


def headings(text: str) -> list[str]:
    """The top-level ATX heading lines, in order."""
    lines = lines_of(text)
    return [lines[found.line].rstrip("\n") for found in atx_headings(text)]


def sections(text: str, level: int = 2) -> list[Section]:
    """The text split at its top-level ATX headings of `level`; the text before the first is a section with no heading."""
    starts = [found.line for found in atx_headings(text) if found.level == level]
    lines = lines_of(text)
    ends = [*starts, len(lines)]
    found = [Section("", "".join(lines[: ends[0]]))]
    found += [Section(lines[start].rstrip("\n"), "".join(lines[start + 1 : end])) for start, end in zip(starts, ends[1:], strict=True)]
    return [part for part in found if part.heading or part.body]


def runs_off_the_end(found: Fence, line_count: int) -> bool:
    """True for a fence with no closing marker that markdown-it runs to the end of the document."""
    body_lines = found.body.count("\n") + (bool(found.body) and not found.body.endswith("\n"))
    return found.end == line_count and body_lines == found.end - found.start - 1


def split_fences(text: str) -> tuple[list[Fence], list[Fence]]:
    """`(closed, unclosed)`: every fenced code block, nested ones included, in order."""
    if not any(mark in text for mark in FENCE_MARKS):
        return [], []
    line_count = text.count("\n") + (not text.endswith("\n"))
    found = [Fence(token.info.strip(), token.content, *token.map) for token in blocks(text) if token.type == "fence" and token.map]
    unclosed = [block for block in found if runs_off_the_end(block, line_count)]
    return [block for block in found if block not in unclosed], unclosed


def fences(text: str) -> list[Fence]:
    """Every closed fenced code block, nested ones included, in order; a fence run to the end hides nothing (fails closed)."""
    return split_fences(without_stray_openers(text))[0]


def without_stray_openers(text: str) -> str:
    """The text with the opener of each fence run to the end as spaces, until none is left: the lines under it parse
    as markdown. A stray bare opener above other bare fences pairs with the next one, as CommonMark pairs it."""
    while openers := {block.start for block in split_fences(text)[1]}:
        text = "".join(blank(line) if number in openers else line for number, line in enumerate(lines_of(text)))
    return text


def blank(line: str) -> str:
    """The line with every character but its newline as a space."""
    return re.sub(r"[^\n]", " ", line)


def fence(body: str, info: str = "") -> str:
    """`body` in a fence one backtick longer than its longest backtick run (at least 3), the info string on the opener."""
    marker = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", body))])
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
    return "".join(blank(line) if number in inside else line for number, line in enumerate(lines_of(text)))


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
    """`(fields, "")`, the YAML frontmatter as a map (python-frontmatter's safe loader), or `(None, why)`."""
    block, error = frontmatter_text(text)
    if block is None:
        return None, error
    import yaml
    from frontmatter.default_handlers import YAMLHandler

    try:
        fields = YAMLHandler().load(block)
    except yaml.YAMLError as problem:
        return None, f"frontmatter is not YAML: {str(problem).splitlines()[0]}"
    return (fields, "") if isinstance(fields, dict) else (None, "frontmatter is not a YAML map")


def frontmatter_block(fields: dict) -> str:
    """`fields` as the block `with_frontmatter` takes: python-frontmatter's safe dump, keys in their order, one line
    per scalar (`FRONTMATTER_WIDTH`), so `task_status.status_of` reads the `status:` it wrote."""
    from frontmatter.default_handlers import YAMLHandler

    return YAMLHandler().export(fields, sort_keys=False, width=FRONTMATTER_WIDTH) + "\n"


@cache
def environment(package: str) -> Environment:
    """The Jinja2 environment over `<package>/prompts/`, shipped as package data, so an installed venv reads the same
    bytes as the checkout."""
    from jinja2 import Environment, PackageLoader, StrictUndefined

    # No autoescape: the output is Markdown a model reads, never HTML.
    return Environment(
        loader=PackageLoader(package, "prompts"),
        undefined=StrictUndefined,
        autoescape=False,  # noqa: S701
        keep_trailing_newline=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def fill(module: str, name: str, **values: object) -> str:
    """The template `prompts/<name>` beside `module` (the caller's `__name__`) with every `{{ field }}` set from `values`;
    an undefined field raises KeyError, nothing is escaped, and the file's final newline is not part of the text."""
    from jinja2 import UndefinedError

    try:
        return environment(module.rpartition(".")[0]).get_template(name).render(values)
    except UndefinedError as error:
        raise KeyError(str(error)) from error
