"""The words of a shfmt syntax tree as the shell reads them: quotes removed and their content kept, backslash escapes and
`$'...'` decoded, and for each word the variant with its possibly-empty expansions removed."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

Node = dict[str, Any]


@dataclass
class Word:
    """`t` its text, `q` whether any of it was quoted, `e` the text without the expansions that may expand to nothing
    (None: no such variant, `t` stands)."""

    t: str
    q: bool = False
    e: str | None = None


def unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "" if m.group(1) == "\n" else m.group(1), text, flags=re.DOTALL)


def dq_unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "" if m.group(1) == "\n" else m.group(1) if m.group(1) in '$`"\\' else "\\" + m.group(1), text, flags=re.DOTALL)


def ansi(text: str) -> str:
    """The text of `$'...'`: `\\n`, `\\t`, `\\xHH` and octal escapes decoded, any other escape its own character."""

    def decode(match: re.Match[str]) -> str:
        c = match.group(1)
        if c == "n":
            return "\n"
        if c == "t":
            return "\t"
        if re.search(r"^x.", c):
            return chr(int(c[1:], 16))
        if re.search(r"^[0-7]+$", c):
            return chr(int(c, 8))
        return c

    return re.sub(r"\\(x[0-9a-fA-F]{1,2}|[0-7]{1,3}|.)", decode, text, flags=re.DOTALL)


def substitutions(node: object) -> Iterator[Node]:
    """Command and process substitutions, outermost first; their own bodies are walked as payloads."""
    if isinstance(node, dict):
        if node.get("Type") in ("CmdSubst", "ProcSubst"):
            yield node
        else:
            for value in node.values():
                yield from substitutions(value)
    elif isinstance(node, list):
        for value in node:
            yield from substitutions(value)


class Source:
    """The parsed text, sliced by shfmt's byte offsets."""

    def __init__(self, text: str) -> None:
        self.data = text.encode("utf-8", "replace")

    def raw(self, node: Node) -> str:
        return self.data[node["Pos"]["Offset"] : node["End"]["Offset"]].decode("utf-8", "replace")

    def part(self, part: Node) -> Word:
        kind = part.get("Type")
        if kind == "Lit":
            text = unescape(part.get("Value", ""))
            return Word(text, False, text)
        if kind == "SglQuoted":
            text = part.get("Value", "")
            text = ansi(text) if part.get("Dollar") else text
            return Word(text, True, text)
        text = self.raw(part)
        empty = "" if kind in ("ParamExp", "CmdSubst") else text
        if kind != "DblQuoted":
            return Word(text, False, empty)
        pairs = []
        for inner in part.get("Parts") or []:
            if inner.get("Type") == "Lit":
                value = dq_unescape(inner.get("Value", ""))
                pairs.append((value, value))
            else:
                raw = self.raw(inner)
                pairs.append((raw, "" if inner.get("Type") in ("ParamExp", "CmdSubst") else raw))
        return Word("".join(a for a, _ in pairs), True, "".join(b for _, b in pairs))

    def word(self, node: Node) -> Word:
        parts = [self.part(part) for part in node.get("Parts") or []]
        return Word("".join(p.t for p in parts), any(p.q for p in parts), "".join(p.e or "" for p in parts))

    def declaration_word(self, arg: Node) -> Word:
        """One argument of `export`, `local`, `declare`: a name, an assignment, or an array literal."""
        if arg.get("Array") is not None:
            return Word(self.raw(arg))
        if arg.get("Naked"):
            return self.word(arg["Value"]) if arg.get("Value") is not None else Word(arg["Name"]["Value"])
        value = self.word(arg.get("Value") or {})
        name = arg["Name"]["Value"] + ("+=" if arg.get("Append") else "=")
        return Word(name + value.t, value.q, name + (value.e or ""))
