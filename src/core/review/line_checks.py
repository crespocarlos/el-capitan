"""The style rules a script can read off a TypeScript diff: likely breaches on the added lines, listed in a package for
its reviewer to confirm (`line_checks` in `personas.json`). It reads hunks, not whole files, so it can misread; it never
raises a finding itself."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from core.review.review_parse import parse

CODE = re.compile(r"\.[cm]?[jt]sx?$")
BRACES = "Braces on every `if`, `else` and loop"
TERNARY = "No chained ternaries"
DESCRIBE = "`describe` title is not a string"
SKILL = "typescript"
SOURCES = {BRACES: SKILL, TERNARY: SKILL, DESCRIBE: ""}  # the skill that states each rule; "" for a sibling convention

HIDDEN = re.compile(r"//[^\n]*|/\*.*?(?:\*/|\Z)|^[ \t]*\*[^\n]*|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`", re.S | re.M)
HEADED = re.compile(r"(?<![\w.$])(?:if|for|while)\s*(?:await\s*)?\(")
ELSE = re.compile(r"(?<![\w.$])else\b(?!\s*(?:\{|if\b))(?=\s*\S)")
TITLE = re.compile(r"(?<![\w.$])describe(?:\.(?:only|skip))?\(\s*(?=[A-Za-z_$])")
NEW_STATEMENT = re.compile(r"\s*(?:const|let|var|return|export|if|throw)\b")
OPENS, CLOSES = "([{", ")]}"


@dataclass(frozen=True)
class Hit:
    """A likely breach: the file, its line, and the rule, which titles the finding."""

    file: str
    line: int
    rule: str


def masked(text: str) -> str:
    """`text` with its comments and strings blanked, every offset and line kept; a string keeps its quotes."""

    def blank(found: re.Match[str]) -> str:
        held = found.group()
        inside = re.sub(r"[^\n]", " ", held)
        return held[0] + inside[1:-1] + held[-1] if held[0] in "'\"`" else inside

    return HIDDEN.sub(blank, text)


def closing(text: str, start: int) -> int:
    """The offset after the bracket that closes the one opened just before `start`; -1 when the hunk ends first."""
    depth = 1
    for index in range(start, len(text)):
        depth += (text[index] in OPENS) - (text[index] in CLOSES)
        if not depth:
            return index + 1
    return -1


def unbraced(text: str) -> Iterator[int]:
    """Where an `if`, `else`, `for` or `while` has a body without braces (`do … while (…);` has none)."""
    for found in HEADED.finditer(text):
        after = text[end:].lstrip() if (end := closing(text, found.end())) > 0 else ""
        if after and after[0] not in "{;":
            yield found.start()
    for found in ELSE.finditer(text):
        yield found.start()


def is_ternary(text: str, index: int) -> bool:
    """Whether the `?` at `index` is a conditional operator: not `?.`, `??` or an optional `?:`, `?)` or `?,`."""
    return text[index - 1 : index] != "?" and text[index + 1 : index + 2] != "?" and not re.match(r"\?(?:\.\D|\s*[:),;=\]])", text[index : index + 40])


def chained(text: str) -> Iterator[int]:
    """Where a second conditional operator opens in one expression, at the same bracket depth; a conditional type
    (`extends`) is the only way to write its branches, so it is left out."""
    seen = [0]  # per open bracket, the ternaries of its current expression
    typed = [False]
    for index, char in enumerate(text):
        if char in OPENS:
            seen.append(0)
            typed.append(False)
        elif char in CLOSES and len(seen) > 1:
            seen.pop()
            typed.pop()
        elif char in ";," or (char == "\n" and NEW_STATEMENT.match(text, index + 1)):
            seen[-1], typed[-1] = 0, False
        elif char == "e" and re.match(r"extends\b", text[index : index + 8]) and not text[index - 1 : index].isalnum():
            typed[-1] = True
        elif char == "?" and is_ternary(text, index) and not typed[-1]:
            seen[-1] += 1
            if seen[-1] == 2:  # noqa: PLR2004 - the second one makes the chain; a third belongs to the same breach
                yield index


def titled(text: str) -> Iterator[int]:
    """Where a `describe` takes an identifier instead of a string."""
    for found in TITLE.finditer(text):
        yield found.start()


CHECKS = {BRACES: unbraced, TERNARY: chained, DESCRIBE: titled}


def line_hits(diff: str) -> list[Hit]:
    """Each likely breach on an added line of a unified diff's JavaScript or TypeScript files, in diff order."""
    found: set[Hit] = set()
    order: dict[str, int] = {}
    for hunk in parse(diff)["hunks"]:
        order.setdefault(hunk["file"], len(order))
        rows = [row for row in hunk["lines"] if row["t"] in {"+", " "}] if CODE.search(hunk["file"]) else []
        text = masked("\n".join(row["s"] for row in rows))
        for rule, check in CHECKS.items():
            for offset in check(text):
                row = rows[text.count("\n", 0, offset)]
                if row["t"] == "+":
                    found.add(Hit(hunk["file"], row["n"], rule))
    return sorted(found, key=lambda hit: (order[hit.file], hit.line, hit.rule))
