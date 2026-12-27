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
from harness.runtime.questions import PATCHED, answers, open_call, rows
from harness.targets import adapters
from lib.files import checkout, utc_stamp
from lib.runtime import RuntimePaths

SETTLE = 3.0  # seconds: the harness writes the call itself to the log just after the question opens
DELAY = 60.0  # seconds a question stays open before it is sent
WATCH = 3600.0  # seconds a sent message is watched for its answer
LONGEST = 300  # characters of a command or question sent
HIDDEN = "•••"

NAMED = (
    r"[\w-]*(?:token|secret|password|passwd|pwd|passphrase|(?<![a-z])pass(?![a-z])"
    r"|api[_-]?key|access[_-]?key|private[_-]?key|credential)[\w-]*"
)
VALUE = r"(?:\\*\"[^\"]*(?:\"|$)|\\*'[^']*(?:'|$)|[^\s\"']+)"  # a quote may be escaped, or never closed
MASKS = (
    (re.compile(r"(?i)(authorization\\*[\"']?\s*[=:]\s*)[^\"'\n]+"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)({NAMED}\\*[\"']?\s*[=:]\s*){VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)(--?{NAMED}\s+){VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)(\b(?:login|sshpass)\b[^|;&]*?\s-p\s+){VALUE}"), rf"\1{HIDDEN}"),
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
    """`text` masked, then shortened; a note in its place when a known token pattern or gitleaks still finds a secret, or
    either cannot be checked."""
    clean = masked(text)
    try:
        known = (checkout() / "hooks" / "lib" / "token-patterns.ere").read_text(encoding="utf-8").strip()
        argv = [gitleaks_path(os.environ), "stdin", "--no-banner", "-l", "error"]
        cleared = (
            not re.search(known, clean) and subprocess.run(argv, input=clean + "\n", capture_output=True, text=True, timeout=20, check=False).returncode == 0
        )
    except (OSError, subprocess.SubprocessError):
        cleared = False
    if not cleared:
        return "(text left out: it could not be cleared of secrets)"
    return clean if len(clean) <= LONGEST else clean[:LONGEST].rstrip() + "…"


def message(event: dict) -> str:
    """What the phone shows: which harness, where, and what it waits for."""
    return f"{adapters.manifest(event['harness'])['name']} in {Path(event.get('cwd') or '').name or 'an unknown folder'} {asks(event)}"


def asks(event: dict) -> str:
    """What the session waits for, with its secrets masked."""
    fields, tool = event.get("input") or {}, event.get("tool") or ""
    if questions := fields.get("questions"):
        lines = []
        for asked in questions:
            lines += [str(asked.get("question") or ""), *(f"- {option.get('label')}" for option in asked.get("options") or [])]
        return f"asks:\n{safe(chr(10).join(lines))}"
    command = str(fields.get("command") or "")
    if command and tool == "Shell":
        return f"wants to run:\n{safe(command)}"
    # Another tool's `command` can hold a file's text: Codex puts the whole patch there, so only its file names are sent.
    if paths := fields.get("file_path") or "\n".join(PATCHED.findall(command)):
        return f"wants to use {tool} on:\n{safe(str(paths))}"
    return f"wants to use {tool}" if tool else "has stopped and is waiting for you"


class Question:
    """One open question, followed in the session's log and by the harness process that asked it."""

    def __init__(self, event: dict, pid: int, opened: int) -> None:
        """`opened` is the log's size when the question opened: what it held then is no answer."""
        log = event.get("log")
        self.log = Path(log) if isinstance(log, str) and log and Path(log).is_file() else None
        self.pid = pid
        self.fields = event.get("input") or {}
        self.asks = bool(event.get("tool"))  # a call waits, and the log will name it; else the session just stopped
        self.before = rows(self.log.read_bytes()[:opened]) if self.log and self.asks else []
        self.call = ""
        self.size = self.log.stat().st_size if self.log and not self.asks else -1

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
        """Answered, or its session ended. When no call waits, any new entry counts as the answer. Claude Code can write
        the call to its log many seconds late, so until it is there the question is open."""
        if self.ended():
            return True
        if not self.log or not self.log.is_file() or (size := self.log.stat().st_size) == self.size:
            return False
        if not self.asks:
            return True
        self.size = size  # the next look reads the log only when it grew
        log = rows(self.log.read_bytes())
        self.call = self.call or open_call(log, self.fields, self.before)
        return bool(self.call) and any(answers(row, self.call) for row in log)


def follow(given: dict, sleep: Callable[[float], None] = time.sleep) -> list[str]:
    """Wait, send, and mark the answer; each channel's outcome for the log, none when the question closed in time. A
    channel that fails does not keep the others from sending."""
    event = given["event"]
    sleep(SETTLE)
    question = Question(event, given.get("pid") or 0, given.get("opened") or 0)
    if not question.log:
        return ["not sent: the session has no log that would show your answer"]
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
            sent[name], missed = channel(name).send(where, text)
            outcomes[name] = f"sent, but {missed}" if missed else "sent"
        except ValueError as error:
            outcomes[name] = f"failed: {error}"
    waited = 0.0
    while any(receipt is not None for receipt in sent.values()) and waited < WATCH:
        if question.closed():
            for name, receipt in sent.items():
                if receipt is None:
                    continue
                try:
                    channel(name).update(given["to"][name], receipt, f"{text}\n\n✔ No longer waiting")
                except ValueError as error:
                    outcomes[name] = f"sent, but not marked as answered: {error}"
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
