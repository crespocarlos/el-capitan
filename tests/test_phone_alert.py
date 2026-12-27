"""Phone alerts: which sessions start one, when an open question is sent, what is sent, and that no secret leaves."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from harness_fixtures import fill, fixture_for

from harness.install import ask_alerts
from harness.runtime import alert, questions
from harness.runtime.channels import CHANNELS, telegram
from harness.runtime.rules import phone_alert
from harness.targets import adapters
from scripts.maintenance.doctor_env import check_alerts

TOKEN = "12345:not-a-real-token"  # noqa: S105 - made up
COMMAND = "git push origin main"


def scanner(folder: Path, code: int) -> str:
    """A stand-in for gitleaks, which CI has not: it reads the text and exits with `code` (0 clean, 1 a secret)."""
    path = folder / f"gitleaks-{code}"
    path.write_text(f"#!/bin/sh\ncat >/dev/null\nexit {code}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


@pytest.fixture(autouse=True)
def nothing_flagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The scanner finds nothing, so what a test sees masked is the masking's own work."""
    clean = scanner(tmp_path, 0)
    monkeypatch.setattr(alert, "gitleaks_path", lambda env: clean)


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


def codex_call(name: str, command: str) -> dict:
    code = f"await tools.exec_command({json.dumps({'cmd': command})})"
    return {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": name, "input": code}}


def codex_done(name: str) -> dict:
    return {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": name}}


CLAUDE = [claude_call("other", "ls"), claude_call("asks", COMMAND)]
CODEX, CODEX_DONE = [codex_call("asks", "an input that does not show the command")], codex_done("asks")
CLAUDE_OTHER_DONE = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "other"}]}}


@pytest.mark.parametrize(
    ("harness", "log", "entry", "at", "sent"),
    [
        ("claude-code", CLAUDE, {"type": "call-started", "toolUseId": "asks"}, 10, []),
        ("claude-code", CLAUDE, {"type": "declined-call", "call": {"id": "asks"}}, 10, []),
        ("claude-code", CLAUDE, {"type": "call-started", "toolUseId": "asks"}, 90, ["sendMessage", "editMessageText"]),
        ("claude-code", CLAUDE, CLAUDE_OTHER_DONE, 10, ["sendMessage"]),  # parallel work is not the answer
        ("claude-code", CLAUDE, {"type": "attachment", "toolUseID": "asks"}, 10, ["sendMessage"]),  # nor is a hook's own entry
        # The call reaches the log late: that entry is not the answer, nor is an earlier run of the same command.
        ("claude-code", CLAUDE[:1], CLAUDE[1], 15, ["sendMessage"]),
        ("claude-code", [claude_call("old", COMMAND), {"type": "call-started", "toolUseId": "old"}], CLAUDE[1], 15, ["sendMessage"]),
        ("codex", [codex_call("asks", COMMAND), codex_call("other", "ls")], codex_done("other"), 10, ["sendMessage"]),
        ("codex", [codex_call("old", "ls"), codex_done("old")], codex_call("asks", COMMAND), 10, ["sendMessage"]),
        ("codex", CODEX, CODEX_DONE, 10, []),
        ("codex", CODEX, CODEX_DONE, 90, ["sendMessage", "editMessageText"]),
        ("cursor", [{"role": "assistant"}], {"role": "user"}, 10, []),  # its log names no call: the next entry closes it
        ("cursor", [{"role": "assistant"}], {"role": "user"}, 90, ["sendMessage", "editMessageText"]),
    ],
)
def test_a_question_is_sent_once_it_stayed_open_a_minute(
    harness: str, log: list, entry: dict, at: int, sent: list, tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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

    def post(token: str, method: str, fields: dict) -> dict:
        assert (token, fields["chat_id"]) == (TOKEN, "7")
        calls.append((method, clock))
        return {"message_id": 1}

    monkeypatch.setattr(telegram, "post", post)
    given = {"event": asked(harness, path, tmp), "to": {"telegram": str(bot_folder(tmp))}, "opened": path.stat().st_size}
    outcome = alert.follow(given, sleep)
    assert [method for method, _ in calls] == sent
    assert outcome == (["telegram sent"] if sent else [])
    assert all(when >= 60 for _, when in calls)


class Pager:
    """A second channel, as a new module would be: nothing but its CHANNELS entry names it."""

    LABEL = "Pager"

    def __init__(self, down: str = "", receipt: object = None, stuck: str = "") -> None:
        self.down, self.receipt, self.stuck, self.texts = down, receipt, stuck, []

    def find(self, folders: list[Path], environ: object) -> list[Path]:
        return [folders[0] / "pager"]

    def check(self, where: str) -> None:
        if self.down:
            raise ValueError(self.down)

    def send(self, where: str, text: str) -> tuple[object, str]:
        self.check(where)
        self.texts.append(text)
        return self.receipt, ""

    def update(self, where: str, sent: object, text: str) -> None:
        assert sent is not None, "asked to change a message it cannot change"
        if self.stuck:
            raise ValueError(self.stuck)
        self.texts.append(text)


def stopped(tmp: Path) -> tuple[dict, Callable[[float], None]]:
    """A Cursor session that stopped, and a clock that types the reply after 90 seconds."""
    log = tmp / "stopped.jsonl"
    log.write_text("{}\n", encoding="utf-8")
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds
        if clock[0] >= 90:
            log.write_text("{}\n{}\n", encoding="utf-8")

    return asked("cursor", log, tmp), sleep


def test_a_channel_that_fails_does_not_stop_the_others(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    added = {"broken": Pager(down="it is down"), "fixed": Pager(), "stuck": Pager(receipt=1, stuck="too late"), "good": Pager(receipt=1)}
    for name, pager in added.items():
        monkeypatch.setitem(CHANNELS, name, pager)
    event, sleep = stopped(tmp)
    outcome = alert.follow({"event": event, "to": dict.fromkeys(["gone", *added], "~/x")}, sleep)
    assert outcome[0].startswith("gone failed: no alert channel is named 'gone'")
    assert outcome[1:] == ["broken failed: it is down", "fixed sent", "stuck sent, but not marked as answered: too late", "good sent"]
    assert [len(pager.texts) for pager in added.values()] == [0, 1, 1, 2]


def test_one_chat_that_fails_does_not_lose_the_others(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    posted = []

    def post(token: str, method: str, fields: dict) -> dict:
        if fields["chat_id"] == "7":
            raise ValueError("Telegram answered HTTP 403")
        posted.append((method, fields["chat_id"]))
        return {"message_id": 1}

    monkeypatch.setattr(telegram, "post", post)
    event, sleep = stopped(tmp)
    outcome = alert.follow({"event": event, "to": {"telegram": str(bot_folder(tmp, "7", "8"))}}, sleep)
    assert posted == [("sendMessage", "8"), ("editMessageText", "8")]
    assert outcome == ["telegram sent, but not to 1 of 2 chats: Telegram answered HTTP 403"]


def test_a_session_without_a_log_never_alerts(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pager = Pager()
    monkeypatch.setitem(CHANNELS, "pager", pager)
    outcome = alert.follow({"event": asked("cursor", tmp / "none", tmp), "to": {"pager": "~/x"}}, sleep=lambda seconds: None)
    assert (pager.texts, outcome[0].split(":")[0]) == ([], "not sent")


def bot_folder(tmp: Path, *chats: str) -> Path:
    folder = tmp / "telegram"
    folder.mkdir(exist_ok=True)
    (folder / ".env").write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\n", encoding="utf-8")
    (folder / "access.json").write_text(json.dumps({"dmPolicy": "allowlist", "allowFrom": chats or ["7"]}), encoding="utf-8")
    return folder


def test_the_message_says_who_where_and_what(tmp: Path) -> None:
    place = tmp / "shop"
    assert alert.message(asked("codex", tmp / "log", place)) == f"Codex in shop wants to run:\n{COMMAND}"
    assert alert.message(asked("cursor", tmp / "log", place)) == "Cursor app in shop has stopped and is waiting for you"
    claude = asked("claude-code", tmp / "log", place)
    question = {"questions": [{"question": "Which colour?", "options": [{"label": "Red"}, {"label": "Blue"}]}]}
    assert alert.message({**claude, "tool": "AskUserQuestion", "input": question}) == "Claude Code in shop asks:\nWhich colour?\n- Red\n- Blue"
    patch = "*** Begin Patch\n*** Update File: /a.py\n+BODY\n*** Add File: /b.py\n+BODY\n*** End Patch"
    codex = {**asked("codex", tmp / "log", place), "tool": "apply_patch", "input": {"command": patch}}
    assert alert.message(codex) == "Codex in shop wants to use apply_patch on:\n/a.py\n/b.py"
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
        f'curl -d \'{{"password": "{SECRET}"}}\' https://example.com',
        f"send {SECRET}Abcdef0123456789",
        f"DB_PASS={SECRET} make",
        f"docker login -u me -p {SECRET} example.com",
        f'curl -d "{{\\"password\\": \\"{SECRET} {SECRET}\\"}}" https://example.com',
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


def test_text_the_scanner_flags_or_cannot_scan_is_left_out(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for path in (scanner(tmp, 1), str(tmp / "missing")):
        monkeypatch.setattr(alert, "gitleaks_path", lambda env, path=path: path)
        assert "git push" not in alert.safe(COMMAND)


def test_a_failed_send_never_names_the_token(tmp: Path) -> None:
    def refused(request: object, timeout: float) -> object:
        raise telegram.urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(telegram.urllib.request, "urlopen", refused)
        event, sleep = stopped(tmp)
        given = {"event": event, "to": {"telegram": str(bot_folder(tmp))}}
        assert alert.follow(given, sleep) == ["telegram failed: Telegram answered HTTP 401"]
    (tmp / "telegram" / ".env").write_text(f"TELEGRAM_BOT_TOKEN={TOKEN} # my bot\n", encoding="utf-8")
    event, sleep = stopped(tmp)
    assert alert.follow({**given, "event": event}, sleep) == ["telegram failed: Telegram could not be reached (InvalidURL)"]


def test_doctor_reports_an_alert_that_was_not_sent(tmp: Path) -> None:
    alerts = {"to": {"telegram": str(bot_folder(tmp))}, "from": ["~/.codex"]}
    assert check_alerts(tmp, {"to": {}, "from": []}) == []
    assert [line.level for line in check_alerts(tmp, alerts)] == ["ok"]
    (tmp / ".agent" / "state").mkdir(parents=True)
    (tmp / ".agent" / "state" / "alerts.log").write_text("x codex telegram sent\nx codex telegram failed: HTTP 401\nx codex pager sent\n", encoding="utf-8")
    assert [line.level for line in check_alerts(tmp, alerts)] == ["WARN"]
    (tmp / "telegram" / ".env").unlink()
    assert [line.level for line in check_alerts(tmp, alerts)] == ["WARN"]


@pytest.mark.parametrize(
    ("folders", "typed", "questions", "saved"),
    [
        ([".claude"], ["y", "y", "n", ""], ["Telegram is set up.", "Claude Code?", "Codex?", "Cursor?"], ["~/.claude"]),
        # A second account shows the folders, so the two can be told apart; a typo asks again.
        ([".claude", "second"], ["y", "", "what", "y", "y", "n"], ["", "~/.claude", "~/second", "~/second", "Codex", "Cursor"], ["~/second", "~/.codex"]),
        ([".claude"], [""], ["Telegram"], []),  # no to the only channel: nothing more is asked
        ([".claude"], ["y", "", "", ""], ["Telegram", "Claude Code?", "Codex?", "Cursor?"], []),
    ],
)
def test_install_asks_whose_sessions_alert_and_defaults_to_no(folders: list, typed: list, questions: list, saved: list, tmp: Path) -> None:
    shown: list[str] = []
    replies = iter(typed)

    def ask(question: str) -> str:
        shown.append(question)
        return next(replies)

    found = ask_alerts.answers(tmp, [tmp / folder for folder in folders], {"telegram": [bot_folder(tmp)]}, ask)
    assert found == {"to": {"telegram": "~/telegram"} if saved else {}, "from": saved}
    assert len(shown) == len(questions), shown
    assert all(words in question for words, question in zip(questions, shown, strict=True)), shown


ACCOUNT, OTHER = ".claude/projects/x/s.jsonl", "second/projects/x/s.jsonl"


@pytest.mark.parametrize(
    ("alerts", "log", "parents", "starts"),
    [
        (None, ACCOUNT, "claude", False),  # off until turned on
        (["~/.claude"], ACCOUNT, "claude", True),
        (["~/.claude"], OTHER, "claude", False),  # a folder that is not listed never alerts
        (["~/.claude"], "linked/projects/x/s.jsonl", "claude", False),  # nor does one that shares a listed one's history
        (["~/.claude"], ACCOUNT, "claude --channels plugin:telegram@x", False),  # the bot's own session
    ],
)
def test_only_a_listed_session_without_the_bot_alerts(
    alerts: list | None, log: str, parents: str, starts: bool, tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp))
    for folder in (".agent", ".claude/projects", "linked"):
        (tmp / folder).mkdir(parents=True)
    (tmp / "linked" / "projects").symlink_to(tmp / ".claude" / "projects")
    if alerts:
        (tmp / ".agent" / "config.json").write_text(json.dumps({"alerts": {"to": {"telegram": "~/bot"}, "from": alerts}}), encoding="utf-8")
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
    monkeypatch.setattr(questions.subprocess, "run", lambda *args, **options: type("Done", (), {"stdout": listing})())
    monkeypatch.setattr(questions.subprocess, "Popen", Process)
    assert phone_alert.run(asked("claude-code", tmp / log, tmp), {"HOME": str(tmp)}, tmp, []) == {}
    assert [given["pid"] for given in started] == ([20] if starts else [])
