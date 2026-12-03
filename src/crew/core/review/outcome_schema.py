"""Checked-in schemas for review, resolve, comparison, usage and friction outcomes.

Reports keep missing observations distinct from an observed zero. A ratio below the minimum
sample size is explicitly ``not measurable`` and has no quality verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["measured", "missing", "not measurable"]
Outcome = Literal["fixed", "dismissed", "already known", "deferred", "missing"]
Verdict = Literal["pass", "warn", "block", "missing"]

MIN_SAMPLES = 3
PASS_THRESHOLD = 0.5


@dataclass(frozen=True)
class Metric:
    """One bounded ratio and the evidence needed to interpret it."""

    name: str
    numerator: int | None
    denominator: int | None
    definition: str
    status: Status
    value: float | None


def metric(name: str, numerator: int | None, denominator: int | None, definition: str, minimum: int = MIN_SAMPLES) -> Metric:
    """Build a metric without turning absent or insufficient data into a quality claim."""
    if numerator is None or denominator is None:
        return Metric(name, numerator, denominator, definition, "missing", None)
    if denominator < 0 or numerator < 0 or numerator > denominator:
        raise ValueError(f"{name} has invalid numerator/denominator {numerator}/{denominator}")
    if denominator < minimum:
        return Metric(name, numerator, denominator, definition, "not measurable", None)
    return Metric(name, numerator, denominator, definition, "measured", numerator / denominator)


def quality_verdict(metrics: list[Metric]) -> Verdict:
    """Return no verdict unless every supplied quality metric is measurable."""
    if not metrics or any(item.status != "measured" for item in metrics):
        return "missing"
    return "pass" if all(item.value is not None and item.value >= PASS_THRESHOLD for item in metrics) else "warn"


def report_record(metric_values: list[Metric], verdict: Verdict | None = None) -> dict:
    """Serialize a report with identifiers, denominators, status and aggregation outcome."""
    measured_verdict = quality_verdict(metric_values)
    if verdict is not None and measured_verdict == "missing":
        raise ValueError("a report with missing or insufficient samples cannot carry a quality verdict")
    return {
        "schema_version": 1,
        "metrics": [
            {
                "name": item.name,
                "numerator": item.numerator,
                "denominator": item.denominator,
                "definition": item.definition,
                "status": item.status,
                "value": item.value,
            }
            for item in metric_values
        ],
        "verdict": verdict if verdict is not None else measured_verdict,
    }
