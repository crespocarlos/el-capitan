"""Claude Code: hooks and permissions merged into each config dir's settings.json, always-on rules imported from
~/.claude/el-capitan, ~/.claude/agents and ~/.claude/skills. Payloads carry `tool_input` and `tool_response`;
a deny is exit 2 with the reason on stderr, context is stdout (`additionalContext` after a tool call), a stop goes on
with `decision: block`. Cursor also runs the Claude-format hooks it finds (`cursor_version` in the payload): while
~/.cursor/hooks.json registers el-capitan's hooks, that copy does nothing here. `import_problems` says why a managed
`@` import in ~/.claude/CLAUDE.md would not load.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from crew.harness import adapters, cursor

ID = "claude-code"
CONFIG = ".claude"  # the default config dir under HOME, and a project's settings folder
USER_CONFIG = ".claude.json"  # the default dir's user-scope config, beside it; any other dir keeps it inside
SETTINGS = f"{CONFIG}/settings.json"
INSTRUCTIONS = f"{CONFIG}/CLAUDE.md"
AGENTS = f"{CONFIG}/agents"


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
    }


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
    tool = adapters.text(payload.get("tool_name") or payload.get("notification_type"))
    tool = "Bash" if tool == "Shell" else tool  # Cursor's copy names the shell `Shell`
    event = {
        "harness": harness,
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
    }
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
    """The Claude-shaped `hooks` object: one entry per native event and matcher, each running `crew-hook.py`."""
    found: dict[str, list] = {}
    for entry in adapters.registrations(harness, adapters.hooks_dir(checkout)):
        hook = {"type": "command", "timeout": entry["timeout"], "command": entry["command"]}
        found.setdefault(entry["event"], []).append({**({"matcher": entry["matcher"]} if entry["matcher"] else {}), "hooks": [hook]})
    return found


def render(checkout: Path, home: Path) -> dict[str, tuple[str, str]]:
    """Every file this harness reads, relative to HOME: the settings fragment install merges into each config dir
    (`merge`), the user-scope MCP servers (`servers`, in ~/.claude.json), the rules the imports name, the agents and the
    skills."""
    fragment = {"permissions": adapters.manifest(ID)["permissions"], "hooks": hooks(checkout)}
    found = {SETTINGS: ("merge", json.dumps(fragment, indent=2) + "\n"), USER_CONFIG: ("servers", adapters.crew_servers(home))}
    found.update({f"{CONFIG}/el-capitan/{rule.stem}.md": ("link", str(rule)) for rule in adapters.rules(checkout)})
    found.update(adapters.agent_entries(checkout, home, AGENTS))
    found.update(adapters.skill_links(checkout, home, f"{CONFIG}/skills"))
    return found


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
    from crew.harness import install_blocks  # deferred: install_blocks imports this module

    path = home / INSTRUCTIONS
    targets = re.findall(r"^@(\S+)$", install_blocks.global_rule_imports(source), re.M)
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
