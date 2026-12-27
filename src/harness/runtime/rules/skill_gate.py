"""The skill-gate rules (`contract.json`: `skill-gate`, `skill-gate-tool`, `lookup-gate`, `skill-seen`, `skill-reset`), one
module serving the event each rule is declared for. The table is `hooks/lib/skill-gates.json`.

A skill's description cannot make a model load it: the harness only offers it. So the calls that need one are gated.
`pre_shell` and `pre_tool` judge a shell command, an edit or a tool call against the table; a matching call
of a session and agent whose skill was not loaded is denied, naming the skills to load, up to `MAX_ASKS` times per
skill. A call needing only skills asked for that often passes, so a harness without a skill tool cannot loop, and the
skip is one line of the guard log (`SKIP_RULE`). A deny within `WINDOW` seconds of the last counted ask is not counted,
so one batch of parallel calls spends one ask, not all of them, before the agent has read a deny. `post_tool` records a
skill the agent loaded itself: a Skill tool call, or a shell or read call naming its SKILL.md. A `session_start` after a
compaction clears the main agent's loaded skills and asks, whose text the summary dropped, so the next gated call asks
again. A skill missing from the skills dir, an event without a session, or an edit outside the cwd is never gated.
State is one small file per session and agent, appended to, never rewritten except by a compaction: `loaded <skill>`
and `asked <skill> <epoch>` lines (a bare name, the old form, is loaded); files older than `KEEP_DAYS` are removed when
one is written.

The code-search lookup (`LOOKUP`) follows the same asks, skips and state, with a call to a code-search server in place
of a loaded skill: the `Explore` agent's first shell command or text search waits for one. The servers are the
event's `code_search`, which `elcap hook` resolves for the repository (its AGENTS.md `mcp:` line, else the home role map);
`post_tool` records any call, failed or not, to one of them, so an unreachable server or an unindexed repository costs
one attempt. The role map is one for HOME, so a call is held only for a server the session's own config registers
(`present`). Whether a registered server is connected no hook payload says: an agent without its tools passes a shell
command that carries the note (`LOOKUP_NOTE`), or its second Grep or Glob, which has no place for one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.guard.denial import deny
from harness.targets import claude_code
from lib.runtime import RuntimePaths

RULE = "skill-gate"  # one off switch for every event it serves: EL_CAPITAN_GUARD_SKILL_GATE=off
KEEP_DAYS = 3
MAX_ASKS = 4  # denies per skill, session and agent before a call needing it passes as a logged skip
DEFAULT_WINDOW = 5.0  # seconds after a counted ask in which another deny for that name is not counted; the suites set it to 0
SKIP_RULE = "skill-gate-skipped"
EDIT_FIELDS = ("file_path", "path", "notebook_path")
# The lookup: the agent types it binds, the tools it holds back (`Shell` is the shell), and the servers that count
# (those claude-code.json's post_tool matcher reports).
LOOKUP = "code-search"
LOOKUP_AGENTS = re.compile(r"^Explore$")
LOOKUP_TOOLS = re.compile(r"^(Shell|Grep|Glob)$")
LOOKUP_SERVER = re.compile("sourcerer")
LOOKUP_ONE_CALL = "One call is enough to continue, even if it fails or the repository is not indexed."
LOOKUP_ASKS = 1  # counted denies of a Grep or Glob, which cannot carry the note
LOOKUP_NOTE = re.compile(r"#\s*code search unreachable")
LOOKUP_NONE = (
    "If none of these tools is available to you, write `code search unreachable: used text search` in your output; end a shell command "
    "with `# code search unreachable`, which lets it pass, and repeat a Grep or Glob."
)
LOOKUP_ASK = "An explorer starts in the code index, not the shell or a text search: look for the code there first"


def window(env: Mapping[str, str]) -> float:
    text = env.get("EL_CAPITAN_SKILL_GATE_WINDOW", "")
    return float(text) if re.fullmatch(r"\d+(\.\d+)?", text) else DEFAULT_WINDOW


def state_file(state: Path, event: dict) -> Path | None:
    session = str(event.get("session") or "")
    if not session:
        return None
    agent = re.sub(r"[^\w.-]", "_", str(event.get("agent_id") or "main"))[:64]
    return state / f"{hashlib.sha256(session.encode()).hexdigest()[:24]}-{agent}.txt"


def read_state(path: Path | None) -> tuple[set[str], dict[str, list[float]]]:
    """(the skills loaded, each name's counted asks as epoch times) from the state file; a bare name, the old form, is
    loaded, and an ask without a time counts at 0."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path else []
    except OSError:
        return set(), {}
    loaded, asked = set(), {}
    for words in (line.split() for line in lines if line.strip()):
        if len(words) == 1 or words[0] == "loaded":
            loaded.add(words[-1])
        elif words[0] == "asked":
            stamp = next((word for word in words[2:3] if re.fullmatch(r"\d+(\.\d+)?", word)), "0")
            asked.setdefault(words[1], []).append(float(stamp))
    return loaded, asked


def append_state(path: Path, lines: list[str]) -> None:
    """Add records in one append, so a concurrent call's record is never replaced; then prune old files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("".join(f"{line}\n" for line in lines))
    cutoff = time.time() - KEEP_DAYS * 86400
    for old in path.parent.glob("*.txt"):
        prune(old, cutoff)


def log_skip(event: dict, names: list[str], log: Path) -> None:
    """One guard-log line for a call that passed without its skills: time, rule, harness and the skill names."""
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}\t{SKIP_RULE}\t{event.get('harness') or 'unknown'}\t{','.join(names)}\n")
    except OSError:
        return


def prune(path: Path, cutoff: float) -> None:
    """Remove a state file last written before `cutoff`; one another process already removed is no error."""
    try:
        if path.stat().st_mtime < cutoff:
            path.unlink()
    except OSError:
        return


def edited(event: dict) -> str:
    """The edited path relative to the cwd; "" for none, or for one outside the cwd."""
    fields = event.get("input") or {}
    raw = next((str(fields[key]) for key in EDIT_FIELDS if fields.get(key)), "")
    cwd = str(event.get("cwd") or "")
    if not raw or not cwd:
        return ""
    target = Path(raw) if Path(raw).is_absolute() else Path(cwd) / raw
    try:
        return Path(os.path.normpath(target)).relative_to(os.path.normpath(cwd)).as_posix()
    except ValueError:
        return ""


def wanted(event: dict, gates: dict, installed: set[str]) -> list[str]:
    """The installed skills this call needs, in table order; a read needs none."""
    if event.get("event") == "pre_read":
        return []
    command = str((event.get("input") or {}).get("command") or "")
    tool, path, cwd = str(event.get("tool") or ""), edited(event), str(event.get("cwd") or "")
    found = []
    for name, gate in gates.items():
        if name not in installed or ("repo" in gate and not re.search(gate["repo"], cwd)):
            continue
        if event.get("event") == "pre_shell":
            hit = "shell" in gate and command and re.search(gate["shell"], command)
        else:
            hit = ("tool" in gate and re.search(gate["tool"], tool)) or ("edit" in gate and path and re.search(gate["edit"], path))
        if hit:
            found.append(name)
    return found


def seen(event: dict, gates: dict) -> set[str]:
    """The gated skills a finished call loaded: the Skill tool's `skill`, or a SKILL.md path in a command or read."""
    fields = event.get("input") or {}
    if str(event.get("tool") or "") == "Skill":
        named = str(fields.get("skill") or fields.get("name") or "").rsplit(":", 1)[-1]
        return {named} & set(gates)
    text = " ".join(str(fields.get(key) or "") for key in ("command", *EDIT_FIELDS))
    return {name for name in gates if f"skills/{name}/SKILL.md" in text}


def lookup_servers(event: dict) -> list[str]:
    """The code-search servers that satisfy the lookup: the event's `code_search` names that `LOOKUP_SERVER` matches."""
    named = event.get("code_search")
    return [str(name) for name in named if LOOKUP_SERVER.search(str(name))] if isinstance(named, list) else []


def present(event: dict, servers: list[str], env: Mapping[str, str]) -> list[str]:
    """The `servers` this session can have: those its config dir or repository registers, and connectors, which only
    claude.ai lists. An event whose adapter cannot tell (no `servers_known`) keeps them all."""
    if not event.get("servers_known"):
        return servers
    home, checkout = Path(env.get("HOME") or Path.home()), str(event.get("checkout") or "")
    known = claude_code.session_servers(home, env, Path(checkout) if checkout else None, frozenset(servers))
    return [name for name in servers if name in known or name.startswith(claude_code.CONNECTOR)]


def asked_out(name: str, times: list[float], event: dict, env: Mapping[str, str], now: float) -> bool:
    """Whether `name` was asked for often enough that the call passes. A Grep or Glob owing the lookup passes after
    `LOOKUP_ASKS`, once the batch that spent the ask is over."""
    if name == LOOKUP and event.get("tool") != "Shell":
        return len(times) >= LOOKUP_ASKS and now - max(times) >= window(env)
    return len(times) >= MAX_ASKS


def owed(event: dict, servers: list[str]) -> list[str]:
    """[LOOKUP] when this call must wait for a code-search call; [] with no server to make it on."""
    agent, tool = str(event.get("agent_type") or ""), str(event.get("tool") or "")
    if not servers or not LOOKUP_AGENTS.search(agent) or not LOOKUP_TOOLS.search(tool):
        return []
    return [LOOKUP]


def message(skills: Path, names: list[str], servers: list[str]) -> str:
    """What the deny says: the skills to load, then the lookup to make. It never says the gate gives up after its asks,
    which would teach the agent to wait it out; for an agent without the lookup's tools it names the note."""
    loads, parts = [name for name in names if name != LOOKUP], []
    if loads:
        shells = ", ".join(f"`cat {skills / name / 'SKILL.md'}`" for name in loads)
        parts.append(f"Load the {', '.join(f'`{name}`' for name in loads)} skill{'s' * (len(loads) > 1)} first (the Skill tool, or {shells}).")
    if LOOKUP in names:
        tools = " or ".join(f"`mcp__{server}__*`" for server in servers)
        parts.append(f"{LOOKUP_ASK} (`{LOOKUP}`: {tools}; load a deferred tool with ToolSearch). {LOOKUP_ONE_CALL} {LOOKUP_NONE}")
    return f"{' '.join(parts)} Then redo this call following it."


def verdict(event: dict, gates: dict, skills: Path, state: Path, log: Path, env: Mapping[str, str]) -> str:
    """The deny's message, else "": records what the call loaded or was asked for in the session's state file."""
    path = state_file(state, event)
    if path is None:
        return ""
    loaded, asked = read_state(path)
    servers = lookup_servers(event)
    if event.get("event") == "session_start":
        if event.get("source") == "compact" and path.exists():
            path.write_text("", encoding="utf-8")  # the summary dropped the skills' text: their asks start over too
        return ""
    if event.get("event") == "post_tool":
        tool = str(event.get("tool") or "")
        made = {LOOKUP} if any(tool.startswith(f"mcp__{server}__") for server in servers) else set()
        if found := (seen(event, gates) | made) - loaded:
            append_state(path, [f"loaded {name}" for name in sorted(found)])
        return ""
    installed = {name for name in gates if (skills / name / "SKILL.md").is_file()}
    missing = [name for name in [*wanted(event, gates, installed), *owed(event, servers)] if name not in loaded]
    if LOOKUP in missing:
        servers = present(event, servers, env)
        noted = LOOKUP_NOTE.search(str((event.get("input") or {}).get("command") or ""))
        if servers and noted:
            append_state(path, [f"loaded {LOOKUP}"])
            log_skip(event, [LOOKUP], log)
        if noted or not servers:
            missing.remove(LOOKUP)
    now = time.time()
    ask = [name for name in missing if not asked_out(name, asked.get(name, []), event, env, now)]
    if not ask:
        if missing:
            log_skip(event, missing, log)
        return ""
    counted = [name for name in ask if now - max(asked.get(name, [0.0])) >= window(env)]
    if counted:
        append_state(path, [f"asked {name} {now:.3f}" for name in counted])
    return message(skills, ask, servers)


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    """The event's denial, else {}. With no `~/.agent/skills` directory nothing is gated."""
    paths = RuntimePaths.default(Path(env.get("HOME") or Path.home()))
    skills = paths.agent / "skills"
    if not skills.is_dir():
        return {}
    gates = json.loads((hooks / "lib" / "skill-gates.json").read_text(encoding="utf-8"))["skills"]
    said = verdict(event, gates, skills, paths.state / "skill-gate", paths.state / "guard.log", env)
    return deny(RULE, said, "", str(event.get("harness") or ""), env) if said else {}
