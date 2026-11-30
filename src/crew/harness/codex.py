"""Codex ("unverified live", from its docs): Claude-shaped hooks in ~/.codex/hooks.json (`SubagentStop` carries
`last_assistant_message`), TOML agents in ~/.codex/agents, skills in ~/.agents/skills, and Starlark `prefix_rule`s in
~/.codex/rules. Payloads and answers are Claude Code's, so the claude-code adapter normalises and encodes them.
"""

from __future__ import annotations

import json
from pathlib import Path

from crew.harness import adapters, claude_code

ID = "codex"
CONFIG = ".codex/config.toml"  # under HOME: the MCP servers, `[mcp_servers.<name>]`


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
