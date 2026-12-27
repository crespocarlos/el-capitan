"""Claude Code's sessions: its logs under each config folder, and its own list of running ones (`claude agents --json`)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from harness.install.install_blocks import config_dirs
from harness.sessions.log import Log, Step, Touch, blocks, follow, mapping, moment, recent
from harness.sessions.touches import of_command

NAME = "claude-code"
PATTERNS = ("projects/*/*.jsonl", "projects/*/*/subagents/agent-*.jsonl")
WANTED = (b'"type":"assistant"', b'"type": "assistant"', b'"ai-title"', b'"agent-name"', b'"type":"user"', b'"type": "user"')
CHANGING = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
TIMEOUT = 10  # seconds for Claude Code to list its sessions
ASKED = "asked you"
# Its states as the other harnesses' are named.
WORDS = {"busy": "working", "idle": "turn ended", "done": "turn ended", "failed": "turn failed", "blocked": ASKED}


@dataclass
class Running:
    """One session Claude Code lists: its state, in the words of every harness (`WORDS`), and what it needs from its user."""

    account: Path
    session: str
    state: str
    needs: str
    cwd: str
    name: str
    background: bool


def accounts(home: Path) -> list[Path]:
    return [folder for folder in config_dirs(home) if (folder / "projects").is_dir()]


def logs(home: Path, since: float) -> list[Log]:
    """Each log once: two accounts may share one `projects` folder through a link."""
    found: dict[str, Log] = {}
    for account in accounts(home):
        for path in recent(account, PATTERNS, since):
            agent = path.parent.name == "subagents"
            session = path.parent.parent.name if agent else path.stem
            found.setdefault(os.path.realpath(path), Log(path, NAME, session, account, agent))
    return list(found.values())


def take(log: Log, row: dict) -> None:
    kind = row.get("type")
    if kind == "ai-title":
        log.title = log.title or str(row.get("aiTitle") or "")
    elif kind == "agent-name":
        log.title = str(row.get("agentName") or "") or log.title
    elif kind in ("assistant", "user"):
        log.known += 1
        log.cwd, log.branch = str(row.get("cwd") or log.cwd), str(row.get("gitBranch") or "")
        log.version = str(row.get("version") or log.version)
        if kind == "assistant":
            reply(log, row)


def reply(log: Log, row: dict) -> None:
    message = mapping(row.get("message"))
    touches: list[Touch] = []
    for block in blocks(message):
        if block.get("type") != "tool_use":
            continue
        given = mapping(block.get("input"))
        if path := given.get("file_path") or given.get("notebook_path"):
            touches.append(Touch(str(path), block.get("name") in CHANGING))
        if command := given.get("command"):
            touches += of_command(str(command), log.cwd)
    usage = message.get("usage")
    log.replies += 1
    log.counted += isinstance(usage, dict)
    key = str(message.get("id") or row.get("uuid") or "")
    model = str(message.get("model") or "unknown")
    if isinstance(usage, dict) and usage.get("speed") == "fast":
        model += " fast"  # costs more; it has no price of its own here, so it reads as unpriced and not as cheap
    log.steps.append(Step(moment(row.get("timestamp")), log.cwd, log.branch, tuple(touches), key, usage if isinstance(usage, dict) else None, model))


def read(log: Log) -> Log:
    return follow(log, take, WANTED)


def running(home: Path) -> tuple[list[Running], list[str]]:
    """(the sessions Claude Code lists for every account, what could not be asked)."""
    program = shutil.which("claude")
    folders = accounts(home)
    if not program:
        return [], ["Claude Code: `claude` is not on PATH, so what its sessions do now is not available"] if folders else []
    found, notes = [], []
    for account in folders:
        # The default folder is named by no variable: naming it makes Claude Code look for another sign-in.
        environ = {name: value for name, value in os.environ.items() if name != "CLAUDE_CONFIG_DIR"}
        if not default(account, home):
            environ["CLAUDE_CONFIG_DIR"] = str(account)
        try:
            asked = subprocess.run([program, "agents", "--json"], capture_output=True, text=True, timeout=TIMEOUT, check=True, env=environ, cwd=home)
            listed = json.loads(asked.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            listed = None
        if not isinstance(listed, list):
            notes.append(f"Claude Code: {account.name} did not list its sessions, so what they do now is not available")
            continue
        rows = [row for row in listed if isinstance(row, dict) and row.get("sessionId") and (row.get("state") or row.get("status"))]
        found += [entry(account, row) for row in rows]
        if len(rows) < len(listed):
            notes.append(f"Claude Code: {account.name} listed {len(listed) - len(rows)} sessions in an unknown format, so what those do now is not available")
    return found, notes


def entry(account: Path, row: dict) -> Running:
    """`waiting` is an open dialog, which holds a turn up. `blocked` alone is a turn that ended with a question, or on a
    usage limit: nothing runs, and it stays so for weeks. A background session has a `state`, one in a terminal only a
    `status`."""
    state, status = str(row.get("state") or ""), str(row.get("status") or "")
    needs = str(row.get("waitingFor") or "an answer") if status == "waiting" else ""
    return Running(
        account,
        str(row["sessionId"]),
        WORDS.get(state or status, state or status),
        needs,
        str(row.get("cwd") or ""),
        str(row.get("name") or ""),
        row.get("kind") == "background",
    )


def resume(log: Log, home: Path) -> str:
    """The command that opens the session again."""
    return f"{program_for(log.account, home)} --resume {log.session}"


def default(account: Path, home: Path) -> bool:
    return account == home / ".claude"


def program_for(account: Path, home: Path) -> str:
    """`claude` as typed for this account."""
    return "claude" if default(account, home) else f"CLAUDE_CONFIG_DIR={account} claude"
