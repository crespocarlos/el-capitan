from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from core.review.outcome_schema import metric, quality_verdict, report_record
from core.review.review_metrics import review_metrics
from core.session_metrics import session_metrics
from lib.cli import ToolError, ok, text


def test_missing_input_does_not_become_a_zero() -> None:
    result = metric("resolve_accept_rate", None, None, "accepted plans divided by plans")

    assert result.status == "missing"
    assert result.value is None


def test_quality_verdict_rejects_a_verdict_for_insufficient_data() -> None:
    result = metric("friction_rate", 1, 1, "friction events divided by runs")

    assert result.status == "not measurable" and result.value is None
    assert quality_verdict([result]) == "missing" and report_record([result])["verdict"] == "missing"
    with pytest.raises(ValueError, match="cannot carry a quality verdict"):
        report_record([result], verdict="pass")


def journal(path: Path, *rows: tuple[str, str, str, str, str]) -> None:
    """Rows of (review dir name, fingerprint, persona, outcome, date) into one repository journal."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        {"review_dir": str(path.parent / run), "fingerprint": key, "persona": [lens], "label": "attention", "outcome": outcome, "ts": f"{day}T10:00:00+00:00"}
        for run, key, lens, outcome, day in rows
    ]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")


def test_review_metrics_count_each_finding_once_and_mark_a_small_sample(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Would catch a re-decided finding counted twice, a filter ignored, or a 1-of-1 lens reported as a 100% rate."""
    monkeypatch.setenv("HOME", str(tmp))
    reviews = tmp / ".agent" / "reviews"
    attack = [("r1", f"f{n}", "attack", "fixed", "2026-11-02") for n in range(3)]
    journal(
        reviews / "app" / "outcomes.jsonl",
        *attack,
        ("r1", "f3", "attack", "deferred", "2026-11-02"),
        ("r1", "f3", "attack", "rejected", "2026-11-03"),
        ("r2", "g0", "impact", "fixed", "2026-12-01"),
    )
    journal(reviews / "other" / "outcomes.jsonl", ("r9", "h0", "attack", "rejected", "2026-12-02"))

    found = review_metrics(repo="app")
    assert (found.reviews, found.decisions) == (2, 5)
    lenses = {str(row["name"]): row for row in found.personas}
    assert lenses["attack"] == {"name": "attack", "fixed": 3, "rejected": 1, "accepted": 0.75, "status": "measured"}
    assert lenses["impact"]["status"] == "not measurable" and lenses["impact"]["accepted"] is None
    answer = text(ok(found, [])).splitlines()  # the MCP answer: each rate must name its lens
    assert "attack fixed=3 rejected=1 accepted=0.75 measured" in answer, answer
    assert review_metrics(since="2026-12-01").decisions == 2
    with pytest.raises(ToolError):
        review_metrics(since="last week")


def test_review_metrics_count_the_finished_reviews_that_ran_light(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Would catch the light share counting an unfinished review or reading the wrong `assemble.json` field."""
    monkeypatch.setenv("HOME", str(tmp))
    runs = [("app", "1", "light: 1 file", True), ("app", "2", "", True), ("app", "3", "light: 1 file", False), ("other", "4", "light: 1 file", True)]
    for repo, run, light, finished in runs:
        folder = tmp / ".agent" / "reviews" / repo / run
        folder.mkdir(parents=True)
        (folder / "assemble.json").write_text(json.dumps({"light": light}), encoding="utf-8")
        if finished:
            (folder / "REVIEW.md").write_text("Verdict: PASS\n", encoding="utf-8")
    found = review_metrics(repo="app")
    assert (found.light_reviews, found.finished_reviews) == (1, 2)


def transcript(path: Path, *calls: tuple[str, dict]) -> None:
    """A transcript of one assistant message per tool call, in Claude Code's line shape."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": args}]}} for name, args in calls]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")


def test_session_metrics_count_searches_per_agent_type_in_the_window(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Would catch a subagent counted as the session, a text search after the index counted as first, a transcript or
    guard line outside the window counted, or skipped skills not split per skill."""
    monkeypatch.setenv("HOME", str(tmp))
    (tmp / ".agent" / "state").mkdir(parents=True)
    (tmp / ".agent" / "config.json").write_text(json.dumps({"mcp": {"docs": ["docs-a"], "code_search": ["index-b"]}}), encoding="utf-8")
    project = tmp / "claude" / "projects" / "repo"
    transcript(project / "s1.jsonl", ("Grep", {"pattern": "x"}), ("mcp__index-b__search", {}))
    explore = project / "s1" / "subagents" / "agent-e1.jsonl"
    transcript(explore, ("mcp__index-b__search", {}), ("Bash", {"command": "cd src && rg foo"}), ("mcp__docs-a__fetch", {}))
    explore.with_suffix(".meta.json").write_text(json.dumps({"agentType": "Explore"}), encoding="utf-8")
    old = project / "s0.jsonl"
    transcript(old, ("Grep", {"pattern": "x"}))
    os.utime(old, (0, 0))
    (tmp / ".agent" / "state" / "guard.log").write_text(
        "2026-01-01T00:00:00Z\tskill-gate\tclaude-code\t1\n"
        "2026-12-20T00:00:00Z\tskill-gate\tclaude-code\t1\n"
        "2026-12-20T00:00:01Z\tskill-gate-skipped\tclaude-code\tengineering,typescript\n",
        encoding="utf-8",
    )

    found = session_metrics(since="2026-12-01", config_dir=[str(tmp / "claude")])
    rows = {str(row["agent"]): row for row in found.agents}
    counted = ("code_search", "docs", "text_search", "text_first")
    assert found.transcripts == 2
    assert [rows["main"][key] for key in counted] == [1, 0, 1, 1]
    assert [rows["Explore"][key] for key in counted] == [1, 1, 1, 0]
    assert rows["Explore"]["status"] == "not measurable" and rows["Explore"]["code_search_rate"] is None
    assert found.guard == {"skill-gate": 1, "skill-gate-skipped": 1}
    assert found.skipped_skills == {"engineering": 1, "typescript": 1}
