"""The build workflow end to end, offline: a temp repository with a local origin and a two-task spec, driven through the
adapters the skills call (`task-prepare`, `task-report`, `task-ship`) with a stub `gh` and a fake ssh.

The builder is scripted: it writes files and returns a reply. `complete` runs nothing: it prints the spec's `tests.unit`
command and ticks the criteria only on `verified`, so an unverified reply leaves them open, a failed report ticks only the
ids it completed and names the next `prepare`, a
reply saved by the capture hook completes without being passed again, and a review fix (`fixes`) leaves the spec alone.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from cli_runner import launcher
from cli_runner import run as cli
from harness_hook import run as hook
from task_fixture import record_status
from test_ship import FAKE_SSH, GH_STUB, GIT_ID, URL, executable, git, ship, status

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"
WIDGET, GADGET = "The widget file exists", "The gadget file exists"
SPEC = f"""---
type: feature
branch: feat/x
status: APPROVED
tests:
  unit: "test -f widget.txt # test_widget.py"
---

# Spec: Widgets

## Acceptance criteria
- [ ] {WIDGET} — verify: `test -f widget.txt`
- [ ] {GADGET} — verify: `test -f gadget.txt`

## Tasks
- [ ] T1: add the widget
  - Verify: `test -f widget.txt`
- [ ] T2: add the gadget
  - Verify: `test -f gadget.txt`
"""


def world(tmp: Path) -> tuple[Path, Path, dict]:
    """`(task dir, checkout, env)`: an APPROVED two-task spec under `~/.agent/tasks`, and a clone of the local origin."""
    origin, main, task = tmp / "remote" / "acme" / "widgets.git", tmp / "main", tmp / ".agent" / "tasks" / "t1"
    executable(tmp / "bin" / "gh", GH_STUB)
    executable(tmp / "bin" / "ssh", FAKE_SSH)
    env = {
        **GIT_ID,
        "HOME": str(tmp),
        "PATH": f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "GIT_SSH": str(tmp / "bin" / "ssh"),
        "FAKE_SSH_ROOT": str(tmp / "remote"),
        "GH_CALLS": str(tmp / "calls"),
        "GH_OPEN": str(tmp / "open"),
        "GH_CLOSED": str(tmp / "closed"),
        "GH_VIEW": str(tmp / "view.json"),
        "GH_THREADS": str(tmp / "threads.json"),
        "GH_FAIL": str(tmp / "fail"),
        "CREW_MEMORY_DIR": str(tmp / "memory"),
    }
    origin.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", URL, str(main)], check=True, capture_output=True, env={**os.environ, **env})
    (main / "README.md").write_text("widgets\n", encoding="utf-8")
    for arguments in (["add", "."], ["commit", "-q", "-m", "base"], ["push", "-q", "origin", "HEAD:main"], ["remote", "set-head", "origin", "main"]):
        git(main, *arguments, env=env)
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text(SPEC, encoding="utf-8")
    (task / ".task-id").write_text(json.dumps({"slug": "t1", "branch": "feat/x", "repo_remote_url": URL}), encoding="utf-8")
    record_status(task, "APPROVED")
    (tmp / "body.md").write_text("The body.\n", encoding="utf-8")
    (tmp / ".agent" / "bin").mkdir(parents=True, exist_ok=True)
    (tmp / ".agent" / "bin" / "crew-review-findings.py").symlink_to(launcher("crew-review-findings.py"))
    return task, main, env


def prepare(env: dict, task: Path, main: Path, *ids: str) -> subprocess.CompletedProcess:
    scope = ["--tasks", *ids] if ids else []
    return cli(TOOL, "task-prepare", "--stage", "implement", "--root", str(main), "--task-dir", str(task), "--where", "here", *scope, env=env, cwd=main)


def reply(completed: list[str], criteria: list[str] | None = None, status: str = "passed") -> str:
    """The builder's final reply: a report heading and one `crew-reply` block."""
    block = {"schema_version": 1, "status": status, "completed": completed, "criteria": criteria or [], "unverified_claims": [], "checks": []}
    return f"## Implementation Report\n\ndone\n\n```crew-reply\n{json.dumps(block)}\n```\n"


def complete(env: dict, task: Path, main: Path, text: str = "", verified: bool = True) -> dict:
    """`task-report complete` on the checkout; its answer. A reply of `""` completes the saved REPORT.md; `verified` is
    the main session's word that the printed `run:` command passed."""
    given = ["--reply", text] if text else []
    given += ["--verified"] if verified else []
    done = cli(TOOL, "task-report", "--task-dir", str(task), "--action", "complete", "--repo", str(main), *given, "--json", env=env, cwd=main)
    assert done.returncode == 0, done
    return json.loads(done.stdout)["data"]


def boxes(task: Path) -> list[str]:
    """The checkbox state of every line of SPEC.md that has one, in order."""
    return [line[3:4] for line in (task / "SPEC.md").read_text(encoding="utf-8").splitlines() if line.startswith("- [")]


def test_two_tasks_go_from_prepare_to_done_with_every_box_ticked(tmp: Path) -> None:
    task, main, env = world(tmp)
    done = prepare(env, task, main)
    assert done.returncode == 0, done
    assert (main / ".git").is_dir() and git(main, "branch", "--show-current", env=env) == "feat/x"
    (main / "widget.txt").write_text("w\n", encoding="utf-8")
    (main / "gadget.txt").write_text("g\n", encoding="utf-8")
    answer = complete(env, task, main, reply(["T1", "T2"], [WIDGET, GADGET]))
    assert len(answer["ticked"]) == 4 and not answer["open"], answer
    assert boxes(task) == ["x"] * 4
    shipped = ship(tmp, env, str(task))
    assert shipped.returncode == 0, shipped
    assert status(task) == "DONE" and "[ ]" not in (task / "SPEC.md").read_text(encoding="utf-8")


def test_a_failed_report_ticks_what_passes_and_the_next_prepare_continues_to_done(tmp: Path) -> None:
    task, main, env = world(tmp)
    assert prepare(env, task, main).returncode == 0
    (main / "widget.txt").write_text("w\n", encoding="utf-8")
    answer = complete(env, task, main, reply(["T1"], [WIDGET], status="failed"))
    assert boxes(task) == ["x", " ", "x", " "] and "tasks=['T2']" in answer["next"], (boxes(task), answer)
    for arguments in (["add", "widget.txt"], ["commit", "-q", "-m", "T1"]):
        git(main, *arguments, env=env)
    assert prepare(env, task, main).returncode == 1, "a blind re-dispatch over the commits is refused"
    assert prepare(env, task, main, "T2").returncode == 0, "the open id is accepted over them"
    (main / "gadget.txt").write_text("g\n", encoding="utf-8")
    complete(env, task, main, reply(["T2"], [GADGET]))
    assert boxes(task) == ["x"] * 4
    assert ship(tmp, env, str(task)).returncode == 0 and status(task) == "DONE"


def test_criteria_stay_open_until_verified_and_an_unmatched_one_is_never_ticked(tmp: Path) -> None:
    task, main, env = world(tmp)
    assert prepare(env, task, main).returncode == 0
    (main / "test_widget.py").write_text("", encoding="utf-8")  # the changed test file that makes the unit command run
    answer = complete(env, task, main, reply(["T1", "T2"], [WIDGET, "A criterion nobody wrote"]), verified=False)
    assert boxes(task) == [" ", " ", "x", "x"], boxes(task)
    assert "run: test -f widget.txt # test_widget.py" in answer["lines"] and "complete(verified=true)" in answer["next"], answer
    assert any(line.startswith("unmatched criterion") for line in answer["lines"]), answer["lines"]
    complete(env, task, main, verified=True)
    assert boxes(task) == ["x", " ", "x", "x"], boxes(task)


def test_a_reply_saved_by_the_hook_completes_without_being_passed_again(tmp: Path) -> None:
    task, main, env = world(tmp)
    assert prepare(env, task, main).returncode == 0
    (main / "widget.txt").write_text("w\n", encoding="utf-8")
    (main / "gadget.txt").write_text("g\n", encoding="utf-8")
    text = reply(["T1", "T2"], [WIDGET, GADGET])
    transcript = tmp / "agent.jsonl"
    turns = [
        {"type": "user", "message": {"role": "user", "content": f"crew-task: {task}\nImplement."}},
        {"type": "assistant", "message": {"id": "m1", "role": "assistant", "model": "m-1", "content": [{"type": "text", "text": text}]}},
    ]
    transcript.write_text("".join(json.dumps(turn) + "\n" for turn in turns), encoding="utf-8")
    payload = {
        "hook_event_name": "SubagentStop",
        "agent_id": "a1",
        "agent_type": "crew-builder",
        "agent_transcript_path": str(transcript),
        "last_assistant_message": text,
    }
    assert hook(tmp, payload).returncode == 0 and (task / "REPORT.md").is_file()
    assert complete(env, task, main) and boxes(task) == ["x"] * 4


def test_a_review_fix_runs_after_the_pr_without_touching_the_spec(tmp: Path) -> None:
    task, main, env = world(tmp)
    assert prepare(env, task, main).returncode == 0
    (main / "widget.txt").write_text("w\n", encoding="utf-8")
    (main / "gadget.txt").write_text("g\n", encoding="utf-8")
    complete(env, task, main, reply(["T1", "T2"], [WIDGET, GADGET]))
    assert ship(tmp, env, str(task)).returncode == 0
    spec = task / "SPEC.md"
    (tmp / "open").touch()
    fix = json.dumps({"id": "F1", "text": "rename the widget content"})
    before = spec.read_bytes()
    again = cli(TOOL, "task-prepare", "--stage", "implement", "--root", str(main), "--task-dir", str(task), "--fixes", fix, "--json", env=env, cwd=main)
    assert again.returncode == 0, again
    assert "crew-task:" not in "".join(json.loads(again.stdout)["data"]["prompts"])
    (main / "widget.txt").write_text("renamed\n", encoding="utf-8")
    assert spec.read_bytes().replace(b"status: IMPLEMENTING", b"status: DONE") == before, "only the reopened status moves: no task line, no tick"


@pytest.mark.parametrize("text", ["no report here", "## Implementation Report\n\nno block\n"])
def test_a_reply_without_a_block_is_refused_and_ticks_nothing(tmp: Path, text: str) -> None:
    task, main, env = world(tmp)
    assert prepare(env, task, main).returncode == 0
    done = cli(TOOL, "task-report", "--task-dir", str(task), "--action", "complete", "--repo", str(main), "--reply", text, env=env, cwd=main)
    assert done.returncode == 1 and boxes(task) == [" "] * 4, done
