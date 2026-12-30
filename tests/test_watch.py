"""`elcap watch`: whose tokens a task gets, what needs the user, and that a missing or unknown source is named."""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path

import pytest
from test_phone_alert import scanner

from harness.runtime import alert, saved_questions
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
    clean = scanner(home, 0)
    monkeypatch.setattr(alert, "gitleaks_path", lambda env: clean)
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


def test_a_task_says_how_many_files_changed_since_its_last_review(home: Path) -> None:
    from core.review.review_workspace import manifest
    from core.review.review_workspace import write as save

    shop = home / "shop"
    git(shop, "update-ref", "refs/remotes/origin/main", "HEAD")
    switch(shop, 200, "-b", "feat/a")  # dated from NOW as the session is, however late in the run this test starts
    for name in ("one.py", "two.py"):
        (shop / name).write_text("1\n")
    git(shop, "add", "-A")
    write(claude(home, "s1"), said("m1", 10, shop, file_path=str(shop / "one.py")))
    run = home / ".agent" / "reviews" / "shop" / "20260101000000"
    run.mkdir(parents=True)
    save(run, {**manifest(shop, ["one.py", "two.py"]), "branch": "feat/a"})
    (run / "consolidation.json").write_text('{"findings": []}')
    (run / "REVIEW.md").write_text("Verdict: PASS\n")
    assert [row.unreviewed for row in look(home).rows] == [0]
    (shop / "two.py").write_text("2\n")
    assert [row.unreviewed for row in look(home).rows] == [1]
    save(run, manifest(shop, ["one.py"]))
    assert [row.unreviewed for row in look(home).rows] == [0], "a manifest that names no branch counts as no review, as in repo_facts"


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


@pytest.mark.parametrize("folder", ["$HOMEBREW_PREFIX/opt", "~nobody-has-this-name/app", "~-"])
def test_a_folder_this_machine_cannot_name_is_left_out(folder: str) -> None:
    assert of_command(f"cd {folder} && ls", "/r") == ()


@pytest.mark.parametrize(
    ("given", "branch"),
    [("origin/main", ""), ("HEAD~1", ""), ("v1.2.0", ""), ("9.2", "9.2"), ("--detach feat/w", ""), ("-b feat/x origin/main", "feat/x")],
)
def test_a_worktree_of_a_bare_commit_has_no_branch(given: str, branch: str) -> None:
    assert of_command(f"git worktree add /r/w {given}", "/r/shop")[0].branch == branch


def switch(shop: Path, ago: float, *words: str) -> None:
    dated = {**os.environ, **GIT, "GIT_COMMITTER_DATE": f"@{int(NOW - ago)} +0000"}
    subprocess.run(["git", "-C", str(shop), "checkout", "-q", *words], check=True, capture_output=True, env=dated)


def test_work_counts_for_the_branch_of_its_own_time(home: Path) -> None:
    """On a branch its own command made, on none while a remote's branch was checked out, and never on a later one."""
    shop = home / "shop"
    git(shop, "update-ref", "refs/remotes/origin/main", "HEAD")
    for ago, words in ((90, ("-b", "feat/x")), (60, ("origin/main",)), (30, ("-b", "feat/later"))):
        switch(shop, ago, *words)
    write(
        claude(home, "s"),
        said("m1", 5, shop, 9, command="git checkout -b feat/x && git commit -m x"),  # a second before the switch
        said("m2", 40, shop, 50, file_path=str(shop / "a.py")),
    )
    call = {"type": "tool_use", "name": "Write", "input": {"path": str(shop / "b.py")}}
    cursor = write(home / ".cursor/projects/shop/agent-transcripts/c/c.jsonl", {"role": "assistant", "message": {"content": [call]}})
    os.utime(cursor, (NOW - 80, NOW - 80))
    snapshot = look(home)
    assert (written(snapshot), snapshot.unassigned["output"]) == ({"shop · feat/x": (5, 0)}, 40)
    assert {share.log.harness for share in snapshot.rows[0].shares} == {"claude-code", "cursor"}


def test_a_path_used_for_two_worktrees_keeps_both_branches(home: Path) -> None:
    shop, again = home / "shop", home / "review"
    write(
        claude(home, "s"),
        said("m1", 5, shop, 0, command=f"git worktree add -b feat/a {again}"),
        said("m2", 50, shop, 1, file_path=str(again / "a.py")),
        said("m3", 600, shop, 2, command=f"git worktree remove {again}; git worktree add -b feat/b {again}"),
        said("m4", 7000, shop, 3, file_path=str(again / "a.py")),
    )
    git(shop, "worktree", "add", "-q", "-b", "feat/b", str(again))
    assert written(look(home)) == {"shop · feat/a": (55, 0), "shop · feat/b": (7600, 0)}


def test_a_look_into_another_repository_moves_nothing(home: Path) -> None:
    shop, other = home / "shop", home / "other"
    git(shop, "worktree", "add", "-q", "-b", "feat/w", str(home / "w"))
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    git(other, "commit", "-q", "--allow-empty", "-m", "first")
    git(other, "worktree", "add", "-q", "-b", "feat/o", str(home / "o"))
    write(
        claude(home, "s"),
        said("m1", 5, shop, 0, command=f"cd {home}/w && make"),
        said("m2", 40, shop, 1, command=f"cat {home}/o/README.md; cd {home}/o && ls"),
        said("m3", 300, shop, 2, file_path=str(home / "o" / "a.py")),
    )
    assert written(look(home)) == {"shop · feat/w": (45, 0), "other · feat/o": (300, 0)}


def test_a_task_a_session_left_does_not_show_what_that_session_does_now(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shop = home / "shop"
    for name in ("one", "two"):
        git(shop, "worktree", "add", "-q", "-b", f"feat/{name}", str(home / name))
    write(claude(home, "s"), said("m1", 1, shop, 0, command=f"cd {home}/one"), said("m2", 1, shop, 1, command=f"cd {home}/two"))
    running(monkeypatch, state="waiting")
    assert {row.name: row.states["s"] for row in look(home).rows} == {"shop · feat/one": "moved on", "shop · feat/two": "needs you"}


def test_a_deleted_branch_without_a_pull_request_is_finished(home: Path) -> None:
    shop, work = home / "shop", home / "w"
    made = said("m1", 5, shop, command=f"git worktree add -b feat/w {work}")
    write(claude(home, "s"), made, said("m2", 5, shop, 1, command=f"cd {work} && make"))
    git(shop, "worktree", "add", "-q", "-b", "feat/w", str(work))
    assert "shop · feat/w" in render(look(home), 120)
    git(shop, "worktree", "remove", str(work))
    git(shop, "branch", "-D", "feat/w")
    snapshot = look(home)
    listed = render(snapshot, 120)
    assert "nothing ongoing" in listed
    assert "and 1 finished or idle: elcap watch --all" in listed
    assert "shop · feat/w" in render(snapshot, 120, everything=True)


def test_a_task_costs_what_each_of_its_requests_does(home: Path) -> None:
    """Per million, haiku writes for $0.50 and reads for $0.10, or $2.50 and $0.50 when the prompt is long."""
    shop = home / "shop"
    rows = [said(key, 1_000_000, shop, at, file_path=str(shop / "a.py")) for at, key in enumerate(("short", "long", "new"))]
    for reply, model, prompt in zip(rows, ("claude-haiku-5-5", "claude-haiku-5-5", "claude-next"), (100_000, 200_000, 1), strict=True):
        reply["message"].update(model=model, usage={"input_tokens": prompt, "output_tokens": 1_000_000})
    path = write(claude(home, "s"), *rows[:2])
    row = look(home).rows[0]
    assert (row.cost.dollars, row.cost.missing) == (pytest.approx(0.51 + 2.60), ())
    write(path, rows[2])
    snapshot = look(home)
    assert snapshot.rows[0].cost.missing == ("claude-next",)
    assert "$3.11+" in render(snapshot, 160), "a model without a price is never counted as free"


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
    assert any("Codex: approvals may be missing" in note for note in snapshot.notes)
    write(log, codex_row("user_message"))
    assert look(home).needs == []
    write(log, codex_row("function_call", name="request_user_input", call_id="c1", arguments=asks))
    assert len(look(home).needs) == 1
    write(log, codex_row("function_call_output", call_id="c1"))
    assert look(home).needs == []


def test_a_codex_approval_marks_its_task_and_opens_where_it_waits(home: Path) -> None:
    git(home / "shop", "worktree", "add", "-q", "-b", "feat/c", str(home / "c"))
    session = "0" * 36
    script = r'exec({cmd: "cd ' + str(home / "c") + r""" && printf '\x1b[0m' \d"})"""  # JavaScript, whose escapes JSON refuses
    log = write(
        home / ".codex/sessions/2026/12/27" / f"rollout-{session}.jsonl",
        {"type": "session_meta", "payload": {"cwd": str(home / "shop")}},
        codex_row("task_started"),
        codex_row("custom_tool_call", input=script),
    )
    watch = Watch(home)
    assert [row.states[session] for row in watch.look(wait=True).rows] == ["working"]
    assert "If it is not: cd " in watch.reopen(session)
    process = os.getpid(), started(os.getpid())
    asked = saved_questions.Saved("codex", session, str(home / "c"), "wants to run:\nmake", NOW, *process, str(log), log.stat().st_size)
    saved_questions.write(home / ".agent/state/questions/q.json", asked)
    assert [row.states[session] for row in watch.look(wait=True).rows] == ["needs you"]
    assert watch.reopen(session).startswith("still open in Codex")
    watch.pulls.close()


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
    history = [{**codex_row("message", role="assistant"), "ordinal": at} for at in (0, 1)]
    path = write(home / "r.jsonl", meta, *history, {**codex_row("token_count", **tokens(900, 900)), "ordinal": 2})
    log = codex.read(Log(path, "codex", "own", home))
    assert (log.agent, log.session, log.steps, log.unknown()) == (True, "p", [], False), "its parent's history is not its own"
    write(path, {**codex_row("token_count", **tokens(905, 5)), "ordinal": 4})
    assert [(step.usage or {})["output_tokens"] for step in codex.read(log).steps] == [5]


def test_claude_codes_own_list_is_read_in_the_words_of_every_harness(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    given = {"a": {"status": "busy"}, "b": {"status": "idle"}, "c": {"state": "blocked"}}
    listed = [*({"sessionId": name, **row} for name, row in given.items()), {"id": "d", "state": "working"}]
    program = home / "claude"
    program.write_text(f"#!/bin/sh\necho '{json.dumps(listed)}'\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: str(program))
    (home / ".claude" / "projects").mkdir(parents=True)
    found, notes = claude_code.running(home)
    assert [entry.state for entry in found] == ["working", "turn ended", "asked you"]
    assert not any(entry.needs for entry in found), "a turn that ended holds nothing up"
    assert "1 sessions in an unknown format" in notes[0]


def test_only_open_pull_requests_are_asked_for_their_review(monkeypatch: pytest.MonkeyPatch) -> None:
    """GitHub times out when it works out the review decision of a hundred at once. An open one may be older than those."""

    def pull(number: int, branch: str, state: str, decision: str = "") -> dict:
        return {"number": number, "headRefName": branch, "state": state, "isDraft": False, "url": "https://x", "reviewDecision": decision}

    newest = [pull(9, "again", "OPEN"), pull(8, "done", "MERGED"), pull(7, "again", "CLOSED")]
    opened = [pull(9, "again", "OPEN", "APPROVED"), pull(2, "old", "OPEN", "CHANGES_REQUESTED")]

    def listed(slug: str, limit: int, fields: list[str], state: str) -> tuple[list[dict], str]:
        if state == "open":
            return [{name: row[name] for name in fields} for row in opened], ""
        return ([], "504") if "reviewDecision" in fields else ([{name: row[name] for name in fields} for row in newest], "")

    monkeypatch.setattr(pulls, "listed", listed)
    found, error = pulls.ask("me/shop")
    assert ({branch: one.state for branch, one in found.items()}, error) == ({"again": "approved", "done": "merged", "old": "changes requested"}, "")
