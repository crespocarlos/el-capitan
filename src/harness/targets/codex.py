"""Codex: Claude-shaped hooks in ~/.codex/hooks.json (run once trusted in the CLI's `/hooks`), TOML agents in
~/.codex/agents, skills in ~/.agents/skills, and Starlark `prefix_rule`s in ~/.codex/rules. Payloads and answers are
Claude Code's, so the claude-code adapter normalises and encodes them; a SubagentStop adds its rollout's reading.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from harness.targets import adapters, claude_code
from lib.cli import MARKER_ANYWHERE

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
    """Claude Code's event; a SubagentStop on a rollout adds its reading (`rollout`), so capture reads no Codex format."""
    event = claude_code.normalize(native, payload, harness)
    own = next(iter(event.get("transcripts") or []), "") if event and native == "SubagentStop" else ""
    read = rollout(Path(own)) if own else None
    if not event or not read:
        return event
    role = read.pop("role")
    return {**event, **read, "reply": read["reply"] or event.get("reply") or "", "agent_type": event.get("agent_type") or role}


def strings(value: object) -> list[str]:
    """Every string anywhere in a parsed JSON value."""
    if isinstance(value, dict):
        return [found for item in value.values() for found in strings(item)]
    if isinstance(value, list):
        return [found for item in value for found in strings(item)]
    return [value] if isinstance(value, str) else []


def message(role: str, text: str) -> dict:
    """One Claude-shaped transcript line, the shape reply capture reads."""
    return {"type": role, "message": {"role": role, "content": [{"type": "text", "text": text}]}}


def opened(items: list[dict], candidates: list[str]) -> str:
    """The newest dispatch line of the package an agent opened first, the first path among its own lines, or "": Codex
    encrypts the task it was sent, and agents of one type inherit each other's dispatch lines."""
    packages = {f"{found[1]}/{found[2]}.in.md": line for line in candidates if (found := MARKER_ANYWHERE.fullmatch(line))}
    for item in items:
        for text in strings(item["payload"]):
            if places := [(at, line) for package, line in packages.items() if (at := text.find(package)) >= 0]:
                return min(places)[1]
    return ""


def rollout(path: Path) -> dict | None:
    """A rollout's own lines, reply (task_complete's, else the last assistant text), first user prompt, role, inherited
    dispatch lines and, of those, the one whose package it `opened`."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    items = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("payload"), dict):
            items.append(item)
    meta = next((item["payload"] for item in items if item.get("type") == "session_meta"), None)
    if meta is None:
        return None
    start = meta.get("subagent_history_start_ordinal")
    start = start if isinstance(start, int) else 0
    inherited = [(item["ordinal"] if isinstance(item.get("ordinal"), int) else index) < start for index, item in enumerate(items)]
    own, candidates, final, first, last = [], [], "", None, ""
    for before, item in zip(inherited, items, strict=True):
        payload = item["payload"]
        if before:
            candidates.extend(found.group(0) for text in strings(payload) for found in MARKER_ANYWHERE.finditer(text))
        elif payload.get("type") == "task_complete" and adapters.text(payload.get("last_agent_message")).strip():
            final = payload["last_agent_message"]
        elif item.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") in ("user", "assistant"):
            blocks = payload.get("content") if isinstance(payload.get("content"), list) else []
            text = "\n".join(adapters.text(block.get("text")) for block in blocks if isinstance(block, dict))
            own.append(message(payload["role"], text))
            first = text if first is None and payload["role"] == "user" else first
            last = text if payload["role"] == "assistant" and text.strip() else last
    package = opened([item for before, item in zip(inherited, items, strict=True) if not before], candidates)
    read = {"entries": own, "reply": final or last, "prompt": first or "", "role": adapters.text(meta.get("agent_role"))}
    return {**read, "candidates": candidates, "opened": package}


def encode(native: str, result: dict) -> tuple[str, str, int]:
    return claude_code.encode(native, result)


def registered_servers(home: Path, environ: dict[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    """The MCP servers ~/.codex/config.toml registers, el-capitan's own aside; none when it is unreadable."""
    import tomllib

    try:
        tables = tomllib.loads((home / CONFIG).read_text(encoding="utf-8")).get("mcp_servers")
    except (OSError, ValueError):
        return set()
    return (set(tables) if isinstance(tables, dict) else set()) - set(adapters.ELCAP_SERVERS)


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
    bare, up to the next line opening `[`; with `whole`, or for a pre-rename server, every subtable too), the index where the first one was, and the
    owner's keys in each removed `[mcp_servers.<name>]` (none with `whole`, or when that table does not parse alone)."""
    import tomllib

    kept, at, dropping, tables, table = [], None, False, {}, None
    for line in text.splitlines():
        if HEADER_START.match(line):  # a line that opens `[` but is no header we read ends what is dropped
            path = list(header_path(line) or [])
            sub = path[2:3] if path[:1] == ["mcp_servers"] and path[1:2] and path[1] in names else None
            legacy = len(path) > 1 and path[1] in adapters.LEGACY_SERVERS  # a pre-rename server has no owner keys to keep
            dropping = sub is not None and (whole or legacy or sub in ([], ["env"]))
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


def agent_toml(agent: Path, sandbox: str, checkout: Path, addons: Sequence[Path] = ()) -> str:
    """One agent as Codex TOML: its name, description and body with its skills' (Codex preloads none); JSON strings are
    valid TOML basic strings."""
    from lib.markdown import after_frontmatter, frontmatter

    text = adapters.with_skills(agent.read_text(encoding="utf-8"), checkout, addons)
    meta, _ = frontmatter(text)
    body = after_frontmatter(text).lstrip("\n")
    fields = {"name": agent.stem, "description": str((meta or {}).get("description") or ""), "sandbox_mode": sandbox, "developer_instructions": body}
    return "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items())


def prefix_rules() -> str:
    return "".join(f'prefix_rule(pattern = {json.dumps(pattern)}, decision = "forbidden")\n' for pattern in adapters.manifest(ID)["prefix_rules"])


def render(checkout: Path, home: Path, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """The agents and the skills (core's and the enabled `addons`'), the forbidden prefixes, the hooks and the MCP
    servers (`[mcp_servers]` tables in ~/.codex/config.toml)."""
    sandbox = adapters.manifest(ID)["sandbox"]
    hooks = json.dumps({"hooks": claude_code.hooks(checkout, ID)}, indent=2) + "\n"
    found = {".codex/rules/el-capitan.rules": ("file", prefix_rules()), ".codex/hooks.json": ("file", hooks)}
    found[CONFIG] = ("servers", adapters.elcap_servers(home, ID))
    for agent in adapters.agents(checkout, addons):
        kind = adapters.access(agent)
        if kind in sandbox:
            found[f".codex/agents/{agent.stem}.toml"] = ("file", agent_toml(agent, sandbox[kind], checkout, addons))
    found.update(adapters.skill_links(checkout, home, ".agents/skills", addons))
    return found
