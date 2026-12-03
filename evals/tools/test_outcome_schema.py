from __future__ import annotations

import pytest

from crew.core.review.outcome_schema import metric, quality_verdict, report_record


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
