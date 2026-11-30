"""Codex ("unverified live", from its docs): Claude-shaped hooks in ~/.codex/hooks.json (`SubagentStop` carries
`last_assistant_message`), TOML agents in ~/.codex/agents, skills in ~/.agents/skills, and Starlark `prefix_rule`s in
~/.codex/rules. Payloads and answers are Claude Code's, so the claude-code adapter normalises and encodes them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from crew.harness import adapters, claude_code

ID = "codex"
CONFIG = ".codex/config.toml"  # under HOME: the MCP servers, `[mcp_servers.<name>]`
# The config is edited line by line, not through a TOML library: tomllib only reads, and tomlkit (0.15.3) refuses to
# load the duplicate-`env` file an earlier install left ('Key "env" already exists'), which this writer must repair.
# TOML table headers: anything opening `[` (an `[[array]]` too), one key of a dotted header, its close with an
# optional comment, and a key that needs no quotes.
HEADER_START = re.compile(r"[ \t]*\[")
TOML_KEY = re.compile(r"""[ \t]*(?:([A-Za-z0-9_-]+)|"((?:[^"\\]|\\.)*)"|'([^']*)')[ \t]*""")
HEADER_END = re.compile(r"\][ \t]*(?:#.*)?")
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
OURS = ("command", "args", "env")  # the keys el-capitan writes in a server's table; every other one is the owner's


def normalize(native: str, payload: dict, harness: str = ID) -> dict | None:
    return claude_code.normalize(native, payload, harness)


def encode(native: str, result: dict) -> tuple[str, str, int]:
    return claude_code.encode(native, result)


def registered_servers(home: Path, environ: dict[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    """The MCP servers ~/.codex/config.toml registers, el-capitan's own aside; none when it is unreadable."""
    import tomllib

    try:
        tables = tomllib.loads((home / CONFIG).read_text(encoding="utf-8")).get("mcp_servers")
    except (OSError, ValueError):
        return set()
    return (set(tables) if isinstance(tables, dict) else set()) - set(adapters.CREW_SERVERS)


def el_capitan_keys(server: object) -> dict | None:
    """A registered server's keys el-capitan writes (`OURS`); the owner's (`enabled`, `tools` approvals) aside."""
    kept = {key: server[key] for key in OURS if key in server} if isinstance(server, dict) else {}
    return kept or None


def header_path(line: str) -> tuple[str, ...] | None:
    """The key path of a TOML `[table]` header line (bare, "basic" or 'literal' keys, closed by the first `]` outside
    them, then an optional comment); None for any other line."""
    start = HEADER_START.match(line)
    if not start or line[start.end() :].startswith("["):
        return None
    parts, rest = [], line[start.end() :]
    while True:
        key = TOML_KEY.match(rest)
        if not key:
            return None
        bare, basic, literal = key.groups()
        try:
            parts.append(bare if bare is not None else json.loads(f'"{basic}"') if basic is not None else literal)
        except ValueError:
            return None
        rest = rest[key.end() :]
        if not rest.startswith("."):
            return tuple(parts) if HEADER_END.fullmatch(rest) else None
        rest = rest[1:]


def without_servers(text: str, names: set[str], whole: bool) -> tuple[list[str], int | None, dict[str, dict]]:
    """The lines of `text` without el-capitan's server tables (each `[mcp_servers.<name>]` and its `.env`, quoted or
    bare, up to the next line opening `[`; with `whole`, every subtable too), the index where the first one was, and the
    owner's keys in each removed `[mcp_servers.<name>]` (none with `whole`, or when that table does not parse alone)."""
    import tomllib

    kept, at, dropping, tables, table = [], None, False, {}, None
    for line in text.splitlines():
        if HEADER_START.match(line):  # a line that opens `[` but is no header we read ends what is dropped
            path = list(header_path(line) or [])
            sub = path[2:3] if path[:1] == ["mcp_servers"] and path[1:2] and path[1] in names else None
            dropping = sub is not None and (whole or sub in ([], ["env"]))
            at = len(kept) if dropping and at is None else at
            table = tables.setdefault(path[1], []) if sub == [] and not whole else None
        if not dropping:
            kept.append(line)
        elif table is not None:
            table.append(line)
    owner = {}
    for name, lines in tables.items():
        try:
            found = tomllib.loads("\n".join(lines))["mcp_servers"][name]
        except (tomllib.TOMLDecodeError, KeyError):
            found = {}
        owner[name] = {key: value for key, value in found.items() if key not in OURS}
    return kept, at, owner


def toml_key(key: str) -> str:
    return key if BARE_KEY.fullmatch(key) else json.dumps(key)


def server_tables(name: str, server: dict) -> str:
    """One server as Codex itself writes it: `[mcp_servers.<name>]`, then a subtable per table value (`env`); JSON
    strings and arrays are valid TOML values."""
    head = f"mcp_servers.{toml_key(name)}"
    tables = {"": {key: value for key, value in server.items() if not isinstance(value, dict)}}
    tables.update({f".{toml_key(key)}": value for key, value in server.items() if isinstance(value, dict)})
    return "\n\n".join(f"[{head}{sub}]" + "".join(f"\n{toml_key(key)} = {json.dumps(value)}" for key, value in body.items()) for sub, body in tables.items())


def with_servers(original: str, names: set[str], wanted: dict, whole: bool) -> str:
    """`original` with el-capitan's server tables (`names`) replaced by `wanted`'s, written where the first one was;
    keeping the owner's keys in them; `whole` (uninstall) drops their other subtables too. ValueError, naming the line,
    when the result does not parse."""
    import tomllib

    kept, at, owner = without_servers(original, names, whole)
    at = len(kept) if at is None else at
    tables = (server_tables(name, {**s, **owner.get(name, {})}) for name, s in wanted.items())
    parts = ["\n".join(kept[:at]).strip("\n"), *tables, "\n".join(kept[at:]).strip("\n")]
    text = "\n\n".join(part for part in parts if part) + "\n"
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        try:
            tomllib.loads(original)
        except tomllib.TOMLDecodeError as broken:
            raise ValueError(f"it is not valid TOML ({broken}) and removing el-capitan's tables does not repair it") from error
        raise ValueError(f"el-capitan's servers would make it invalid TOML ({error})") from error
    return text


def agent_toml(agent: Path, sandbox: str) -> str:
    """One agent as Codex TOML: its name, description and body with its skills' (Codex preloads none); JSON strings are
    valid TOML basic strings."""
    from crew.lib.markdown import after_frontmatter, frontmatter

    text = adapters.with_skills(agent.read_text(encoding="utf-8"), agent.parents[1])
    meta, _ = frontmatter(text)
    body = after_frontmatter(text).lstrip("\n")
    fields = {"name": agent.stem, "description": str((meta or {}).get("description") or ""), "sandbox_mode": sandbox, "developer_instructions": body}
    return "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items())


def prefix_rules() -> str:
    return "".join(f'prefix_rule(pattern = {json.dumps(pattern)}, decision = "forbidden")\n' for pattern in adapters.manifest(ID)["prefix_rules"])


def render(checkout: Path, home: Path) -> dict[str, tuple[str, str]]:
    """The agents, the skills, the forbidden prefixes, the hooks and the MCP servers (`[mcp_servers]` tables in
    ~/.codex/config.toml)."""
    sandbox = adapters.manifest(ID)["sandbox"]
    hooks = json.dumps({"hooks": claude_code.hooks(checkout, ID)}, indent=2) + "\n"
    found = {".codex/rules/el-capitan.rules": ("file", prefix_rules()), ".codex/hooks.json": ("file", hooks)}
    found[CONFIG] = ("servers", adapters.crew_servers(home))
    for agent in adapters.agents(checkout):
        kind = adapters.access(agent)
        if kind in sandbox:
            found[f".codex/agents/{agent.stem}.toml"] = ("file", agent_toml(agent, sandbox[kind]))
    found.update(adapters.skill_links(checkout, home, ".agents/skills"))
    return found
