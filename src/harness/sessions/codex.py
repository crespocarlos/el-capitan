"""Codex's sessions: its rollout logs, which hold each turn's start and end, the tokens, and a question it asks its user.

An approval is in no log until its command ends, so approvals come from the `open-question` rule alone.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from harness.runtime.questions import PATCHED
from harness.sessions.log import Log, Step, Touch, follow, mapping, moment, recent
from harness.sessions.touches import full, of_command

NAME = "codex"
PATTERNS = ("sessions/*/*/*/*.jsonl",)
WANTED = (b'"session_meta"', b'"turn_context"', b'"event_msg"', b'_call"', b'_call_output"', b'"role":"assistant"')
QUESTION = "request_user_input"  # the tool's name, with or without its `_async` ending
TURNS = {"task_started": "open", "task_complete": "ended", "turn_aborted": "stopped"}
COMMAND = re.compile(r"\b(?:cmd|command)\"?\s*:\s*(\"(?:[^\"\\]|\\.)*\")")
FOLDER = re.compile(r"\bworkdir\"?\s*:\s*(\"(?:[^\"\\]|\\.)*\")")


def account(home: Path) -> Path:
    return Path(os.environ.get("CODEX_HOME") or home / ".codex")


def logs(home: Path, since: float) -> list[Log]:
    folder = account(home)
    return [Log(path, NAME, path.stem[-36:], folder) for path in recent(folder, PATTERNS, since)]  # the name ends in the session's UUID


def take(log: Log, row: dict) -> None:
    payload = mapping(row.get("payload"))
    kind, at = str(payload.get("type") or ""), moment(row.get("timestamp"))
    own = int(row.get("ordinal") or 0) >= log.before.get("own", 0)
    if row.get("type") == "session_meta":
        log.known += 1
        opened(log, payload)
    elif row.get("type") == "turn_context":
        log.cwd = str(payload.get("cwd") or log.cwd)
        log.before["model"] = str(payload.get("model") or "")
    elif kind in TURNS:
        log.known += 1
        log.turn, log.asks = TURNS[kind], ""
    elif kind == "user_message" or (kind.endswith("_call_output") and payload.get("call_id", "") == log.before.get("question")):
        log.asks = ""
    elif kind == "message" and payload.get("role") == "assistant":
        log.replies += own or "ordinal" not in row  # without one its tokens are skipped, and `unknown` has to say so
    elif kind == "token_count" and own:
        used(log, mapping(payload.get("info")), at)
    elif kind.endswith("_call"):
        call(log, payload, at)


def opened(log: Log, payload: dict) -> None:
    """The session's own entry. A subagent's log starts with its parent's history, whose tokens the parent's log counts."""
    if "cwd" in log.before:
        return
    log.before["cwd"] = log.cwd = str(payload.get("cwd") or "")
    log.branch = str(mapping(payload.get("git")).get("branch") or "")
    log.version = str(payload.get("cli_version") or "")
    if parent := payload.get("parent_thread_id"):
        log.agent, log.session = True, str(parent)
        log.before["own"] = int(payload.get("subagent_history_start_ordinal") or 0)


def call(log: Log, payload: dict, at: float) -> None:
    text = str(payload.get("arguments") or payload.get("input") or "")
    name = str(payload.get("name") or "")
    if name.startswith(QUESTION):
        log.asks, log.asked = question(text), at
        # The `_async` form returns at once; only its user's next message answers it.
        log.before["question"] = payload.get("call_id") if name == QUESTION else None
        return
    named = FOLDER.search(text)
    folder = literal(named[1]) if named else ""
    cwd = full(folder, log.cwd) if folder else log.cwd
    touches = [Touch(cwd)] if folder and cwd else []
    for command in COMMAND.findall(text):
        touches += of_command(literal(command), cwd or log.cwd)
    touches += [Touch(full(path.strip(), cwd or log.cwd), True) for path in PATCHED.findall(text.replace("\\n", "\n"))]
    if touches:
        log.steps.append(Step(at, log.cwd, log.branch, tuple(touches)))


def literal(quoted: str) -> str:
    """The text of a quoted string. A custom tool's input is JavaScript, whose escapes JSON does not all know: those
    stay as written, since only the folders and git commands in it matter."""
    try:
        return str(json.loads(quoted, strict=False))
    except ValueError:
        return quoted[1:-1].replace("\\n", "\n")


def question(text: str) -> str:
    try:
        asked = mapping(json.loads(text)).get("questions")
    except ValueError:
        asked = None
    titles = [str(item.get("title") or item.get("question") or "") for item in asked or [] if isinstance(item, dict)]
    return " / ".join(filter(None, titles)) or "a question"


def used(log: Log, info: dict, at: float) -> None:
    """One step for what the session used since its last count: Codex reports a running total, and may repeat it."""
    total, last = mapping(info.get("total_token_usage")), mapping(info.get("last_token_usage"))
    if not total:
        return
    log.counted += 1
    before = log.before.get("total")
    log.before["total"] = total
    spent = last if before is None else {name: int(total.get(name) or 0) - int(before.get(name) or 0) for name in total}
    if min(spent.values(), default=0) < 0:
        spent = last  # the total started again
    read, wrote = int(spent.get("cached_input_tokens") or 0), int(spent.get("cache_write_input_tokens") or 0)
    usage = {
        "input_tokens": max(0, int(spent.get("input_tokens") or 0) - read - wrote),
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": wrote,
        "output_tokens": int(spent.get("output_tokens") or 0),
    }
    if any(usage.values()):
        log.steps.append(Step(at, log.cwd, log.branch, (), f"{log.path.stem}:{log.counted}", usage, log.before.get("model") or "unknown"))


def read(log: Log) -> Log:
    return follow(log, take, WANTED)


def resume(log: Log, home: Path) -> str:
    return f"codex resume {log.session}"
