"""The Cursor app: the hooks in ~/.cursor/hooks.json, the agents in ~/.cursor/agents and the skills in ~/.cursor/skills,
the user-level files the app and the CLI read; no local plugin, which an Enterprise admin can turn off. Payloads carry
the shell command at the top level and `conversation_id`; every answer is one JSON object, `{}` at least (a
`failClosed` registration reads silence as a crash): `permission: deny`, `additional_context`, `followup_message`.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from crew.harness import adapters
from crew.lib.files import REAL, Writes

ID = "cursor"
HOOKS = ".cursor/hooks.json"
AGENTS = ".cursor/agents"
SKILLS = ".cursor/skills"
MCP = ".cursor/mcp.json"  # the MCP servers, relative to HOME or to a project
# Where an earlier install put the plugin; install removes it (named el-capitan in its plugin.json) and each link into it.
RETIRED_PLUGIN = ".cursor/plugins/local/el-capitan"
STOPPED = ("error", "aborted")
# A tool's fields Cursor may send at the top level instead of under `tool_input` (the Delete path key is undocumented).
FIELDS = ("command", "file_path", "path", "target_file", "content", "old_string", "new_string", "replace_all", "edits")
USAGE = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_tokens", "cache_write": "cache_write_tokens"}
STATS = {"duration_ms": "duration_ms", "tool_calls": "tool_call_count", "messages": "message_count"}
FOLLOWS_UP = ("stop", "subagentStop")


def registered_servers(home: Path, environ: dict[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    """The MCP servers ~/.cursor/mcp.json and the repository's own `.cursor/mcp.json` register, el-capitan's own aside
    (the CLI reads the same files)."""
    found = set().union(*(adapters.names_in(adapters.read_object(base / MCP), "mcpServers") for base in (home, repo) if base))
    return found - set(adapters.CREW_SERVERS)


def tool_of(native: str, payload: dict) -> str:
    return "Shell" if native.endswith("ShellExecution") else adapters.text(payload.get("tool_name"))


def subagent_fields(payload: dict) -> dict:
    """A stopped subagent: who it was, its dispatch prompt (`task`), whether it ended, and where its transcript is."""
    live = os.environ.get("CURSOR_TRANSCRIPT_PATH")
    own = payload.get("agent_transcript_path")
    ids = [adapters.text(payload.get(key)) for key in ("subagent_id", "child_conversation_id") if payload.get(key)]
    conversations = [payload.get("parent_conversation_id"), payload.get("conversation_id"), Path(live).stem if live else None]
    places = adapters.transcript_places(own, [payload.get("transcript_path"), live, own], ids, conversations, Path.home() / ".cursor" / "projects")
    status, loop = adapters.text(payload.get("status")), adapters.count(payload.get("loop_count"))
    return {
        "keys": sorted(payload),
        "agent_id": adapters.text(payload.get("subagent_id")),
        "agent_type": adapters.text(payload.get("subagent_type")),
        "prompt": adapters.text(payload.get("task")),
        "summary": adapters.text(payload.get("summary")) if status == "completed" else "",
        "status": status,
        "stopped": status in STOPPED,
        "resumable": status == "completed" and loop == 0,
        "loop": loop,
        "model": adapters.text(payload.get("subagent_model")),
        "stats": {key: adapters.count(payload.get(field)) for key, field in STATS.items()},
        "transcripts": places[0],
        "transcript_dirs": places[1],
    }


def stop_fields(payload: dict) -> dict:
    """A turn's end: its generation, model and loop, the workspace, and its token counts when all four are there."""
    counts = {key: payload.get(field) for key, field in USAGE.items()}
    roots = payload.get("workspace_roots")
    first = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else ""
    return {
        "generation": adapters.text(payload.get("generation_id")),
        "model": adapters.text(payload.get("model_id") or payload.get("model")),
        "loop": adapters.count(payload.get("loop_count")),
        "workspace": first or adapters.text(payload.get("cwd")),
        **({"usage": counts} if all(isinstance(value, int) and value >= 0 for value in counts.values()) else {}),
    }


def normalize(native: str, payload: dict, harness: str = ID) -> dict | None:
    spec = adapters.manifest(harness)
    tool = tool_of(native, payload)
    inner = fields if isinstance(fields := payload.get("tool_input"), dict) else {}
    event = {
        "harness": harness,
        "native": native,
        "events": adapters.events_for(spec, native, tool),
        "deny_rules": adapters.deny_rules(spec, None),
        "cwd": adapters.text(payload.get("cwd")),
        "session": adapters.text(payload.get("conversation_id") or payload.get("session_id")),
        "tool": tool,
        "input": {**{key: payload[key] for key in FIELDS if key in payload}, **inner},
        "failure": native.endswith("Failure"),
        "output": adapters.text(payload.get("output") or payload.get("tool_output")),
        "prompt": adapters.text(payload.get("prompt")),
    }
    if payload.get("subagent_type") or payload.get("agent_type"):
        event["agent_type"] = adapters.text(payload.get("subagent_type") or payload.get("agent_type"))
        event["agent_id"] = adapters.text(payload.get("subagent_id") or payload.get("agent_id"))
    if native == "subagentStop":
        return {**event, **subagent_fields(payload)}
    return {**event, **stop_fields(payload)} if native == "stop" else event


def always_on() -> str:
    """The always-on rules install copied (adapters.ALWAYS_ON); Cursor reads no user-level rules file."""
    try:
        return (Path.home() / adapters.ALWAYS_ON).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def encode(native: str, result: dict) -> tuple[str, str, int]:
    """(stdout, stderr, exit code): always one JSON object, never silence. A session starts with the always-on rules
    ahead of the rules' context."""
    context = "\n\n".join(part for part in (always_on(), result.get("context", "")) if part) if native == "sessionStart" else ""
    if result.get("deny"):
        reply: dict = {"permission": "deny", "user_message": result["deny"], "agent_message": result["deny"]}
    elif result.get("followup") and native in FOLLOWS_UP:
        reply = {"followup_message": result["followup"]}
    else:
        reply = {"additional_context": context} if context else {}
    return json.dumps(reply) + "\n", "", 0


def drop(table: dict, unwanted: Callable[[object], bool]) -> None:
    """Remove each entry of a Cursor `hooks` table whose command `unwanted` matches, and each event left empty; a value
    that is not a list is the user's, kept as it is."""
    for event, items in list(table.items()):
        if isinstance(items, list):
            kept = [item for item in items if not (isinstance(item, dict) and unwanted(item.get("command")))]
            if kept:
                table[event] = kept
            else:
                del table[event]


def our_hooks(path: Path) -> dict[str, list]:
    """el-capitan's entries in a Cursor hooks file, by event; none when it is unreadable."""
    try:
        found = json.loads(path.read_text(encoding="utf-8")).get("hooks")
    except (OSError, ValueError, AttributeError):
        return {}
    items = found.items() if isinstance(found, dict) else []
    mine = {
        event: [hook for hook in hooks if isinstance(hook, dict) and adapters.ours(hook.get("command"))] for event, hooks in items if isinstance(hooks, list)
    }
    return {event: hooks for event, hooks in mine.items() if hooks}


def merged(path: Path, rendered: dict, remove: bool = False) -> dict:
    """A Cursor hooks file's content with el-capitan's hooks registered (with `remove`, unregistered) beside the user's
    entries. ValueError when it is not a JSON object with a `hooks` object or holds a value that is not a list for an
    event el-capitan registers."""
    wanted = {} if remove else rendered["hooks"]
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"version": rendered["version"]}
    table = data.setdefault("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(table, dict):
        raise ValueError("not a JSON object with a `hooks` object")
    if blocked := [event for event in wanted if not isinstance(table.get(event, []), list)]:
        raise ValueError(f"`hooks.{blocked[0]}` is not a list")
    drop(table, adapters.ours)
    for event, hooks in wanted.items():
        table.setdefault(event, []).extend(hooks)
    return data


def merge_hooks(path: Path, rendered: dict, remove: bool = False, created: bool = False, fs: Writes = REAL) -> bool:
    """Write `merged`, through the link when the file is a symlink (dotfiles); True when the file changed. A file left
    with an empty `hooks` goes only when install `created` it and it is no link."""
    if our_hooks(path) == ({} if remove else rendered["hooks"]) and (remove or path.is_file()):
        return False
    data = merged(path, rendered, remove)
    if data == {"version": rendered["version"], "hooks": {}} and created and not path.is_symlink():
        fs.unlink(path)
    else:
        fs.write(path.resolve(), json.dumps(data, indent=2) + "\n")
    return True


def hooks(checkout: Path, harness: str = ID) -> dict:
    """The hooks file: one entry per native event, fail-closed for a guard, once per stop for a follow-up."""
    found: dict[str, list] = {}
    for entry in adapters.registrations(harness, adapters.hooks_dir(checkout)):
        hook = {"command": entry["command"], "timeout": entry["timeout"]}
        hook.update({"matcher": entry["matcher"]} if entry["matcher"] else {})
        hook.update({"failClosed": True} if entry["closed"] else {})
        hook.update({"loop_limit": 1} if entry["event"] in FOLLOWS_UP else {})
        found.setdefault(entry["event"], []).append(hook)
    return {"version": 1, "hooks": found}


def render(checkout: Path, home: Path, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """The hooks merged into ~/.cursor/hooks.json beside the user's own (`hooks`), the agents, the MCP servers in
    ~/.cursor/mcp.json, and the skills (core's and the enabled `addons`'): one link per file into the neutral home
    (`adapters.SKILLS`), inside a real folder per skill; the app reads all of them, the CLI the hooks, the MCP servers
    and the skills."""
    found = {HOOKS: ("hooks", json.dumps(hooks(checkout))), MCP: ("servers", adapters.crew_servers(home, ID))}
    found.update(adapters.agent_entries(checkout, home, AGENTS, preloads=False, addons=addons))
    for skill in adapters.skills(checkout, addons):
        files = [skill / "SKILL.md", *(sorted(path for path in (skill / "references").glob("*") if path.is_file()))]
        found.update({f"{SKILLS}/{path.relative_to(skill.parent)}": ("link", str(home / adapters.SKILLS / path.relative_to(skill.parent))) for path in files})
    return found
