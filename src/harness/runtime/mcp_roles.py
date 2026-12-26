"""The MCP role map: which registered servers every el-capitan agent and skill uses for docs and for code search.

The home map is `mcp` of ~/.agent/config.json, written by `elcap doctor --mcp` with servers the adapters discover
(`registered_servers`), or with `--allow-unregistered` any name (a claude.ai connector); install allowlists each. A
repository narrows the servers its prompts name with `mcp: docs=a,b code_search=c` in its AGENTS.md: the line sets
every role (one left out has none), and a server outside the home map is dropped, as no agent is allowlisted for it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TypeGuard

from harness.targets import adapters
from lib.files import agents_setting, atomic_write
from lib.runtime import RuntimePaths

ROLES = {"docs": "docs server", "code_search": "code search"}  # each role and its label in doctor lines
SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")  # the characters a tool id (`mcp__<server>__*`) keeps
NAMES_RULE = "a list of MCP server names (letters, digits, _ and -)"
HOME_MAP = "the home role map"
SERVERS_HEADING = "## MCP servers"  # the section `servers_section` fills in every package and dispatch prompt
UNLISTED = "no local config registers it (a claude.ai connector, or a typo)"


def server_names(value: object) -> TypeGuard[list[str]]:
    """Whether `value` is one role's entry in the home map: a list of names a tool id can hold."""
    return isinstance(value, list) and all(isinstance(name, str) and SERVER_NAME.fullmatch(name) for name in value)


def role_map(home: Path) -> tuple[dict[str, list[str]], str | None]:
    """The home role map: each role with its server names, empty when unset; with a reason when ~/.agent/config.json
    is unreadable or its `mcp` invalid (then every role is empty)."""
    empty: dict[str, list[str]] = {role: [] for role in ROLES}
    path = RuntimePaths.default(home).config
    if not path.exists():
        return empty, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return empty, f"cannot read {path}: {error}"
    section = data.get("mcp") if isinstance(data, dict) else None
    if section is None:
        return empty, None
    found = dict(empty)
    for key in ROLES:
        value = section.get(key, []) if isinstance(section, dict) else None
        if not server_names(value):
            return empty, f"{path}: mcp.{key} must be {NAMES_RULE}"
        found[key] = list(dict.fromkeys(value))
    return found, None


def mcp_server_names(home: Path) -> tuple[list[str], str | None]:
    """Every server the home role map gives a role, `docs` first, each once (what install allowlists); with
    `role_map`'s reason."""
    roles, reason = role_map(home)
    return list(dict.fromkeys(name for role in ROLES for name in roles[role])), reason


def discover(home: Path, environ: dict[str, str], repo: Path | None = None, names: frozenset[str] = frozenset()) -> dict[str, list[str]]:
    """Each server some harness registers for HOME and the repository at `repo`, el-capitan's own aside, with the
    harnesses that register it, by name; `names` are the role names a plugin with no readable manifest may serve."""
    found: dict[str, list[str]] = {}
    for harness in adapters.IDS:
        for name in adapters.adapter(harness).registered_servers(home, environ, repo, names):
            found.setdefault(name, []).append(harness)
    return dict(sorted(found.items()))


def parse(text: str) -> dict[str, list[str]] | None:
    """`docs=a,b code_search=c` as a role map, a role given twice merged; None for blank text. ValueError for a word
    that is not `<role>=<names>` with a known role, or a name a tool id cannot hold."""
    if not text.strip():
        return None
    found: dict[str, list[str]] = {}
    for word in text.split():
        role, equals, names = word.partition("=")
        if not equals or role not in ROLES:
            raise ValueError(f"`{word}` is not <role>=<server>,<server> with a role of {', '.join(ROLES)}")
        listed = [name for name in names.split(",") if name]
        if not server_names(listed):
            raise ValueError(f"`{names}` is not {NAMES_RULE}")
        found[role] = list(dict.fromkeys([*found.get(role, []), *listed]))
    return found


def repo_roles(root: Path | None, home: Path) -> tuple[dict[str, list[str]], str]:
    """The servers per role for the repository at `root`, and where they come from: its AGENTS.md `mcp:` line
    narrowed to the servers the home map allowlists, or the home map without a valid line or a `root`."""
    home_map = role_map(home)[0]
    if root is None:
        return home_map, HOME_MAP
    try:
        declared = parse(agents_setting(root, "mcp"))
    except ValueError as error:
        return home_map, f"{HOME_MAP}; the AGENTS.md `mcp:` line is invalid: {error}"
    if declared is None:
        return home_map, HOME_MAP
    allowed = {name for names in home_map.values() for name in names}
    return {role: [name for name in declared.get(role, []) if name in allowed] for role in ROLES}, "this repository's AGENTS.md `mcp:` line"


def servers_section(root: Path | None, home: Path) -> str:
    """The `## MCP servers` body a package or prompt carries: the repository's docs and code-search servers (the home
    map's when `root` is None)."""
    roles, source = repo_roles(root, home)
    rows = "".join(f"- {role}: {', '.join(f'`{name}`' for name in roles[role]) or 'none'}\n" for role in ROLES)
    return f"The docs and code-search servers for this repository ({source}):\n{rows}Call no other docs or code-search server.\n"


def set_roles(home: Path, words: list[str], environ: dict[str, str], repo: Path | None, allow_unregistered: bool) -> tuple[dict[str, list[str]], list[str]]:
    """Write the roles `words` give (`docs=a,b code_search=c`) into ~/.agent/config.json `mcp`, every other role and
    section kept; the new map and the given names no config for HOME or `repo` registers. ValueError, with nothing
    written, for a bad word, or for an unregistered name without `allow_unregistered`."""
    given = parse(" ".join(words))
    if not given:
        raise ValueError(f"name at least one role: {' '.join(f'{role}=<server>,...' for role in ROLES)}")
    wanted = frozenset(name for names in given.values() for name in names)
    found = discover(home, environ, repo, wanted)
    missing = sorted(wanted - set(found))
    if missing and not allow_unregistered:
        raise ValueError(f"{', '.join(missing)}: {UNLISTED}; registered: {', '.join(found) or 'none'}; a connector needs --allow-unregistered")
    path = RuntimePaths.default(home).config
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    current, reason = role_map(home)
    if reason:
        raise ValueError(reason)
    data["mcp"] = {**current, **given}
    atomic_write(path, json.dumps(data, indent=2) + "\n")
    return data["mcp"], missing


def unregistered(home: Path, environ: dict[str, str]) -> list[str]:
    """`<role>: <name>` for each server the home map names that no harness registers (install's warning)."""
    roles = role_map(home)[0]
    found = discover(home, environ, None, frozenset(name for names in roles.values() for name in names))
    return [f"{role}: {name}" for role in ROLES for name in roles[role] if name not in found]
