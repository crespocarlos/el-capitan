"""Where a name is defined, used and tested, in one capped answer, so an agent does not grep for each: `crew_symbol`.

Matching is textual (`git grep -w`) with a definition pattern per common syntax; it resolves no imports or types.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from crew.lib.cli import ToolError, checkout_root
from crew.lib.git import run_git

LIMIT = 15  # lines per group
WIDTH = 160  # characters of a matching line
NAME = re.compile(r"[A-Za-z_$][A-Za-z0-9_$.-]*")
TEST = re.compile(r"(^|/)(tests?|__tests__|evals)/|(^|/)test_|[._](test|spec)\.")


@dataclass
class Symbol:
    """`path:line: text` rows per group; `more` counts what a group left out."""

    definitions: list[str]
    references: list[str]
    tests: list[str]
    more: str = ""


def symbol(root: str, name: str, path: str = "") -> Symbol:
    """A name's definitions, references and tests across tracked files. Prefer this to searching for a name.

    Args:
        root: the checkout to search
        name: the identifier, exactly (a function, class, type, constant or key)
        path: only under this folder or file, to narrow a common name
    """
    if not NAME.fullmatch(name):
        raise ToolError("usage", f"{name!r} is not one identifier", "name", "pass a single name; search text with Grep", 2)
    top = checkout_root(root)
    result = run_git(top, ["grep", "-n", "-I", "-w", "-F", "--untracked", "-e", name, "--", path or "."], check=False)
    if result.returncode > 1:
        raise ToolError("git", result.stderr.strip(), "grep", exit=2)
    word = re.escape(name)
    defines = re.compile(
        rf"\b(def|class|function|func|interface|type|enum|const|let|var|struct|trait|fn)\s+{word}\b|^\s*(export\s+)?{word}\s*(\(\)\s*\{{|[:=](?!=))"
    )
    groups: dict[str, list[str]] = {"definitions": [], "references": [], "tests": []}
    for row in result.stdout.splitlines():
        file, _, rest = row.partition(":")
        number, _, text = rest.partition(":")
        group = "definitions" if defines.search(text) else "tests" if TEST.search(file) else "references"
        groups[group].append(f"{file}:{number}: {text.strip()[:WIDTH]}")
    left = [f"{len(rows) - LIMIT} more {group}" for group, rows in groups.items() if len(rows) > LIMIT]
    more = f"{', '.join(left)}; narrow with path" if left else ""
    return Symbol(groups["definitions"][:LIMIT], groups["references"][:LIMIT], groups["tests"][:LIMIT], more)
