"""What agents actually did with lookups and skill gates: the baseline a lookup or gate change is judged by.

Reads the Claude Code transcripts under each config dir (`<dir>/projects/<folder>/<session>.jsonl`, and a subagent's
`<session>/subagents/agent-<id>.jsonl` with its `agentType` in the sibling `.meta.json`) changed on or after `since`,
and `guard.log` lines stamped on or after it. Per agent type it counts the transcripts that called a code-search
server, a docs server (the home role map's), or a text search (Grep, Glob, or a shell `grep`, `rg`, `find`, `ag`), and
those whose first search was a text search. Rates go through `outcome_schema.metric`, so a small sample is `not
measurable`. Whether a query was checked against the docs is not measured: telling a query edit apart needs content
heuristics this tool does not guess at.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from crew.core.memory.memory_claude import default_config_dirs
from crew.core.review.outcome_schema import metric
from crew.harness.runtime.mcp_roles import repo_roles
from crew.lib.cli import ToolError
from crew.lib.runtime import RuntimePaths

MAIN = "main"  # the agent type of a session's own transcript
SKIPPED = "skill-gate-skipped"
SHELL_SEARCH = re.compile(r"(^|[\s;|&(])(grep|rg|find|ag)\s")
DEFAULT_DAYS = 30


# One agent type: `agent`, `transcripts`, the transcripts with a `code_search`, `docs` or `text_search` call, those whose
# first search was text (`text_first`), each count's rate (`*_rate`, over transcripts; text_first's over the searching
# ones), and `status`: `measured`, or `not measurable` when a rate rests on too few transcripts.
Row = dict[str, float | int | str | None]


@dataclass
class SessionMetrics:
    since: str
    config_dirs: list[str]
    transcripts: int  # read in the window
    unreadable: int  # in the window but not readable as JSON lines
    servers: dict[str, list[str]]  # the roles counted: the home role map
    agents: list[Row]
    guard: dict[str, int]  # guard.log lines per rule in the window: a deny, or `skill-gate-skipped`
    skipped_skills: dict[str, int]  # per skill, the calls that passed after their asks


def kind_of(name: str, arguments: object, servers: dict[str, list[str]]) -> str:
    """`code_search`, `docs`, `text` or "" for one tool call."""
    for role in ("code_search", "docs"):
        if any(name.startswith(f"mcp__{server}__") for server in servers.get(role, [])):
            return role
    command = str(arguments.get("command") or "") if isinstance(arguments, dict) else ""
    return "text" if name in ("Grep", "Glob") or (name == "Bash" and SHELL_SEARCH.search(command)) else ""


def searches(path: Path, servers: dict[str, list[str]]) -> list[str] | None:
    """The kinds of the transcript's search calls in order; None when it cannot be read."""
    found = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        if '"tool_use"' not in line:
            continue
        try:
            content = (json.loads(line).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue
        calls = [block for block in (content if isinstance(content, list) else []) if isinstance(block, dict) and block.get("type") == "tool_use"]
        found.extend(kind for block in calls if (kind := kind_of(str(block.get("name") or ""), block.get("input"), servers)))
    return found


def agent_type(path: Path) -> str:
    """`main` for a session's transcript, else the subagent's `agentType` (`unknown` without its meta file)."""
    if path.parent.name != "subagents":
        return MAIN
    try:
        meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown"
    return str(meta.get("agentType") or "unknown") if isinstance(meta, dict) else "unknown"


def transcripts(config_dirs: list[Path], cutoff: float) -> list[Path]:
    """Every session and subagent transcript changed at or after `cutoff` (epoch seconds)."""
    found = []
    for directory in config_dirs:
        for pattern in ("projects/*/*.jsonl", "projects/*/*/subagents/agent-*.jsonl"):
            found += [path for path in directory.glob(pattern) if path.is_file() and path.stat().st_mtime >= cutoff]
    return sorted(found)


def guard_counts(log: Path, since: str) -> tuple[dict[str, int], dict[str, int]]:
    """(lines per rule, skipped calls per skill) of `guard.log` stamped on or after `since`."""
    rules: Counter[str] = Counter()
    skills: Counter[str] = Counter()
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}, {}
    for line in lines:
        fields = line.split("\t")
        if len(fields) < 2 or fields[0][:10] < since:  # noqa: PLR2004 - stamp and rule
            continue
        rules[fields[1]] += 1
        if fields[1] == SKIPPED and len(fields) > 3:  # noqa: PLR2004 - the skill names column
            skills.update(name for name in fields[3].split(",") if name)
    return dict(rules.most_common()), dict(skills.most_common())


def row(agent: str, kinds: list[list[str]]) -> Row:
    total, searching = len(kinds), sum(bool(found) for found in kinds)
    counts = {
        "code_search": (sum("code_search" in found for found in kinds), total),
        "docs": (sum("docs" in found for found in kinds), total),
        "text_search": (sum("text" in found for found in kinds), total),
        "text_first": (sum(bool(found) and found[0] == "text" for found in kinds), searching),
    }
    rates = {name: metric(name, count, over, name) for name, (count, over) in counts.items()}
    return {
        "agent": agent,
        "transcripts": total,
        **{name: count for name, (count, _) in counts.items()},
        **{f"{name}_rate": None if rate.value is None else round(rate.value, 2) for name, rate in rates.items()},
        "status": "measured" if all(rate.status == "measured" for rate in rates.values()) else "not measurable",
    }


def session_metrics(since: str = "", config_dir: list[str] | None = None) -> SessionMetrics:
    """How often each agent type called the code index, a docs server and a text search, and what the skill gate
    denied and let pass, over Claude Code transcripts and the guard log.

    Args:
        since: count transcripts changed and guard lines stamped on or after this ISO date (default: the last 30 days)
        config_dir: the Claude config dirs to read (default: every one install recorded)
    """
    try:
        start = date.fromisoformat(since) if since else (datetime.now(UTC) - timedelta(days=DEFAULT_DAYS)).date()
    except ValueError as error:
        raise ToolError("usage", f"since is not an ISO date: {since}", "since", "pass YYYY-MM-DD", 2) from error
    directories = [Path(name).expanduser() for name in config_dir] if config_dir else default_config_dirs()
    servers = repo_roles(None, Path.home())[0]
    cutoff = datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp()
    by_agent: dict[str, list[list[str]]] = {}
    unreadable = 0
    for path in transcripts(directories, cutoff):
        found = searches(path, servers)
        if found is None:
            unreadable += 1
            continue
        by_agent.setdefault(agent_type(path), []).append(found)
    guard, skipped = guard_counts(RuntimePaths.default().state / "guard.log", start.isoformat())
    return SessionMetrics(
        start.isoformat(),
        [str(directory) for directory in directories],
        sum(len(kinds) for kinds in by_agent.values()),
        unreadable,
        servers,
        [row(agent, kinds) for agent, kinds in sorted(by_agent.items(), key=lambda item: -len(item[1]))],
        guard,
        skipped,
    )
