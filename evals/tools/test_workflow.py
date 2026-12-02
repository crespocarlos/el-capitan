"""The workflow record (`core/task/workflow_state.py`): one writer for `.task-id`, a versioned schema, a worker that
expires, and a vocabulary defined once."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

import pytest

from crew.core.task import workflow_state as ws
from crew.lib.cli import ToolError

ROOT = Path(__file__).resolve().parents[2]


def record(task: Path, **keys: object) -> None:
    task.mkdir(parents=True, exist_ok=True)
    (task / ".task-id").write_text(json.dumps({"uuid": "U", "slug": "s", **keys}), encoding="utf-8")


def test_update_keeps_unknown_keys_and_legacy_record_has_no_scope(tmp_path: Path) -> None:
    record(tmp_path, future_key={"a": 1})
    ws.update(tmp_path, lambda r: r.update(slug="t"))
    saved = ws.read(tmp_path)
    assert saved["future_key"] == {"a": 1}
    assert saved["slug"] == "t"
    assert "scope" not in saved
    assert not ws.worker_running(tmp_path)


def test_newer_schema_fails_closed_and_is_not_rewritten(tmp_path: Path) -> None:
    record(tmp_path, schema_version=ws.SCHEMA_VERSION + 1)
    before = (tmp_path / ".task-id").read_text(encoding="utf-8")
    with pytest.raises(ToolError, match="schema_version"):
        ws.update(tmp_path, lambda r: r.update(slug="t"))
    with pytest.raises(ToolError):
        ws.read(tmp_path)
    assert (tmp_path / ".task-id").read_text(encoding="utf-8") == before


def test_concurrent_writers_lose_no_key(tmp_path: Path) -> None:
    record(tmp_path)
    threads = [threading.Thread(target=ws.update, args=(tmp_path, lambda r, n=n: r.update({f"k{n}": n}))) for n in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    saved = ws.read(tmp_path)
    assert all(saved[f"k{n}"] == n for n in range(12))


def test_worker_running_expires_after_the_lock_age(tmp_path: Path) -> None:
    started = 1_000_000.0
    ws.update(tmp_path, lambda r: r.update(ws.new_record(), scope={"status": ws.ScopeStatus.RUNNING.value}, worker={"started": started}))
    assert ws.worker_running(tmp_path, now=started + ws.WORKER_STALE_SECONDS - 1)
    assert not ws.worker_running(tmp_path, now=started + ws.WORKER_STALE_SECONDS)
    ws.update(tmp_path, lambda r: r.update(scope={"status": ws.ScopeStatus.DONE.value}))
    assert not ws.worker_running(tmp_path, now=started)


def test_vocabulary_is_defined_once_and_writes_go_through_update() -> None:
    assert [m.value for m in ws.ScopeStatus] == ["open", "running", "done", "failed"]
    assert [m.value for m in ws.ReportStatus] == ["none", "saved", "failed"]
    sources = {p: p.read_text(encoding="utf-8") for base in ("src/crew", "hooks") for p in (ROOT / base).rglob("*.py")}
    owners = {p.name for p, text in sources.items() if re.search(r"^class (ScopeStatus|ReportStatus)\b", text, re.M)}
    assert owners == {"workflow_state.py"}
    writers = {p.name for p, text in sources.items() if re.search(r"\.task-id.*(write_text|atomic_write)|(write_text|atomic_write).*\.task-id", text)}
    assert writers <= {"workflow_state.py"}


def test_the_hook_reads_the_stale_age_the_state_defines() -> None:
    """The ownership guard runs on the system Python and cannot import `crew`: its copy of the age is pinned here."""
    guard = ROOT / "hooks" / "lib" / "spec_guard.py"
    assert f"WORKER_STALE_SECONDS = {ws.WORKER_STALE_SECONDS} " in guard.read_text(encoding="utf-8")


def test_the_hook_and_the_state_agree_on_which_worker_is_running(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("spec_guard", ROOT / "hooks" / "lib" / "spec_guard.py")
    assert spec is not None and spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    now = time.time()
    cases = {
        "fresh": {"scope": {"status": "running"}, "worker": {"started": now - 60}},
        "stale": {"scope": {"status": "running"}, "worker": {"started": now - ws.WORKER_STALE_SECONDS - 60}},
        "done": {"scope": {"status": "done"}, "worker": {"started": now - 60}},
        "none": {"scope": {"status": "running"}, "worker": {}},
    }
    seen = {}
    for name, keys in cases.items():
        record(tmp_path / name, **keys)
        seen[name] = (ws.worker_running(tmp_path / name), guard.running_worker(tmp_path / name) is not None)
    assert all(a == b for a, b in seen.values()), seen
    assert [seen[name][0] for name in cases] == [True, False, False, False]


# The controller: `start` records a scope and its worker, `complete` ticks tasks, prints `tests.unit` and ticks criteria on `verified`.
# No task's or criterion's own `verify:` ever runs: T2's and the last criterion's would fail or leave a file.

SPEC = """---
status: IMPLEMENTING
tests:
  unit: "true # test_x.py"
---

# Spec: t

## Tasks
- [ ] T1: one
  - Verify: `true`
- [ ] T2: two
  - Verify: `touch ran-anyway`
- [ ] T3: three
- [ ] T5: five, nothing to run

## Acceptance criteria
- [ ] WHEN one THEN ok — verify: `touch ran-anyway`
- [ ] Structural thing — verify: inspect `src/x`
- [ ] After T5 it works — verify: `true`
- [ ] Never reported — verify: `touch ran-anyway`
"""


def with_unit(task: Path, command: str) -> None:
    """The task's spec with `tests.unit` set to `command`."""
    spec = task / "SPEC.md"
    spec.write_text(spec.read_text(encoding="utf-8").replace('unit: "true # test_x.py"', f"unit: {json.dumps(command + ' # test_x.py')}", 1), encoding="utf-8")


IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@t"]


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *IDENTITY, "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return done.stdout


def reply(completed: list[str], criteria: list[str] | None = None, status: str = "passed") -> str:
    block = {"schema_version": 1, "status": status, "completed": completed, "criteria": criteria or [], "unverified_claims": [], "checks": []}
    return f"## Implementation Report\n\ndone\n\n```crew-reply\n{json.dumps(block)}\n```\n"


@pytest.fixture
def build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """`(task dir, checkout)`: a task under `~/.agent/tasks` with SPEC, and a checkout on main with one tracked file."""
    monkeypatch.setenv("HOME", str(tmp_path))
    repo, task = tmp_path / "repo", tmp_path / ".agent" / "tasks" / "built"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    git(repo, "remote", "add", "origin", str(repo))
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "test_x.py").write_text("", encoding="utf-8")  # the build's one new test file
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text(SPEC, encoding="utf-8")
    return task, repo


def ids(task: Path, text: str) -> str:
    """The `complete` id of the criterion whose line starts with `text`."""
    from crew.core.task.workflow import item_id

    return item_id(next(line for line in SPEC.splitlines() if line.startswith("- [ ] " + text)))


def ticked(task: Path) -> list[str]:
    return [line[6:12] for line in (task / "SPEC.md").read_text(encoding="utf-8").splitlines() if line.startswith("- [x] ")]


def test_start_records_the_scope_and_its_worker(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    assert workflow.start(task, ["T1", "T2"], {"tree": str(repo), "harness": "claude-code"}) == []
    state = ws.read(task)
    assert state["scope"] == {"status": "running", "tasks": ["T1", "T2"]} and state["report"] == {"status": "none"}
    assert (state["worker"]["tree"], state["worker"]["harness"], state["worker"]["agent_id"]) == (str(repo), "claude-code", "")
    assert ws.worker_running(task)
    workflow.start(task, [], {"tree": str(repo)})
    assert ws.read(task)["scope"]["tasks"] == ["T1", "T2"], "an empty scope writes nothing"
    ws.update(task, lambda r: r["worker"].update(started=1.0))  # the worker died
    workflow.start(task, ["T3"], {"tree": str(repo)})
    assert ws.read(task)["scope"] == {"status": "running", "tasks": ["T3"]}, "a dead worker's scope is replaced"


def test_start_refuses_a_whole_redo_over_commits_and_accepts_the_open_ids(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    git(repo, "switch", "-qc", "feat/x")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "T1")
    with pytest.raises(ToolError) as refused:
        workflow.start(task, ["T1", "T2"], {"tree": str(repo)}, whole=True, unticked=["T2"])
    assert "tasks=[T2]" in refused.value.hint and not (task / ".task-id").exists(), "refused before anything is written"
    warned = workflow.start(task, ["T2"], {"tree": str(repo)}, whole=False)
    assert any("1 commit(s) already" in line for line in warned), warned


def test_complete_ticks_tasks_and_waits_for_verified_before_the_criteria(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    inspect = ids(task, "Structural thing")
    done = workflow.complete(task, reply(["T1"], ["WHEN one THEN ok", "Structural thing"]))
    assert ticked(task) == ["T1: on"] and done.run == "true # test_x.py", (ticked(task), done)
    assert "run: true # test_x.py" in done.lines and "complete(verified=true)" in done.next, done
    assert ws.read(task)["scope"]["status"] == "done" and ws.read(task)["report"]["status"] == "saved"
    verified = workflow.complete(task, verified=True)
    assert ticked(task) == ["T1: on", "WHEN o"] and verified.open == [inspect] and f"complete(inspected=['{inspect}'])" in verified.next, verified
    again = workflow.complete(task, inspected=[inspect])
    assert "Structural thing"[:6] in ticked(task)[-1] and again.ticked == [inspect], again


def test_a_failed_report_ticks_its_completed_ids_and_names_the_re_dispatch(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1", "T2"], {"tree": str(repo)})
    done = workflow.complete(task, reply(["T1"], status="failed"))
    assert ticked(task) == ["T1: on"] and ws.read(task)["report"]["status"] == "failed", done
    assert "tasks=['T2']" in done.next, done.next


def test_a_criterion_waits_for_the_task_it_cites_and_a_task_with_no_check_ticks_on_the_report(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T5"], {"tree": str(repo)})
    early = workflow.complete(task, reply([], ["After T5 it works"]))
    assert any("deferred until T5" in line for line in early.lines) and ticked(task) == [], early
    later = workflow.complete(task, reply(["T5"], ["After T5 it works"]), verified=True)
    assert ticked(task) == ["T5: fi", "After "], (ticked(task), later)


def test_a_spec_with_no_unit_command_ticks_met_criteria_on_the_report(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    spec = task / "SPEC.md"
    spec.write_text(spec.read_text(encoding="utf-8").replace('tests:\n  unit: "true # test_x.py"\n', ""), encoding="utf-8")
    workflow.start(task, ["T1"], {"tree": str(repo)})
    done = workflow.complete(task, reply(["T1"], ["WHEN one THEN ok"]))
    assert ticked(task) == ["T1: on", "WHEN o"] and any("no tests.unit" in line for line in done.lines), done


def test_an_unmatched_report_is_named_and_a_reply_without_a_block_refuses(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    done = workflow.complete(task, reply(["T9"], ["not a criterion"]))
    assert "T9 is not an open task" in done.lines and any(line.startswith("unmatched criterion") for line in done.lines), done.lines
    with pytest.raises(ToolError, match="no report saved"):
        workflow.complete(task, "report: done")


def test_only_the_changed_test_files_of_tests_unit_are_printed_and_none_ticks_on_the_report(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    with_unit(task, "echo ran test_x.py test_old.py")
    workflow.start(task, ["T1", "T2"], {"tree": str(repo)})
    done = workflow.complete(task, reply(["T1"], ["WHEN one THEN ok"]), repo)
    assert "run: echo ran test_x.py # test_x.py" in done.lines, done.lines
    (repo / "test_x.py").unlink()
    with_unit(task, "false test_x.py")
    again = workflow.complete(task, reply(["T2"], ["WHEN one THEN ok"]), repo)
    assert again.ticked == ["T2", ids(task, "WHEN one")] and any("no tests.unit test file changed" in line for line in again.lines), again


def test_a_criterion_with_a_line_break_or_a_literal_mark_matches_its_reported_label(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    broken = "WHEN a tool ticks THEN `done` succeeds with no record"
    literal = "WHEN matching THEN the key is the text before ` — verify:` and nothing else"
    spec = task / "SPEC.md"
    spec.write_text(spec.read_text(encoding="utf-8") + f"- [ ] {broken} —\n  verify: `true`\n- [ ] {literal} — verify: `true`\n", encoding="utf-8")
    workflow.start(task, ["T1"], {"tree": str(repo)})
    done = workflow.complete(task, reply(["T1"], [broken, literal]), verified=True)
    assert not any("unmatched" in line for line in done.lines) and ticked(task)[1:] == ["WHEN a", "WHEN m"], (done, ticked(task))


def test_start_refuses_over_a_live_worker_and_overwrites_a_dead_one(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    with pytest.raises(ToolError, match="already running") as refused:
        workflow.start(task, ["T2"], {"tree": str(repo)})
    assert "complete" in refused.value.hint and "6-hour" in refused.value.hint and ws.read(task)["scope"]["tasks"] == ["T1"]


def test_inspected_ticks_only_an_inspect_criterion_and_names_any_other_id(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    command = ids(task, "WHEN one")
    done = workflow.complete(task, reply([]), inspected=[command, "T1"])
    assert ticked(task) == [] and done.ticked == [] and sum("refused" in line for line in done.lines) == 2, done.lines


def test_complete_refuses_a_non_git_repo_or_a_record_without_a_tree_and_an_error_leaves_no_running_scope(
    build: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(ToolError, match="not a git work tree"):
        workflow.complete(task, reply(["T1"]), plain)
    ws.update(task, lambda r: r["worker"].pop("tree"))
    with pytest.raises(ToolError, match="no worker tree"):
        workflow.complete(task, reply(["T1"]))
    ws.update(task, lambda r: r["worker"].update(tree=str(repo)))

    def boom(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(workflow, "tick", boom)
    done = workflow.complete(task, reply(["T1"]))
    assert ws.read(task)["scope"]["status"] == "failed" and ticked(task) == [] and "could not finish" in done.lines[-1], done


def test_ticking_matches_the_whole_line_not_an_earlier_prefix(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    task, repo = build
    spec = task / "SPEC.md"
    extra = "- [ ] WHEN a long one THEN it works — verify: `true`\n- [ ] WHEN a — verify: `true`\n"
    spec.write_text(spec.read_text(encoding="utf-8") + extra, encoding="utf-8")
    workflow.start(task, ["T1"], {"tree": str(repo)})
    workflow.complete(task, reply(["T1"], ["WHEN a"]), verified=True)
    assert ticked(task)[1:] == ["WHEN a"] and "- [ ] WHEN a long one" in spec.read_text(encoding="utf-8")


@pytest.mark.parametrize("refusal", ["unsaved reply", "no worker tree", "not a git tree"])
def test_a_refusal_before_finish_fails_the_scope_so_start_accepts_a_new_dispatch(build: tuple[Path, Path], tmp_path: Path, refusal: str) -> None:
    from crew.core.task import workflow

    task, repo = build
    workflow.start(task, ["T1"], {"tree": str(repo)})
    with pytest.raises(ToolError):
        if refusal == "unsaved reply":
            workflow.complete(task, "report: done")
        elif refusal == "no worker tree":
            ws.update(task, lambda r: r["worker"].pop("tree"))
            workflow.complete(task, reply(["T1"]))
        else:
            (tmp_path / "plain").mkdir()
            workflow.complete(task, reply(["T1"]), tmp_path / "plain")
    assert ws.read(task)["scope"]["status"] == "failed" and not ws.worker_running(task)
    workflow.start(task, ["T1"], {"tree": str(repo)})
    assert ws.read(task)["scope"]["status"] == "running"


def test_a_unit_command_with_a_cd_is_kept_whole(build: tuple[Path, Path]) -> None:
    from crew.core.task import workflow

    _, repo = build
    command = "cd tui && pytest tests/test_x.py"
    assert workflow.changed_tests((command,), repo) == (command,)
