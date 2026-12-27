"""`elcap watch`: whose tokens a task gets, what needs the user, and that a missing or unknown source is named."""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path

import pytest

from harness.runtime import saved_questions
from harness.runtime.questions import started
from harness.sessions import claude_code, codex
from harness.sessions.log import Log
from harness.sessions.touches import of_command
from lib.files import utc_stamp
from scripts.watch import pulls
from scripts.watch.listing import render
from scripts.watch.snapshot import Snapshot, Watch

NOW = time.time()
GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.invalid"}


def git(root: Path, *words: str) -> None:
    subprocess.run(["git", "-C", str(root), *words], check=True, capture_output=True, env={**os.environ, **GIT})


@pytest.fixture
def home(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with one repository on `main`, no harness on PATH and no answer from GitHub."""
    home = tmp.resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: None)
    monkeypatch.setattr(pulls, "ask", lambda slug: ({}, "gh is not installed"))
    shop = home / "shop"
    shop.mkdir()
    git(shop, "init", "-q", "-b", "main")
    git(shop, "commit", "-q", "--allow-empty", "-m", "first")
    git(shop, "remote", "add", "origin", "https://github.com/me/shop.git")
    return home


def write(path: Path, *rows: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    return path


def said(key: str, output: int, cwd: Path, at: float = 0.0, **call: object) -> dict:
    """One Claude Code reply that used `output` tokens and made at most one call."""
    name = "Edit" if "file_path" in call else "Bash"
    content = [{"type": "tool_use", "id": f"{key}-call", "name": name, "input": call}] if call else [{"type": "text", "text": "ok"}]
    usage = {"input_tokens": 1, "output_tokens": output}
    message = {"id": key, "content": content, "usage": usage}
    return {"type": "assistant", "timestamp": utc_stamp(NOW - 100 + at), "cwd": str(cwd), "gitBranch": "main", "version": "9.9", "message": message}


def claude(home: Path, session: str, agent: str = "") -> Path:
    folder = home / ".claude" / "projects" / "shop"
    return folder / session / "subagents" / f"agent-{agent}.jsonl" if agent else folder / f"{session}.jsonl"


def look(home: Path) -> Snapshot:
    watch = Watch(home)
    try:
        return watch.look(wait=True)
    finally:
        watch.pulls.close()


def written(snapshot: Snapshot) -> dict[str, tuple[int, int]]:
    """Per task, the output tokens of the sessions themselves and of their subagents."""
    return {row.name: (row.main["output"], row.agents["output"]) for row in snapshot.rows}


def test_tokens_follow_the_worktree_in_use_and_add_up(home: Path) -> None:
    shop = home / "shop"
    for name in ("one", "two"):
        git(shop, "worktree", "add", "-q", "-b", f"feat/{name}", str(home / name))
    write(
        claude(home, "s"),
        said("m0", 1, shop, 0),  # nothing says which branch yet
        said("m1", 10, shop, 1, command=f"cd {home}/one && make"),
        said("m2", 100, shop, 2, file_path=str(home / "one" / "a.py")),
        said("m2", 200, shop, 2),  # the same message, further on: its last count is the one that holds
        said("m3", 1000, shop, 10, command=f"git -C {home}/two status"),
        said("m4", 2000, shop, 11, command=f"cat {shop}/README.md"),  # reading the main checkout moves nothing
    )
    write(claude(home, "s", "a1"), said("a1", 7, shop, 5), said("a2", 70, shop, 6))
    write(claude(home, "s", "b2"), said("b1", 500, shop, 12), said("b2", 5, shop, 13, command=f"cd {home}/one && ls"))
    write(claude(home, "copy"), said("m1", 10, shop, 1, command=f"cd {home}/one && make"))  # a resumed session's copy
    snapshot = look(home)
    assert written(snapshot) == {"shop · feat/one": (210, 82), "shop · feat/two": (3000, 500)}
    assert snapshot.unassigned["output"] == 1
    assert snapshot.total == Counter(output=3793, input=9), "every message of every log, once"


def test_the_main_branch_holds_only_what_was_changed_on_it(home: Path) -> None:
    shop = home / "shop"
    write(
        claude(home, "s"),
        said("m1", 1, shop, 0, command="git log"),
        said("m2", 20, shop, 1, file_path=str(shop / "a.py")),
        said("m3", 300, shop, 2),
    )
    assert written(look(home)) == {"shop · main": (320, 0)}


def test_a_session_back_on_main_no_longer_counts_there(home: Path) -> None:
    """An edit on a branch of the main checkout says nothing about the work after `git checkout main`."""
    shop = home / "shop"
    dated = {**os.environ, **GIT}
    for branch, ago in (("feat/x", 90), ("main", 50)):
        words = ["checkout", "-q", *(["-b"] if branch != "main" else []), branch]
        subprocess.run(["git", "-C", str(shop), *words], check=True, env={**dated, "GIT_COMMITTER_DATE": f"@{int(NOW - ago)} +0000"})
    write(claude(home, "s"), said("m1", 5, shop, 20, file_path=str(shop / "a.py")), said("m2", 40, shop, 70))
    snapshot = look(home)
    assert (written(snapshot), snapshot.unassigned["output"]) == ({"shop · feat/x": (5, 0)}, 40)


def test_a_removed_worktree_keeps_the_branch_its_command_named(home: Path) -> None:
    shop = home / "shop"
    gone = shop / ".claude" / "worktrees"
    write(
        claude(home, "s"),
        said("m1", 5, shop, 0, command=f"W={gone}/w; git worktree add -q -b fix/w $W origin/main"),
        said("m2", 50, shop, 1, file_path=str(gone / "w" / "a.py")),
        said("m3", 600, shop, 2, file_path=str(gone / "nobody-knows" / "a.py")),
    )
    snapshot = look(home)
    assert (written(snapshot), snapshot.unassigned["output"]) == ({"shop · fix/w": (55, 0)}, 600)


def test_a_command_names_its_worktree_by_any_spelling() -> None:
    made = of_command("git worktree add ../w feat/w 2>/dev/null", "/r/shop")[0]
    assert (made.path, made.branch, made.base) == ("/r/w", "feat/w", "/r/shop")
    assert [touch.path for touch in of_command("cd $UNKNOWN/x && ls", "/r")] == []
    assert [touch.path for touch in of_command("curl https://x.example/a/b", "/r")] == []


def codex_row(kind: str, at: float = 0.0, **payload: object) -> dict:
    return {"type": "event_msg", "timestamp": utc_stamp(NOW - 100 + at), "payload": {"type": kind, **payload}}


def tokens(total: int, last: int) -> dict:
    return {"info": {"total_token_usage": {"input_tokens": 0, "output_tokens": total}, "last_token_usage": {"input_tokens": 0, "output_tokens": last}}}


def test_codex_tokens_and_its_question_come_from_its_log(home: Path) -> None:
    git(home / "shop", "worktree", "add", "-q", "-b", "feat/c", str(home / "c"))
    meta = {"type": "session_meta", "payload": {"cwd": str(home / "c"), "cli_version": "1.2"}}
    asks = json.dumps({"questions": [{"title": "Which colour?", "options": ["Red"]}]})
    log = write(
        home / ".codex/sessions/2026/12/27" / f"rollout-{'0' * 36}.jsonl",
        meta,
        codex_row("task_started"),
        codex_row("token_count", 1, **tokens(40, 40)),
        codex_row("token_count", 2, **tokens(40, 40)),  # Codex repeats a count
        codex_row("token_count", 3, **tokens(100, 60)),
        {"type": "response_item", "payload": {"type": "function_call", "name": "request_user_input_async", "arguments": asks}},
    )
    snapshot = look(home)
    assert written(snapshot) == {"shop · feat/c": (100, 0)}
    assert [(need.where, need.text) for need in snapshot.needs] == [("shop · feat/c", "asks: Which colour?")]
    assert any("Codex: approvals are not available" in note for note in snapshot.notes)
    write(log, codex_row("user_message"))
    assert look(home).needs == []


def test_a_log_is_read_from_where_it_ended_and_again_when_it_is_replaced(home: Path) -> None:
    path = write(claude(home, "s"), said("m1", 1, home), said("m2", 2, home))
    log = claude_code.read(Log(path, "claude-code", "s", home))
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"type":"assistant"')  # still being written
    log = claude_code.read(log)
    assert [step.key for step in log.steps] == ["m1", "m2"]
    path.write_text(json.dumps(said("m3", 3, home), separators=(",", ":")) + "\n", encoding="utf-8")
    assert [step.key for step in claude_code.read(log).steps] == ["m3"]


def test_an_unknown_format_is_named_and_never_read_as_zero(home: Path) -> None:
    reply = {**said("m1", 5, home / "shop", file_path=str(home / "shop" / "a.py")), "message": {"id": "m1", "tokens": 5}}
    write(claude(home, "s"), reply, reply)
    assert any("Claude Code: format not recognised in 1 session logs (version 9.9)" in note for note in look(home).notes)


def running(monkeypatch: pytest.MonkeyPatch, **fields: str) -> None:
    listed = [claude_code.Running(Path("/x"), "s", "waiting", "permission prompt", "/x", "", False)] if fields else []
    monkeypatch.setattr(claude_code, "running", lambda home: (listed, []))


def test_needs_you_shows_the_saved_question_and_else_what_claude_code_lists(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = write(claude(home, "s"), said("m1", 5, home / "shop"))
    running(monkeypatch, state="waiting")
    assert [need.text for need in look(home).needs] == ["waits for permission prompt"]
    asked = saved_questions.Saved("claude-code", "s", str(home / "shop"), "wants to run:\nmake", NOW - 90, os.getpid(), started(os.getpid()), str(log), 0)
    saved_questions.write(home / ".agent/state/questions/q.json", asked)
    listed = render(look(home), 120)
    assert listed.count("Claude Code in shop") == 1
    assert "make" in listed


def test_without_any_tool_the_list_says_so(home: Path) -> None:
    listed = render(look(home), 80)
    assert "nothing that can be seen from here" in listed
    assert "no session of the last 14 days worked on a branch" in listed


def test_pull_requests_keep_their_last_answer_when_a_read_fails(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(claude(home, "s"), said("m1", 5, home / "shop", file_path=str(home / "shop" / "a.py")))
    clock = [NOW]
    watch = Watch(home, lambda: clock[0])
    monkeypatch.setattr(pulls, "ask", lambda slug: ({"main": pulls.Pull(7, "draft", "https://x")}, ""))
    assert watch.look(wait=True).rows[0].pull == "#7 draft"
    monkeypatch.setattr(pulls, "ask", lambda slug: ({}, "gh did not answer"))
    clock[0] += pulls.EVERY + 1
    later = watch.look(wait=True)
    watch.pulls.close()
    assert later.rows[0].pull == "#7 draft"
    assert "Pull requests of me/shop: shown as of 3m ago: gh did not answer" in later.notes


def test_the_reader_of_codex_knows_a_subagent_by_its_parent(home: Path) -> None:
    meta = {"type": "session_meta", "payload": {"cwd": str(home), "parent_thread_id": "p", "subagent_history_start_ordinal": 3}}
    rows = [meta, {**codex_row("token_count", **tokens(900, 900)), "ordinal": 2}, {**codex_row("token_count", **tokens(905, 5)), "ordinal": 4}]
    log = codex.read(Log(write(home / "r.jsonl", *rows), "codex", "own", home))
    assert (log.agent, log.session, [(step.usage or {})["output_tokens"] for step in log.steps]) == (True, "p", [5])
