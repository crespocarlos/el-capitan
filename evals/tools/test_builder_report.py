#!/usr/bin/env python3
"""A builder's reply becomes its task's REPORT.md without the builder writing it.

The `SubagentStop` hook saves a `crew-builder` reply whose dispatch prompt opens with `crew-task: <TASK_DIR>`, from the
`## Implementation Report` heading on, when its closing `crew-reply` block is valid (`workflow.save_report`); the save is
recorded in the task's `.task-id`. A reply without the heading or the block, or another agent's reply, saves nothing.
The `task-report` verb saves the same way for a harness without the hook.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from cli_runner import launcher
from cli_runner import run as cli
from harness_hook import run as hook

from crew.core.replies import BuildReport, ReplyError, parse

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "src" / "crew"
TOOL = TOOLS / "tools" / "crew_tool.py"
BLOCK = {"schema_version": 1, "status": "passed", "completed": ["T1"], "criteria": [], "unverified_claims": [], "checks": ["test exit=0"]}


def report(**changes: object) -> str:
    """An Implementation Report whose `crew-reply` block is BLOCK with `changes`."""
    return f"## Implementation Report\n\n**Tasks:** 1/1 passed\n\n### Checks\ntest exit=0\n\n```crew-reply\n{json.dumps({**BLOCK, **changes})}\n```\n"


REPORT = report()


def world(tmp: Path) -> tuple[Path, Path]:
    """A HOME with crew-review-findings.py on its bin path and one IMPLEMENTING task."""
    home = tmp / "home"
    (home / ".agent" / "bin").mkdir(parents=True)
    (home / ".agent" / "bin" / "crew-review-findings.py").symlink_to(launcher("crew-review-findings.py"))
    task_dir = home / ".agent" / "tasks" / "built"
    task_dir.mkdir(parents=True)
    (task_dir / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Built\n\n## Tasks\n- [ ] T1: a\n", encoding="utf-8")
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
NO_BLOCK = "no report saved: the reply has no valid crew-reply block"
# (case, agent, the dispatch prompt, the reply, REPORT.md saved, what stdout must say)
CASES = [
    ("a builder reply", "crew-builder", HEAD + "Implement T1.", "Done.\n\n" + REPORT, True, "saved"),
    ("a reply to a scoped dispatch", "crew-builder", HEAD + "SCOPE: T1\n", REPORT, True, "saved"),
    ("a block that is not a build report", "crew-builder", HEAD + "Implement T1.", report(status="done"), False, NO_BLOCK),
    ("a reply without the heading", "crew-builder", HEAD + "Implement T1.", "report: done\n", False, "no report saved: the reply has no"),
    ("a builder prompt with no task line", "crew-builder", "Implement T1.", REPORT, False, "no report saved: the dispatch prompt has no"),
    ("a non-builder reply", "general-purpose", HEAD + "Implement T1.", REPORT, False, ""),
]


@pytest.mark.parametrize("case, agent, prompt, reply, saved, says", CASES, ids=[row[0] for row in CASES])
def test_the_hook_saves_a_builder_report(tmp: Path, case: str, agent: str, prompt: str, reply: str, saved: bool, says: str) -> None:
    home, task_dir = world(tmp)
    done = stop(tmp, home, prompt.format(task=task_dir), reply, agent)
    assert done.returncode == 0 and f"capture-reply: {says}" in done.stdout, done
    if not says:  # another agent's run says nothing about a report
        assert "report" not in done.stdout.lower(), done.stdout
    assert (task_dir / "REPORT.md").is_file() is saved and not list(task_dir.glob("REPORT.*.json")), "the record lives in .task-id"
    if not saved:
        return
    text = (task_dir / "REPORT.md").read_text(encoding="utf-8")
    assert text.startswith("## Implementation Report") and "Done." not in text, text[:80]
    saved_record = json.loads((task_dir / ".task-id").read_text(encoding="utf-8"))["report"]
    fields = ("status", "harness", "agent_id", "model")
    assert tuple(saved_record[field] for field in fields) == ("saved", "claude-code", "a1", "m-1"), saved_record


def test_a_saved_report_appends_builder_report_once_after_agent_end(tmp: Path) -> None:
    home, task_dir = world(tmp)
    prompt = (HEAD + "Implement T1.").format(task=task_dir)
    stop(tmp, home, prompt, REPORT, "crew-builder", {"input_tokens": 10, "output_tokens": 5})
    stop(tmp, home, prompt, REPORT, "crew-builder", {"input_tokens": 10, "output_tokens": 5})  # the same report again
    events = [json.loads(line.split("METRIC: ", 1)[1]) for line in (task_dir / "PROGRESS.md").read_text(encoding="utf-8").splitlines() if "METRIC: " in line]
    names = [event["event"] for event in events]
    assert names.count("builder_report") == 1 and names.index("builder_report") == names.index("agent_end") + 1, names
    assert (events[names.index("builder_report")]["agent_id"], events[names.index("builder_report")]["part"]) == ("a1", "final")


def test_the_report_verb_saves_a_reply(tmp: Path) -> None:
    """Without the hook the orchestrator passes the reply to `task-report save`; a reply without the heading or the block
    is refused and saves nothing; a save with the builder's `agent_id` records its `builder_report` as the hook does."""
    home, task_dir = world(tmp)
    env = {"HOME": str(home)}
    for reply in ("report: done", report(status="done")):
        refused = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", reply, env=env)
        assert refused.returncode == 1 and not (task_dir / "REPORT.md").exists(), refused
    done = cli(TOOL, "task-report", "--task-dir", str(task_dir), "--action", "save", "--reply", REPORT, "--agent-id", "a9", env=env)
    assert done.returncode == 0 and (task_dir / "REPORT.md").read_text(encoding="utf-8") == REPORT, done
    assert json.loads((task_dir / ".task-id").read_text(encoding="utf-8"))["report"]["harness"] == "main-session"
    assert '"event":"builder_report","agent_id":"a9","part":"final"' in (task_dir / "PROGRESS.md").read_text(encoding="utf-8"), done


def test_the_report_verb_offers_only_complete_and_save() -> None:
    from typing import get_args, get_type_hints

    from crew.core.task.task_builder_report import task_report

    assert get_args(get_type_hints(task_report)["action"]) == ("complete", "save")
    assert "verified" in get_type_hints(task_report) and "limit" not in get_type_hints(task_report)


def test_the_block_names_the_status_ids_criteria_claims_and_checks() -> None:
    parsed = parse(REPORT, "crew-builder")
    assert isinstance(parsed, BuildReport) and (parsed.status, parsed.completed, parsed.criteria, parsed.checks) == ("passed", ["T1"], [], ["test exit=0"])
    claims = report(unverified_claims=[{"claim": "docs build", "verify": "make docs"}])
    assert [(claim.claim, claim.verify) for claim in parse(claims, "crew-builder").unverified_claims] == [("docs build", "make docs")]
    with pytest.raises(ReplyError, match="no field 'tasks'"):
        parse(report(tasks={"passed": 1, "total": 1}), "crew-builder")
