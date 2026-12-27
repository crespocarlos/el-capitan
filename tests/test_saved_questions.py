"""Open questions saved for `elcap watch`: what is written, when one counts as closed, and that no secret is kept."""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest
from test_phone_alert import COMMAND, asked, claude_call, codex_call, codex_done, scanner

from harness.runtime import alert, saved_questions
from harness.runtime.questions import started
from harness.runtime.rules import open_question

ANSWERED = {"type": "call-started", "toolUseId": "asks"}


@pytest.fixture(autouse=True)
def nothing_flagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clean = scanner(tmp_path, 0)
    monkeypatch.setattr(alert, "gitleaks_path", lambda env: clean)


def append(log: Path, *entries: dict) -> None:
    with log.open("a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(entry) + "\n" for entry in entries)


def save(tmp: Path, name: str, harness: str, entries: list[dict], ago: float = 0.0, **given: object) -> Path:
    """Save one question of the session `name`, whose log holds `entries`, asked by this very process."""
    log = tmp / f"{name}.jsonl"
    append(log, *entries)
    event = {**asked(harness, log, tmp), "session": name}
    found = {"event": event, "pid": os.getpid(), "born": started(os.getpid()), "opened": log.stat().st_size, "asked": time.time() - ago, **given}
    saved_questions.follow(found, tmp / "questions", sleep=lambda seconds: None)
    return log


def sessions(tmp: Path) -> list[str]:
    return [saved.session for saved in saved_questions.still_open(tmp / "questions", time.time())]


def test_each_question_stays_until_its_own_answer(tmp: Path) -> None:
    second = save(tmp, "second", "codex", [codex_call("other", "ls"), codex_call("asks", COMMAND)], ago=60)
    first = save(tmp, "first", "claude-code", [claude_call("other", "ls"), claude_call("asks", COMMAND)], ago=120)
    append(second, codex_done("other"))
    assert sessions(tmp) == ["first", "second"], "longest wait first; parallel work answers nothing"
    append(first, ANSWERED)
    assert sessions(tmp) == ["second"]
    append(second, codex_done("asks"))
    assert sessions(tmp) == []
    assert not list((tmp / "questions").iterdir()), "a closed question leaves no file"


def test_a_parallel_call_that_ends_leaves_the_question_open(tmp: Path) -> None:
    """Codex writes the asking call a moment after the question opens; until then its newest call is another one."""
    log = tmp / "s.jsonl"
    append(log, codex_call("other", "sleep 9"))
    event = {**asked("codex", log, tmp), "session": "s"}
    given = {"event": event, "pid": os.getpid(), "born": started(os.getpid()), "opened": log.stat().st_size, "asked": time.time()}
    late = iter([codex_call("asks", COMMAND)])
    saved_questions.follow(given, tmp / "questions", sleep=lambda seconds: append(log, *(entry for entry in [next(late, None)] if entry)))
    append(log, codex_done("other"))
    assert sessions(tmp) == ["s"]


def test_a_reader_in_another_time_zone_knows_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    here = started(os.getpid())
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    assert started(os.getpid()) == here


def test_a_question_the_log_never_named_closes_when_the_session_moves_on(tmp: Path) -> None:
    log = save(tmp, "s", "claude-code", [])
    append(log, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "other"}]}})
    assert sessions(tmp) == ["s"]
    append(log, {"type": "user", "message": {"content": "never mind"}})
    assert sessions(tmp) == []


@pytest.mark.parametrize(
    ("given", "left"),
    [
        ({"pid": 2**22 + 1}, []),  # the session crashed: no process has this id
        ({"born": "Mon Jan  1 00:00:00 2001"}, []),  # another process has its id by now
        ({"pid": 0, "born": ""}, ["s"]),  # unknown is not gone
    ],
)
def test_a_question_goes_with_the_process_that_asked(given: dict, left: list[str], tmp: Path) -> None:
    save(tmp, "s", "claude-code", [claude_call("asks", COMMAND)], **given)
    assert sessions(tmp) == left


def test_the_file_is_private_and_holds_no_secret(tmp: Path) -> None:
    log = tmp / "s.jsonl"
    log.touch()
    leaked = "ghp_" + "a" * 36
    for command in ("deploy --token hunter2hunter2 \x1b[2J", f"echo {leaked}"):
        event = {**asked("claude-code", log, tmp), "input": {"command": command}}
        saved_questions.follow({"event": event, "opened": 0, "asked": time.time()}, tmp / "questions", sleep=lambda seconds: None)
    files = list((tmp / "questions").iterdir())
    kept = "".join(json.loads(path.read_text(encoding="utf-8"))["text"] for path in files)
    assert len(files) == 2
    assert not any(secret in kept for secret in ("hunter", leaked, "\x1b"))
    assert {stat.S_IMODE(path.stat().st_mode) for path in [*files, tmp / "questions"]} == {0o600, 0o700}


def test_a_session_that_only_stopped_saves_nothing(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started_for: list[str] = []
    monkeypatch.setattr(open_question, "hand_over", lambda module, given, env, cwd: started_for.append(given["event"]["harness"]))
    for harness in ("cursor", "codex", "claude-code"):
        assert open_question.run(asked(harness, tmp / "log", tmp), {"HOME": str(tmp)}, tmp, []) == {}
    assert started_for == ["codex", "claude-code"]
