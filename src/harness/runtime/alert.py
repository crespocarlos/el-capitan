"""The process the `phone-alert` rule starts for one open question: it waits a minute, sends one message to each channel
(`harness.runtime.channels`) when the question is still open, and marks that message once it is closed. The session's own
log says when: it stays quiet while a question is open. Secrets are masked before anything reaches a channel, and a text
gitleaks cannot clear is left out."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from harness.runtime.channels import channel
from harness.runtime.guard.credentials import gitleaks_path
from harness.targets import adapters
from lib.files import utc_stamp
from lib.runtime import RuntimePaths

SETTLE = 3.0  # seconds: the harness writes the call itself to the log just after the question opens
DELAY = 60.0  # seconds a question stays open before it is sent
WATCH = 3600.0  # seconds a sent message is watched for its answer
LONGEST = 300  # characters of a command or question sent
HIDDEN = "•••"
# The log entries that show a call was answered; a hook's own entry may name the call while the question is open.
ANSWERS = frozenset({"call-started", "declined-call", "user"})

NAMED = r"[\w-]*(?:token|secret|password|passwd|pwd|api[_-]?key|access[_-]?key|private[_-]?key|credential)[\w-]*"
VALUE = r"(?:\"[^\"]*\"|'[^']*'|[^\s\"']+)"
MASKS = (
    (re.compile(r"(?i)(authorization[\"']?\s*[=:]\s*)[^\"'\n]+"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)({NAMED}[\"']?\s*[=:]\s*){VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)(--?{NAMED}\s+){VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)\b(bearer|basic)\s+{VALUE}"), rf"\1 {HIDDEN}"),
    (re.compile(r"(\s(?:-u|--user)[\s=]*)[\"']?[^\s:\"']+:[^\s\"']+[\"']?"), rf"\1{HIDDEN}"),
    (re.compile(rf"(\s-p)(?=\S){VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(r"(://)[^/\s@]+@"), rf"\1{HIDDEN}@"),
    (re.compile(r"(?<![\w+-])(?=[\w+.:-]*\d)(?=[\w+.:-]*[A-Za-z])[\w+.:-]{24,}"), HIDDEN),
)


def masked(text: str) -> str:
    """`text` with every value that looks like a password, a key or a token replaced."""
    for pattern, kept in MASKS:
        text = pattern.sub(kept, text)
    return text


def safe(text: str) -> str:
    """`text` masked, then shortened; a note in its place when gitleaks still finds a secret or cannot run."""
    clean = masked(text)
    try:
        argv = [gitleaks_path(os.environ), "stdin", "--no-banner", "-l", "error"]
        cleared = subprocess.run(argv, input=clean + "\n", capture_output=True, text=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        cleared = False
    if not cleared:
        return "(text left out: it could not be cleared of secrets)"
    return clean if len(clean) <= LONGEST else clean[:LONGEST].rstrip() + "…"


def message(event: dict) -> str:
    """What the phone shows: which harness, where, and what it waits for."""
    who = f"{adapters.manifest(event['harness'])['name']} in {Path(event.get('cwd') or '').name or 'an unknown folder'}"
    fields, tool = event.get("input") or {}, event.get("tool") or ""
    if questions := fields.get("questions"):
        lines = []
        for asked in questions:
            lines += [str(asked.get("question") or ""), *(f"- {option.get('label')}" for option in asked.get("options") or [])]
        return f"{who} asks:\n{safe(chr(10).join(lines))}"
    if command := fields.get("command"):
        return f"{who} wants to run:\n{safe(str(command))}"
    if path := fields.get("file_path"):
        return f"{who} wants to use {tool} on:\n{safe(str(path))}"
    return f"{who} wants to use {tool}" if tool else f"{who} has stopped and is waiting for you"


def rows(path: Path) -> list[dict]:
    """The whole JSON lines of a session log; a line still being written is left for the next read."""
    found = []
    for line in path.read_bytes().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            found.append(row)
    return found


def open_call(log: list[dict], fields: dict) -> str:
    """The id of the newest call that asks: Claude Code's with this input, Codex's last; empty when the log has none."""
    for row in reversed(log):
        payload, said = row.get("payload"), row.get("message")
        if isinstance(payload, dict) and str(payload.get("type")).endswith("_call") and payload.get("call_id"):
            return str(payload["call_id"])
        content = said.get("content") if isinstance(said, dict) else None
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("input") == fields:
                return str(item.get("id") or "")
    return ""


def answers(row: dict, call: str) -> bool:
    """Whether this log entry shows that `call` was allowed, refused or finished."""
    payload = row.get("payload")
    if isinstance(payload, dict):
        return payload.get("call_id") == call and not str(payload.get("type")).endswith("_call")
    return row.get("type") in ANSWERS and call in json.dumps(row)


class Question:
    """One open question, followed in the session's log and by the harness process that asked it."""

    def __init__(self, event: dict, pid: int) -> None:
        log = event.get("log")
        self.log = Path(log) if isinstance(log, str) and log and Path(log).is_file() else None
        self.pid = pid
        self.call = open_call(rows(self.log), event.get("input") or {}) if self.log else ""
        self.size = -1 if self.call or not self.log else self.log.stat().st_size

    def ended(self) -> bool:
        """Whether the harness process that asked is gone."""
        try:
            os.kill(self.pid or os.getpid(), 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        return False

    def closed(self) -> bool:
        """Answered, or its session ended. In a log that does not name the call, any new entry counts as the answer."""
        if self.ended():
            return True
        if not self.log or not self.log.is_file() or (size := self.log.stat().st_size) == self.size:
            return False
        if not self.call:
            return True
        self.size = size  # the next look reads the log only when it grew
        return any(answers(row, self.call) for row in rows(self.log))


def follow(given: dict, sleep: Callable[[float], None] = time.sleep) -> list[str]:
    """Wait, send, and mark the answer; each channel's outcome for the log, none when the question closed in time. A
    channel that fails does not keep the others from sending."""
    event = given["event"]
    sleep(SETTLE)
    question = Question(event, given.get("pid") or 0)
    waited = SETTLE
    while waited < DELAY:
        if question.closed():
            return []
        sleep(2.0)
        waited += 2.0
    if question.closed():
        return []
    text, outcomes, sent = message(event), {}, {}
    for name, where in given["to"].items():
        try:
            sent[name] = channel(name).send(where, text)
            outcomes[name] = "sent"
        except ValueError as error:
            outcomes[name] = f"failed: {error}"
    waited = 0.0
    while question.log and any(receipt is not None for receipt in sent.values()) and waited < WATCH:
        if question.closed():
            for name, receipt in sent.items():
                if receipt is None:
                    continue
                try:
                    channel(name).update(given["to"][name], receipt, f"{text}\n\n✔ No longer waiting")
                except ValueError as error:
                    outcomes[name] = f"failed: {error}"
            break
        sleep(5.0)
        waited += 5.0
    return [f"{name} {outcome}" for name, outcome in outcomes.items()]


def main() -> int:
    given = json.loads(sys.stdin.read())
    if outcomes := follow(given):
        state = RuntimePaths.default().state
        state.mkdir(parents=True, exist_ok=True)
        with (state / "alerts.log").open("a", encoding="utf-8") as log:
            log.writelines(f"{utc_stamp()} {given['event']['harness']} {outcome}\n" for outcome in outcomes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
