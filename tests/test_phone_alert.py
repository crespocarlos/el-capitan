"""Phone alerts: which sessions start one, when an open question is sent, what is sent, and that no secret leaves."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from harness_fixtures import fill, fixture_for

from harness.runtime import alert
from harness.runtime.rules import phone_alert
from harness.targets import adapters
from scripts.maintenance.doctor_env import check_alerts

TOKEN = "12345:not-a-real-token"  # noqa: S105 - made up
COMMAND = "git push origin main"


def asked(harness: str, log: Path, cwd: Path) -> dict:
    """The event `elcap hook` gives the rule for this harness's waiting session."""
    native, payload = fixture_for(harness, "needs_you")
    filled = fill(payload, {"command": COMMAND, "cwd": str(cwd), "transcript": str(log), "session": "s"})
    assert isinstance(filled, dict)
    event = adapters.adapter(harness).normalize(native, filled)
    assert event and event["events"] == ["needs_you"], event
    return event


def claude_call(name: str, command: str) -> dict:
    fields = {"command": command, "description": "<string>"}
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": name, "name": "Bash", "input": fields}]}}


CLAUDE = [claude_call("other", "ls"), claude_call("asks", COMMAND)]
CODEX = [{"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "asks"}}]
CODEX_DONE = {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "asks"}}
CLAUDE_OTHER_DONE = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "other"}]}}


@pytest.mark.parametrize(
    ("harness", "log", "entry", "at", "sent"),
    [
        ("claude-code", CLAUDE, {"type": "call-started", "toolUseId": "asks"}, 10, []),
        ("claude-code", CLAUDE, {"type": "declined-call", "call": {"id": "asks"}}, 10, []),
        ("claude-code", CLAUDE, {"type": "call-started", "toolUseId": "asks"}, 90, ["sendMessage", "editMessageText"]),
        ("claude-code", CLAUDE, CLAUDE_OTHER_DONE, 10, ["sendMessage"]),  # parallel work is not the answer
        ("claude-code", CLAUDE, {"type": "attachment", "toolUseID": "asks"}, 10, ["sendMessage"]),  # nor is a hook's own entry
        ("codex", CODEX, CODEX_DONE, 10, []),
        ("codex", CODEX, CODEX_DONE, 90, ["sendMessage", "editMessageText"]),
        ("cursor", [{"role": "assistant"}], {"role": "user"}, 10, []),  # its log names no call: the next entry closes it
        ("cursor", [{"role": "assistant"}], {"role": "user"}, 90, ["sendMessage", "editMessageText"]),
    ],
)
def test_a_question_is_sent_once_it_stayed_open_a_minute(harness: str, log: list, entry: dict, at: int, sent: list, tmp: Path) -> None:
    path = tmp / "session.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in log), encoding="utf-8")
    calls: list[tuple[str, float]] = []
    clock = 0.0

    def sleep(seconds: float) -> None:
        nonlocal clock
        if clock < at <= clock + seconds:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        clock += seconds

    def send(token: str, method: str, fields: dict) -> dict:
        assert (token, fields["chat_id"]) == (TOKEN, "7")
        calls.append((method, clock))
        return {"message_id": 1}

    outcome = alert.follow({"event": asked(harness, path, tmp), "telegram": str(bot_folder(tmp)), "pid": 0}, send, sleep)
    assert [method for method, _ in calls] == sent
    assert outcome == ("sent" if sent else "")
    assert all(when >= 60 for _, when in calls)


def bot_folder(tmp: Path) -> Path:
    folder = tmp / "telegram"
    folder.mkdir(exist_ok=True)
    (folder / ".env").write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\n", encoding="utf-8")
    (folder / "access.json").write_text(json.dumps({"dmPolicy": "allowlist", "allowFrom": ["7"]}), encoding="utf-8")
    return folder


def test_the_message_says_who_where_and_what(tmp: Path) -> None:
    place = tmp / "shop"
    assert alert.message(asked("codex", tmp / "log", place)) == f"Codex in shop wants to run:\n{COMMAND}"
    assert alert.message(asked("cursor", tmp / "log", place)) == "Cursor app in shop has stopped and is waiting for you"
    claude = asked("claude-code", tmp / "log", place)
    question = {"questions": [{"question": "Which colour?", "options": [{"label": "Red"}, {"label": "Blue"}]}]}
    assert alert.message({**claude, "tool": "AskUserQuestion", "input": question}) == "Claude Code in shop asks:\nWhich colour?\n- Red\n- Blue"
    assert "BODY" not in alert.message({**claude, "tool": "Write", "input": {"file_path": "/a.py", "content": "BODY"}}), "a file's text is never sent"


SECRET = "hunter2hunter2"  # noqa: S105 - made up


@pytest.mark.parametrize(
    "command",
    [
        f"DB_PASSWORD={SECRET} make",
        f"DB_PASSWORD='{SECRET} {SECRET}' make",
        f"deploy --api-key {SECRET}",
        f"deploy --token={SECRET}",
        f"wget --header 'Authorization: Bearer {SECRET}' https://example.com",
        f"wget --header 'Authorization: token {SECRET}' https://example.com",
        f"fetch -u me:{SECRET} https://example.com",
        f"mysql -p{SECRET} shop",
        f"git clone https://me:{SECRET}@example.com/x.git",
        f"curl -d '{{\"password\": \"{SECRET}\"}}' https://example.com",
        f"send {SECRET}Abcdef0123456789",
        "x" * 290 + f" --token {SECRET}",  # masked before it is cut, so the cut never leaves half a secret
    ],
)
def test_no_secret_is_sent(command: str) -> None:
    said = alert.safe(command)
    assert "hunter" not in said, said
    assert len(said) <= alert.LONGEST + 1


def test_an_ordinary_command_stays_readable() -> None:
    for command in ("git push -u origin feat/phone-alerts", "mkdir -p a/b && rm -r build", "gh pr create --draft --title 'feat: x'"):
        assert alert.safe(command) == command


def test_text_that_cannot_be_scanned_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(alert, "gitleaks_path", lambda env: "/nonexistent/gitleaks")
    assert "git push" not in alert.safe(COMMAND)


def test_a_failed_send_never_names_the_token(tmp: Path) -> None:
    def refused(request: object, timeout: float) -> object:
        raise alert.urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(alert.urllib.request, "urlopen", refused)
        outcome = alert.follow({"event": asked("cursor", tmp / "none", tmp), "telegram": str(bot_folder(tmp))}, sleep=lambda seconds: None)
    assert outcome == "failed: Telegram answered HTTP 401"


def test_doctor_reports_an_alert_that_was_not_sent(tmp: Path) -> None:
    alerts = {"telegram": str(bot_folder(tmp)), "from": ["~/.codex"]}
    assert check_alerts(tmp, {"telegram": "", "from": []}) == []
    assert [line.level for line in check_alerts(tmp, alerts)] == ["ok"]
    (tmp / ".agent" / "state").mkdir(parents=True)
    (tmp / ".agent" / "state" / "alerts.log").write_text("x codex sent\nx codex failed: Telegram answered HTTP 401\n", encoding="utf-8")
    assert [line.level for line in check_alerts(tmp, alerts)] == ["WARN"]
    (tmp / "telegram" / ".env").unlink()
    assert [line.level for line in check_alerts(tmp, alerts)] == ["WARN"]


PERSONAL, WORK =".claude-personal/projects/x/s.jsonl", ".claude/projects/x/s.jsonl"


@pytest.mark.parametrize(
    ("alerts", "log", "parents", "starts"),
    [
        (None, PERSONAL, "claude", False),  # off until turned on
        (["~/.claude-personal"], PERSONAL, "claude", True),
        (["~/.claude-personal"], WORK, "claude", False),  # a folder that is not listed never alerts
        (["~/.claude-personal"], PERSONAL, "claude --channels plugin:telegram@x", False),  # the bot's own session
    ],
)
def test_only_a_listed_session_without_the_bot_alerts(
    alerts: list | None, log: str, parents: str, starts: bool, tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp))
    (tmp / ".agent").mkdir()
    if alerts:
        (tmp / ".agent" / "config.json").write_text(json.dumps({"alerts": {"telegram": "~/bot", "from": alerts}}), encoding="utf-8")
    started = []

    class Pipe(io.StringIO):
        def close(self) -> None:
            started.append(json.loads(self.getvalue()))
            super().close()

    class Process:
        def __init__(self, argv: list[str], **options: object) -> None:
            assert COMMAND not in " ".join(argv), "the command would show in `ps`"
            self.stdin = Pipe()

    monkeypatch.setattr(phone_alert.os, "getppid", lambda: 30)
    listing = f"30 20 /bin/sh -c elcap hook\n20 1 {parents}\n"
    monkeypatch.setattr(phone_alert.subprocess, "run", lambda *args, **options: type("Done", (), {"stdout": listing})())
    monkeypatch.setattr(phone_alert.subprocess, "Popen", Process)
    assert phone_alert.run(asked("claude-code", tmp / log, tmp), {"HOME": str(tmp)}, tmp, []) == {}
    assert [given["pid"] for given in started] == ([20] if starts else [])
