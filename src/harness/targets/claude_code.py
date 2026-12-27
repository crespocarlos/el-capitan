"""Claude Code: hooks and permissions merged into each config dir's settings.json, always-on rules imported from
~/.claude/el-capitan, ~/.claude/agents and ~/.claude/skills. Payloads carry `tool_input` and `tool_response`;
a deny is exit 2 with the reason on stderr, context is stdout (`additionalContext` after a tool call), a stop goes on
with `decision: block`. Cursor also runs the Claude-format hooks it finds (`cursor_version` in the payload): while
~/.cursor/hooks.json registers el-capitan's hooks, that copy does nothing here. `import_problems` says why a managed
`@` import in ~/.claude/CLAUDE.md would not load.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from harness.targets import adapters, cursor

ID = "claude-code"
CONFIG = ".claude"  # the default config dir under HOME, and a project's settings folder
USER_CONFIG = ".claude.json"  # the default dir's user-scope config, beside it; any other dir keeps it inside
SETTINGS = f"{CONFIG}/settings.json"
INSTRUCTIONS = f"{CONFIG}/CLAUDE.md"
AGENTS = f"{CONFIG}/agents"
CONNECTOR = "claude_ai_"  # how the name of a claude.ai connector's server starts: no local config registers one


def subagent_fields(payload: dict) -> dict:
    """A stopped subagent: who it was, its reply, and where its transcript is."""
    own = payload.get("agent_transcript_path")
    places = adapters.transcript_places(own, [payload.get("transcript_path"), own], [], [], Path.home())
    active = payload.get("stop_hook_active") is True
    return {
        "keys": sorted(payload),
        "agent_id": adapters.text(payload.get("agent_id")),
        "agent_type": adapters.text(payload.get("agent_type")),
        "reply": adapters.text(payload.get("last_assistant_message")),
        "resumable": not active,
        "loop": int(active),
        "transcripts": places[0],
        "transcript_dirs": places[1],
        "session_transcript": adapters.text(payload.get("transcript_path")),
    }


def question_log(payload: dict) -> dict:
    """Where a waiting session's config folder shows (`origin`) and the log its answer lands in (`log`): a subagent's own
    transcript when there is one, else the session's."""
    session = adapters.text(payload.get("transcript_path"))
    ids = [f"agent-{payload['agent_id']}"] if adapters.text(payload.get("agent_id")) else []
    own = adapters.transcript_places(None, [session], ids, [], Path.home())[0]
    return {"origin": session, "log": next((path for path in own if Path(path).is_file()), session)}


def output_of(response: object) -> str:
    if isinstance(response, dict):
        return f"{response.get('stdout') or ''}\n{response.get('stderr') or ''}"
    return response if isinstance(response, str) else ""


def normalize(native: str, payload: dict, harness: str = ID) -> dict | None:
    """The normalised event, or None for Cursor's copy of a Claude-format registration while ~/.cursor/hooks.json
    registers el-capitan's hooks (they answer it); without them the copy is judged, with Cursor's lack of deny rules."""
    copy = "cursor_version" in payload
    if copy and cursor.our_hooks(Path.home() / cursor.HOOKS):
        return None
    spec = adapters.manifest(harness)
    tool = adapters.text(payload.get("tool_name"))
    tool = "Bash" if tool == "Shell" else tool  # Cursor's copy names the shell `Shell`
    event = {
        "harness": harness,
        "ran_in": cursor.ID if copy else harness,  # the harness whose heartbeat this call stamps: Cursor runs the copy
        "native": native,
        "events": adapters.events_for(spec, native, tool),
        "deny_rules": not copy and adapters.deny_rules(spec, payload.get("permission_mode")),
        "cwd": adapters.text(payload.get("cwd")),
        "session": adapters.text(payload.get("session_id")),
        "tool": "Shell" if tool == "Bash" else tool,
        "input": payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {},
        "failure": native.endswith("Failure"),
        "output": output_of(payload.get("tool_response")),
        "prompt": adapters.text(payload.get("prompt")),
        **(
            {
                "agent_type": adapters.text(payload["agent_type"]),
                "agent_id": adapters.text(payload.get("agent_id")),
                "servers_known": harness == ID and not copy,  # `session_servers` lists what this session can have
            }
            if payload.get("agent_type")
            else {}
        ),  # a subagent's call
        **({"source": adapters.text(payload.get("source"))} if payload.get("source") else {}),  # SessionStart: startup, resume, clear or compact
    }
    # The read guard judges a reviewer persona by its own dispatch; no other agent's transcript is read.
    if adapters.text(payload.get("agent_type")).startswith("reviewer-") and "pre_read" in event["events"]:
        ids = [f"agent-{payload['agent_id']}"] if adapters.text(payload.get("agent_id")) else []
        places = adapters.transcript_places(None, [payload.get("transcript_path")], ids, [], Path.home())
        event["review_dir"] = adapters.dispatch_review(places[0])
    if "needs_you" in event["events"]:
        event.update(question_log(payload))
    return {**event, **subagent_fields(payload)} if native == "SubagentStop" else event


def encode(native: str, result: dict) -> tuple[str, str, int]:
    """(stdout, stderr, exit code) for one result: `deny`, `followup` or `context`, or none of them."""
    if result.get("deny"):
        return "", result["deny"] + "\n", 2
    if result.get("followup"):
        return json.dumps({"decision": "block", "reason": result["followup"]}) + "\n", "", 0
    context = result.get("context", "")
    if context and native == "PostToolUse":
        return json.dumps({"hookSpecificOutput": {"hookEventName": native, "additionalContext": context}}) + "\n", "", 0
    return (context + "\n" if context else ""), "", 0


def hooks(checkout: Path, harness: str = ID) -> dict:
    """The Claude-shaped `hooks` object: one entry per native event and matcher, each running `elcap hook`."""
    found: dict[str, list] = {}
    for entry in adapters.registrations(harness, adapters.hooks_dir(checkout)):
        hook = {"type": "command", "timeout": entry["timeout"], "command": entry["command"]}
        found.setdefault(entry["event"], []).append({**({"matcher": entry["matcher"]} if entry["matcher"] else {}), "hooks": [hook]})
    return found


def render(checkout: Path, home: Path, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """Every file this harness reads, relative to HOME: the settings fragment install merges into each config dir
    (`merge`), the user-scope MCP servers (`servers`, in ~/.claude.json), the rules the imports name, the agents and the
    skills, core's and the enabled `addons`'."""
    fragment = {"permissions": adapters.manifest(ID)["permissions"], "hooks": hooks(checkout)}
    found = {SETTINGS: ("merge", json.dumps(fragment, indent=2) + "\n"), USER_CONFIG: ("servers", adapters.elcap_servers(home, ID))}
    found.update({f"{CONFIG}/el-capitan/{rule.stem}.md": ("link", str(rule)) for rule in adapters.rules(checkout, addons)})
    found.update(adapters.agent_entries(checkout, home, AGENTS, addons=addons))
    found.update(adapters.skill_links(checkout, home, f"{CONFIG}/skills", addons))
    return found


def hook_files(home: Path) -> list[Path]:
    """The settings file of each config dir (`install_blocks.config_dirs`), where install merges the hooks."""
    from harness.install import install_blocks  # deferred: install_blocks imports this module

    return [directory / "settings.json" for directory in install_blocks.config_dirs(home)]


def config_files(home: Path, environ: dict[str, str]) -> list[tuple[Path, Path]]:
    """(config dir, its user config) for each existing config dir (`install_blocks.config_dirs`).

    The dir `$CLAUDE_CONFIG_DIR` names keeps its user config (USER_CONFIG) inside it; the default dir, used without the
    variable, keeps it beside itself under HOME.
    """
    from harness.install import install_blocks  # deferred: install_blocks imports this module

    named = environ.get("CLAUDE_CONFIG_DIR", "")
    chosen = os.path.realpath(install_blocks.expand(home, named)) if named else None
    default = os.path.realpath(home / CONFIG)
    return [
        (directory, home / USER_CONFIG if real == default and real != chosen else directory / USER_CONFIG)
        for directory in install_blocks.config_dirs(home, environ=environ)
        if directory.is_dir() and (real := os.path.realpath(directory))
    ]


def manifest_servers(install_path: object, plugin: str) -> set[str] | None:
    """The server names a plugin install declares: its `.mcp.json`, the `mcpServers` of its `plugin.json`, or its
    entry in the marketplace manifest beside it; None when none of them is readable."""
    if not isinstance(install_path, str):
        return None
    base = Path(install_path)
    found, read = set(), False
    for candidate in (base / ".mcp.json", base / ".claude-plugin" / "plugin.json"):
        data = adapters.read_object(candidate)
        read = read or bool(data)
        servers = data.get("mcpServers", data if candidate.name == ".mcp.json" else {})
        if isinstance(servers, str):
            servers = adapters.read_object(base / servers).get("mcpServers", {})
        found |= set(servers) if isinstance(servers, dict) else set()
    market = adapters.read_object(base / ".claude-plugin" / "marketplace.json").get("plugins")
    for entry in market if isinstance(market, list) else []:
        if isinstance(entry, dict) and entry.get("name") == plugin and isinstance(entry.get("mcpServers"), dict):
            read, found = True, found | set(entry["mcpServers"])
    return found if read else None


def installs(directory: Path) -> list[tuple[str, dict]]:
    """(plugin id, install record) per install in the dir's `plugins/installed_plugins.json`."""
    installed = adapters.read_object(directory / "plugins" / "installed_plugins.json").get("plugins")
    return [
        (plugin_id, install)
        for plugin_id, records in (installed.items() if isinstance(installed, dict) else [])
        if isinstance(records, list)
        for install in records
        if isinstance(install, dict)
    ]


def plugin_provides(plugin_id: str, install: dict, plugins: set[str], names: frozenset[str]) -> set[str]:
    """The `plugin_<plugin>_<server>` names one install provides, as a session sees them: its manifest's servers, or,
    with none readable, each of `names` whose longest matching installed plugin (`plugins`) is this one."""
    plugin = plugin_id.split("@")[0]
    declared = manifest_servers(install.get("installPath"), plugin)
    if declared is not None:
        return {f"plugin_{plugin}_{server}" for server in declared}
    owners = {name: max((p for p in plugins if name.startswith(f"plugin_{p}_")), key=len, default=None) for name in names}
    return {name for name, owner in owners.items() if owner == plugin}


def shared_servers(repo: Path | None) -> set[str]:
    """The servers a repository shares in its committed `.mcp.json` (each session approves them per project)."""
    return adapters.names_in(adapters.read_object(repo / ".mcp.json"), "mcpServers") if repo else set()


def registered_servers(home: Path, environ: dict[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    """The MCP servers every config dir registers, el-capitan's own aside: in its user config at user level and per
    project, each installed plugin's (`plugin_provides`), and those `repo` shares."""
    found = shared_servers(repo)
    for directory, config_file in config_files(home, environ):
        found |= dir_servers(directory, config_file, names)
    return found - set(adapters.ELCAP_SERVERS)


def dir_servers(directory: Path, config_file: Path, names: frozenset[str]) -> set[str]:
    """The MCP servers one config dir registers: its user config's, at user level and per project, and its plugins'."""
    config = adapters.read_object(config_file)
    projects = config.get("projects")
    found = adapters.names_in(config, "mcpServers")
    found |= set().union(*(adapters.names_in(entry, "mcpServers") for entry in (projects.values() if isinstance(projects, dict) else [])))
    pairs = installs(directory)
    plugins = {plugin_id.split("@")[0] for plugin_id, _ in pairs}
    return found | set().union(*(plugin_provides(plugin_id, install, plugins, names) for plugin_id, install in pairs))


def session_servers(home: Path, environ: Mapping[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    """The MCP servers a session can have from the config dir it runs on (`$CLAUDE_CONFIG_DIR`, which its hooks inherit,
    else the default) and from `repo`. A listed server may still be disabled or down; a claude.ai connector is in no file."""
    named = environ.get("CLAUDE_CONFIG_DIR", "")
    directory = Path(named).expanduser() if named else home / CONFIG
    return shared_servers(repo) | dir_servers(directory, (directory if named else home) / USER_CONFIG, names)


def code_lines(text: str) -> set[int]:
    """Indexes of the lines that start inside a code fence, or inside an inline code span: a backtick run closed by
    one of the same length within its paragraph (CommonMark). Claude Code's import parsing skips both."""
    starts, inside, fence = [0] + [m.end() for m in re.finditer("\n", text)], set(), ""
    for index, line in enumerate(text.split("\n")):
        mark = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence or mark:
            inside.add(index)
            opened = mark.group(1) if mark else ""
            fence = "" if fence and opened.startswith(fence) else fence or opened
    for paragraph in re.finditer(r"(?:^[ \t]*\S.*\n?)+", text, re.M):
        for code in re.finditer(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", paragraph.group(), re.S):
            first, last = paragraph.start() + code.start(), paragraph.start() + code.end()
            inside.update(index for index, start in enumerate(starts) if first < start < last)
    return inside


def import_problems(home: Path, source: Path) -> list[str]:
    """Why a managed `@` import in ~/.claude/CLAUDE.md would not load: inside code (every copy), or a missing file."""
    from harness.install import install_blocks  # deferred: install_blocks imports this module

    path = home / INSTRUCTIONS
    addons = adapters.addon_dirs(source, adapters.enabled(home))
    targets = re.findall(r"^@(\S+)$", install_blocks.global_rule_imports(source, addons), re.M)
    if not targets or not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    lines, code, problems = text.split("\n"), code_lines(text), []
    for target in targets:
        found = [index for index, line in enumerate(lines) if line.strip() == f"@{target}"]
        resolved = home / target[2:] if target.startswith("~/") else path.parent / Path(target).expanduser()
        if found and all(index in code for index in found):
            problems.append(f"@{target} sits inside a code span or fence, so Claude Code skips it")
        elif found and not resolved.exists():
            problems.append(f"@{target} names a missing file")
    return problems
