from __future__ import annotations

import json
from pathlib import Path

import pytest

from crew.core.review.outcome_schema import metric, quality_verdict, report_record
from crew.core.review.review_metrics import review_metrics
from crew.lib.cli import ToolError, ok, text


def test_insufficient_review_outcomes_are_not_measurable() -> None:
    result = metric("unique_find_rate", 2, 2, "unique findings divided by findings", minimum=3)

    assert result.status == "not measurable"
    assert result.value is None
    assert quality_verdict([result]) == "missing"
    assert report_record([result])["verdict"] == "missing"


def test_missing_input_does_not_become_a_zero() -> None:
    result = metric("resolve_accept_rate", None, None, "accepted plans divided by plans")

    assert result.status == "missing"
    assert result.value is None


def test_measured_report_has_a_verdict() -> None:
    result = metric("fixed_rate", 3, 3, "fixed findings divided by decided findings")

    assert report_record([result], verdict="pass")["verdict"] == "pass"


def test_quality_verdict_rejects_a_verdict_for_insufficient_data() -> None:
    result = metric("friction_rate", 1, 1, "friction events divided by runs")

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
    adversarial = [("r1", f"f{n}", "adversarial", "fixed", "2026-11-02") for n in range(3)]
    journal(
        reviews / "app" / "outcomes.jsonl",
        *adversarial,
        ("r1", "f3", "adversarial", "deferred", "2026-11-02"),
        ("r1", "f3", "adversarial", "rejected", "2026-11-03"),
        ("r2", "g0", "architecture", "fixed", "2026-12-01"),
    )
    journal(reviews / "other" / "outcomes.jsonl", ("r9", "h0", "adversarial", "rejected", "2026-12-02"))

    found = review_metrics(repo="app")
    assert (found.reviews, found.decisions) == (2, 5)
    lenses = {str(row["name"]): row for row in found.personas}
    assert lenses["adversarial"] == {"name": "adversarial", "fixed": 3, "rejected": 1, "accepted": 0.75, "status": "measured"}
    assert lenses["architecture"]["status"] == "not measurable" and lenses["architecture"]["accepted"] is None
    answer = text(ok(found, [])).splitlines()  # the MCP answer: each rate must name its lens
    assert "adversarial fixed=3 rejected=1 accepted=0.75 measured" in answer, answer
    assert review_metrics(since="2026-12-01").decisions == 2
    with pytest.raises(ToolError):
        review_metrics(since="last week")
