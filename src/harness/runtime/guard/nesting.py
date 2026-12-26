"""Whether a command is shallow enough for shfmt and its tree to be read: the characters that can nest are counted, never parsed.

shfmt's JSON grows with nesting depth times size (a 27 KB pipeline of 3,900 stages prints 1.6 GB), so a command with more than
`LIMIT` characters that can nest (`|`, `&`, `(`, `{`, a backtick) cannot be read and is denied. Text in quotes and heredoc
bodies is not counted (only `$(` and a backtick can nest there), so a long issue or PR body is parsed; the number of nested
payloads is not capped.
"""

from __future__ import annotations

import re

LIMIT = 64
HEREDOC = re.compile(r"<<-?[ \t]*(\\?[A-Za-z_][A-Za-z0-9_]*|'[^']+'|\"[^\"]+\")")
NESTS = "|&({`"


def expands(line: str) -> int:
    """The command substitutions a heredoc body line opens."""
    return len(re.findall(r"`|\$\(", line))


def count_line(line: str, sq: bool, dq: bool) -> tuple[int, bool, bool]:
    """The nesting characters of one line outside quotes, and whether a single or double quote is open at its end."""
    found, i = 0, 0
    while i < len(line):
        char = line[i]
        i += 1
        if sq:
            sq = char != "'"
        elif char == "\\":
            i += 1
        elif dq:
            if char == '"':
                dq = False
            elif char == "`" or (char == "$" and line[i : i + 1] == "("):
                found += 1
        elif char == "'":
            sq = True
        elif char == '"':
            dq = True
        elif char in NESTS:
            found += 1
    return found, sq, dq


def nesting(command: str) -> int:
    """The number of characters in `command` that can nest."""
    total, sq, dq, delimiter, quoted = 0, False, False, "", False
    for line in command.split("\n"):
        if delimiter:
            if line.lstrip("\t") == delimiter:
                delimiter = ""
            elif not quoted:
                total += expands(line)
            continue
        found, sq, dq = count_line(line, sq, dq)
        total += found
        if not sq and not dq and (match := HEREDOC.search(line)):
            word = re.sub(r"^<<-?[ \t]*", "", match.group(0))
            quoted = word[:1] in "\\'\""
            delimiter = re.sub(r"[\\'\"]", "", word)
    return total


def fits(command: str) -> bool:
    return len(command) <= LIMIT or nesting(command) <= LIMIT
