#!/usr/bin/env python3
"""A builder's reply becomes its task's REPORT.md without the builder writing it.

The `SubagentStop` hook saves a `crew-builder` reply whose dispatch prompt opens with `crew-task: <TASK_DIR>`, from
the `## Implementation Report` heading on, beside a provenance record; a report that fails `report-check` is still
saved, with one WARN line in PROGRESS.md. A reply without the heading, or another agent's reply, saves nothing.
The `task-report` verb does the same for a harness without the hook.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cli_runner import launcher
from cli_runner import run as cli
from harness_hook import run as hook

from crew.tools.crew_tool import CALL, function, signature

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "src" / "crew"
TASK = TOOLS / "scripts" / "crew_task.py"
TOOL = TOOLS / "tools" / "crew_tool.py"
GATES = {"schema_version": 1, "gates": [{"name": "test", "exit": 0}]}
REPORT = (
    "## Implementation Report\n\n**Tasks:** 1/1 passed\n**Harness:** claude-code\n\n### Quality gates\n"
    "test exit=0\n- `test` — pass\n\n```crew-reply\n"
    '{"schema_version": 1, "tasks": {"passed": 1, "total": 1}, "gates": [{"name": "test", "exit": 0}], "unverified_claims": []}\n```\n'
)


def world(tmp: Path) -> tuple[Path, Path]:
    """A HOME with crew-review-findings.py on its bin path and one IMPLEMENTING task with a gates file."""
    home = tmp / "home"
    (home / ".agent" / "bin").mkdir(parents=True)
    (home / ".agent" / "bin" / "crew-review-findings.py").symlink_to(launcher("crew-review-findings.py"))
    task_dir = home / ".agent" / "tasks" / "built"
    task_dir.mkdir(parents=True)
    (task_dir / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Built\n\n## Tasks\n- [x] T6.13: a\n- [ ] b\n- [x] T6.13b: c\n", encoding="utf-8")
    (task_dir / "gates.json").write_text(json.dumps(GATES), encoding="utf-8")
    return home, task_dir


def stop(tmp: Path, home: Path, prompt: str, reply: str, agent: str, usage: dict | None = None, agent_id: str = "a1") -> subprocess.CompletedProcess:
    """One SubagentStop over a transcript whose last assistant message is `reply` (with `usage`, when given), which the
    payload's `last_assistant_message` carries too, as Claude Code documents."""
    said = {"id": "m1", "role": "assistant", "model": "m-1", "content": [{"type": "text", "text": reply}], **({"usage": usage} if usage else {})}
    turns = [{"type": "user", "message": {"role": "user", "content": prompt}}, {"type": "assistant", "message": said}]
    transcript = tmp / "agent.jsonl"
    transcript.write_text("".join(json.dumps(turn) + "\n" for turn in turns), encoding="utf-8")
    payload = {
        "hook_event_name": "SubagentStop",
        "agent_id": agent_id,
        "agent_type": agent,
        "agent_transcript_path": str(transcript),
        "last_assistant_message": reply,
    }
    return hook(home, payload)


HEAD = "crew-task: {task}\n"
FAILING = REPORT.replace('"exit": 0', '"exit": 1')
# (case, agent, the dispatch prompt, the reply, the files that must be saved, a WARN expected, what stdout must say)
CASES = [
    ("a builder reply", "crew-builder", HEAD + "Implement T1.", "Done.\n\n" + REPORT, ["REPORT.md"], False, "saved"),
    ("a batch reply", "crew-builder", "TASK_RANGE: T4.1-T4.6\n" + HEAD + "\nImplement T4.1-T4.6.", REPORT, ["REPORT.part-T4.1-T4.6.md"], False, "saved"),
    (
        "the final batch's reply",
        "crew-builder",
        HEAD + "TASK_RANGE: T7-T9 final\n\nMerge the parts.",
        REPORT,
        ["REPORT.md", "REPORT.part-T7-T9.md"],
        False,
        "saved",
    ),
    ("a range quoted below the header", "crew-builder", HEAD + "\nEarlier parts:\nTASK_RANGE: T1-T6\n", REPORT, ["REPORT.md"], False, "saved"),
    (
        "two ranges in the header",
        "crew-builder",
        HEAD + "TASK_RANGE: T1-T6\nTASK_RANGE: T7-T9 final\n",
        REPORT,
        [],
        False,
        "no report saved: 2 TASK_RANGE lines",
    ),
    ("an unreadable range", "crew-builder", HEAD + "TASK_RANGE: 1-6\n", REPORT, [], False, "no report saved: unreadable TASK_RANGE"),
    ("a reply that fails report-check", "crew-builder", HEAD + "Implement T1.", FAILING, ["REPORT.md"], True, "saved"),
    ("a reply without the heading", "crew-builder", HEAD + "Implement T1.", "report: done\n", [], False, "no report saved: the reply has no"),
    ("a builder prompt with no task line", "crew-builder", "Implement T1.", REPORT, [], False, "no report saved: the dispatch prompt has no"),
    ("a non-builder reply", "general-purpose", HEAD + "Implement T1.", REPORT, [], False, ""),
]


@pytest.mark.parametrize("case, agent, prompt, reply, saved, warned, says", CASES, ids=[row[0] for row in CASES])
def test_the_hook_saves_a_builder_report(tmp: Path, case: str, agent: str, prompt: str, reply: str, saved: list[str], warned: bool, says: str) -> None:
    home, task_dir = world(tmp)
    done = stop(tmp, home, prompt.format(task=task_dir), reply, agent)
    assert done.returncode == 0 and f"capture-reply: {says}" in done.stdout, done
    if not says:  # another agent's run says nothing about a report
        assert "report" not in done.stdout.lower(), done.stdout
    reports = sorted(path.name for path in task_dir.glob("REPORT*.md"))
    progress_file = task_dir / "PROGRESS.md"
    progress = progress_file.read_text(encoding="utf-8") if progress_file.exists() else ""
    assert reports == saved and ("WARN: " + saved[0] + " fails report-check" in progress if warned else "WARN" not in progress), (reports, progress)
    for name in saved:
        text = (task_dir / name).read_text(encoding="utf-8")
        record = json.loads((task_dir / name.replace(".md", ".provenance.json")).read_text(encoding="utf-8"))
        assert text.startswith("## Implementation Report") and "Done." not in text, text[:80]
        assert (record["harness"], record["agent_id"], record["model"], record["report"]) == ("claude-code", "a1", "m-1", name), record
        assert record["report_check"] == ("fail" if warned else "ok"), record


@pytest.mark.parametrize(
    "prompt, reply, part",
    [
        (HEAD + "Implement T1.", REPORT, "final"),
        ("TASK_RANGE: T4.1-T4.6\n" + HEAD + "\nImplement T4.1-T4.6.", REPORT, "T4.1-T4.6"),
        (HEAD + "Implement T1.", "report: done\n", None),
    ],
    ids=["final report", "part report", "no report"],
)
def test_a_saved_report_appends_builder_report_after_agent_end(tmp: Path, prompt: str, reply: str, part: str | None) -> None:
    home, task_dir = world(tmp)
    stop(tmp, home, prompt.format(task=task_dir), reply, "crew-builder", {"input_tokens": 10, "output_tokens": 5})
    progress = (task_dir / "PROGRESS.md").read_text(encoding="utf-8")
    events = [json.loads(line.split("METRIC: ", 1)[1]) for line in progress.splitlines() if "METRIC: " in line]
    names = [event["event"] for event in events]
    if part is None:
        assert "agent_end" in names and "builder_report" not in names, names
        return
    if part == "final":
        assert names[-2:] == ["agent_end", "builder_report"], names
        assert (events[-1]["agent_id"], events[-1]["part"]) == ("a1", part), events[-1]
    else:
        assert names[-3:] == ["agent_end", "builder_report", "builder_handoff"], names
        assert (events[-2]["agent_id"], events[-2]["part"]) == ("a1", part), events[-2]
        assert events[-1]["part"] == part and "completed" in events[-1] and "remaining" in events[-1], events[-1]


def test_the_report_verb_saves_a_reply_and_checks_it(tmp: Path) -> None:
    """Without the hook the orchestrator passes the reply to `task-report save`; a reply without the heading is refused
    and saves nothing; a save with the builder's `agent_id` records its `builder_report` as the hook does; `check`
    holds a draft to the gates file."""
    home, task_dir = world(tmp)
    env = {"HOME": str(home)}
    missing = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", "report: done", env=env)
    assert missing.returncode == 1 and not (task_dir / "REPORT.md").exists(), missing
    args = ("task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", REPORT, "--task-range", "T7-T9", "--final", "--agent-id", "a9")
    done = cli(TOOL, *args, env=env)
    record = json.loads((task_dir / "REPORT.part-T7-T9.provenance.json").read_text(encoding="utf-8"))
    assert done.returncode == 0 and (task_dir / "REPORT.part-T7-T9.md").read_text(encoding="utf-8") == REPORT, done
    assert (task_dir / "REPORT.md").read_text(encoding="utf-8") == REPORT, "the final batch also saves REPORT.md"
    assert record["harness"] == "main-session" and record["report_check"] == "ok", record
    assert '"event":"builder_report","agent_id":"a9","part":"T7-T9"' in (task_dir / "PROGRESS.md").read_text(encoding="utf-8"), done
    wrong = {"verb": "task-report", "arguments": {"task_dir": str(task_dir), "action": "check", "reply": REPORT.replace('"exit": 0}]', '"exit": 1}]')}}
    request = json.dumps({**wrong, "signature": signature(function("task-report"))})
    child = subprocess.run([sys.executable, "-m", "crew.tools.crew_tool", CALL], input=request, capture_output=True, text=True, env={**os.environ, **env})
    answer = json.loads(child.stdout)
    assert not answer["ok"] and answer["error"]["code"] == "mismatch" and "differ from the verify result" in answer["error"]["message"], answer
    checked = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "check", "--reply", REPORT, "--json", env=env)
    completed = json.loads(checked.stdout)["data"]["completed"]
    assert completed == ["T6.13", "T6.13b"], f"`completed` is the ids SPEC.md ticks, never the report's word: {checked}"


def test_report_check_tier_follows_the_fast_result_over_a_later_build_result(tmp: Path) -> None:
    """A builder's report is held to `gates.fast.json` while it exists, so the conductor's build run (`gates.json`) never breaks it."""
    home, task_dir = world(tmp)
    (task_dir / "gates.fast.json").write_text(json.dumps(GATES), encoding="utf-8")
    (task_dir / "gates.json").write_text(json.dumps({"gates": [{"name": "test", "exit": 0}, {"name": "build", "exit": 0}]}), encoding="utf-8")
    checked = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "check", "--reply", REPORT, "--json", env={"HOME": str(home)})
    assert checked.returncode == 0, checked
    (task_dir / "gates.fast.json").write_text(json.dumps({"gates": [{"name": "other", "exit": 0}]}), encoding="utf-8")
    refused = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "check", "--reply", REPORT, "--json", env={"HOME": str(home)})
    assert refused.returncode != 0, "a gate missing from the report fails the check"


def test_a_new_agents_report_supersedes_the_old_one_and_the_same_agent_is_refused(tmp: Path) -> None:
    """A re-dispatched batch (same part name, new agent) and a second round's REPORT.md save, keeping the old pair as
    `*.superseded-<utc>`; the agent that wrote the current report cannot save again."""
    home, task_dir = world(tmp)
    batch = "TASK_RANGE: T4.1-T4.6\n" + HEAD + "\nImplement T4.1-T4.6."
    first = REPORT.replace("1/1", "1/2")
    stop(tmp, home, batch.format(task=task_dir), first, "crew-builder")
    refused = stop(tmp, home, batch.format(task=task_dir), REPORT, "crew-builder")
    assert "already has a saved report" in refused.stdout and not list(task_dir.glob("*.superseded-*")), refused
    again = stop(tmp, home, batch.format(task=task_dir), REPORT, "crew-builder", agent_id="a2")
    assert "capture-reply: saved" in again.stdout, again
    part = task_dir / "REPORT.part-T4.1-T4.6.md"
    old = [path for path in task_dir.glob("REPORT.part-T4.1-T4.6.md.superseded-*")]
    assert part.read_text(encoding="utf-8") == REPORT and len(old) == 1 and old[0].read_text(encoding="utf-8") == first, list(task_dir.iterdir())
    assert list(task_dir.glob("REPORT.part-T4.1-T4.6.provenance.json.superseded-*")), "the provenance is kept too"
    env = {"HOME": str(home)}
    args = ("task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", REPORT)
    assert cli(TOOL, *args, "--agent-id", "r1", env=env).returncode == 0
    second = cli(TOOL, *args, "--agent-id", "r2", env=env)
    assert second.returncode == 0 and list(task_dir.glob("REPORT.md.superseded-*")), "a second round's REPORT.md saves"
    same = cli(TOOL, *args, "--agent-id", "r2", env=env)
    assert same.returncode == 1 and "already has a saved report" in same.stderr + same.stdout, same


def test_the_hook_and_the_verb_record_the_same_remaining_ids(tmp: Path) -> None:
    """A part saved by the hook and one saved by `task-report` both hold every open task as `remaining`, in the
    provenance and in the handoff METRIC."""
    home, task_dir = world(tmp)
    (task_dir / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n## Tasks\n- [x] T1: a\n- [ ] T2: b\n- [ ] T3: c\n- [ ] T4: d\n", encoding="utf-8")
    stop(tmp, home, ("TASK_RANGE: T1-T2\n" + HEAD + "\nImplement.").format(task=task_dir), REPORT, "crew-builder")
    args = ("task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", REPORT, "--task-range", "T3-T4", "--agent-id", "a2")
    cli(TOOL, *args, env={"HOME": str(home)})
    for part in ("T1-T2", "T3-T4"):
        record = json.loads((task_dir / f"REPORT.part-{part}.provenance.json").read_text(encoding="utf-8"))
        assert (record["completed"], record["remaining"]) == (["T1"], ["T2", "T3", "T4"]), record
    assert (task_dir / "PROGRESS.md").read_text(encoding="utf-8").count('"completed":"T1","remaining":"T2,T3,T4"') == 2


def test_a_resumed_agent_corrects_its_own_failed_report_but_not_a_good_or_other_one(tmp: Path) -> None:
    """The same agent id saving the same part again supersedes its report only when report-check failed; a good report,
    or one of another part, keeps the refusal."""
    home, task_dir = world(tmp)
    batch = ("TASK_RANGE: T4.1-T4.3\n" + HEAD + "\nImplement.").format(task=task_dir)
    stop(tmp, home, batch, FAILING, "crew-builder")
    fixed = stop(tmp, home, batch, REPORT, "crew-builder")
    assert "capture-reply: saved" in fixed.stdout and (task_dir / "REPORT.part-T4.1-T4.3.md").read_text(encoding="utf-8") == REPORT, fixed
    assert len(list(task_dir.glob("REPORT.part-T4.1-T4.3.md.superseded-*"))) == 1
    again = stop(tmp, home, batch, REPORT.replace("1/1", "1/2"), "crew-builder")
    assert "already has a saved report" in again.stdout, "a good report is final"
    other = stop(tmp, home, ("TASK_RANGE: T5-T6\n" + HEAD).format(task=task_dir), REPORT.replace("1/1", "1/3"), "crew-builder")
    assert "already has a saved report" in other.stdout, "another part needs a new agent"


def test_an_unreadable_spec_records_unknown_handoff_ids(tmp: Path) -> None:
    """A spec that cannot be read leaves `completed` and `remaining` null in the provenance and `?` in the METRIC."""
    home, task_dir = world(tmp)
    (task_dir / "SPEC.md").write_bytes(b"---\nstatus: IMPLEMENTING\n---\n\xff\xfe")
    stop(tmp, home, ("TASK_RANGE: T1-T2\n" + HEAD + "\nImplement.").format(task=task_dir), REPORT, "crew-builder")
    record = json.loads((task_dir / "REPORT.part-T1-T2.provenance.json").read_text(encoding="utf-8"))
    assert record["completed"] is None and record["remaining"] is None, record
    assert '"completed":"?","remaining":"?"' in (task_dir / "PROGRESS.md").read_text(encoding="utf-8")


def test_a_failed_handoff_append_names_builder_handoff(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from crew.core.task import task_builder_report as module

    _, task_dir = world(tmp)
    calls = []

    def append(directory: Path, line: str) -> None:
        calls.append(line)
        if line.startswith("builder_handoff"):
            raise OSError("disk full")

    monkeypatch.setattr(module, "append_metric", append)
    said = module.recorded(task_dir, "saved x", "a1", ("T1", "T2", False))
    assert said == "saved x\nwarning: builder_handoff not recorded: disk full" and len(calls) == 2, said


def test_a_saved_report_whose_builder_report_cannot_be_recorded_still_says_saved(tmp: Path) -> None:
    """PROGRESS.md is a directory, so the save succeeds and the METRIC append fails: the `saved` line stays, with a
    warning line after it."""
    home, task_dir = world(tmp)
    (task_dir / "PROGRESS.md").mkdir()
    done = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", REPORT, "--agent-id", "a9", env={"HOME": str(home)})
    assert done.returncode == 0 and (task_dir / "REPORT.md").read_text(encoding="utf-8") == REPORT, done
    assert "saved " in done.stdout and "warning: builder_report not recorded" in done.stdout, done
