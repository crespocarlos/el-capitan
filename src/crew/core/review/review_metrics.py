"""How each lens's findings fared across every recorded review: the measurement a lens or model change is judged by.

A finding counts once, with the last outcome its review recorded. `accepted` is fixed over fixed plus rejected:
deferred and skipped findings say nothing about whether the lens was right. It is an `outcome_schema.metric`, so a
rate over too few verdicts is `not measurable`, never a quality claim.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import median

from crew.core.review import review_records as records
from crew.core.review.outcome_schema import metric
from crew.core.review.review_usage import ADDRESS, ORCHESTRATOR, SESSION, addressing, orchestration
from crew.core.review.review_vocabulary import PROBE, Outcome
from crew.core.usage import dollars
from crew.lib.cli import ToolError
from crew.lib.markdown import frontmatter_text
from crew.lib.runtime import RuntimePaths

Row = dict[str, float | int | str | None]


@dataclass
class Metrics:
    """One row per lens and per label: its `name`, the outcome counts, the `accepted` rate and that rate's `status`.
    Rows, not a name-keyed map, so the concise text answer keeps each name on its line."""

    reviews: int
    decisions: int
    personas: list[Row] = field(default_factory=list)
    labels: list[Row] = field(default_factory=list)
    usd_per_review: float | None = None  # the median over reviews with a measured orchestrator: lenses plus it, no probe
    costs: list[Row] = field(default_factory=list)
    tools: list[Row] = field(default_factory=list)


def decisions(top: Path, repo: str) -> dict[tuple[Path, str], dict]:
    """(review directory, fingerprint) → its last record, from every journal under `top`: a repository folder's and a
    review directory's. `repo` keeps the repository folders whose name contains it."""
    found: dict[tuple[Path, str], dict] = {}
    for path in sorted([*top.glob(f"*/{records.JOURNAL}"), *top.glob(f"*/*/{records.JOURNAL}")]):
        folder = path.relative_to(top).parts[0]
        if repo and repo.casefold() not in folder.casefold():
            continue
        for record in records.read_journal(path):
            value = str(record.get("outcome") or "").strip().lower()
            if value:
                found[records.owner(path, record), record["fingerprint"]] = {**record, "outcome": value}
    return found


def rates(name: str, counts: Counter[str]) -> Row:
    """The row: the name, the outcome counts, the accepted rate and its status (`not measurable` below `MIN_SAMPLES`)."""
    fixed, rejected = counts[Outcome.FIXED], counts[Outcome.REJECTED]
    accepted = metric("accepted", fixed, fixed + rejected, "fixed / (fixed + rejected)")
    value = round(accepted.value, 2) if accepted.value is not None else None
    return {"name": name, **dict(sorted(counts.items())), "accepted": value, "status": accepted.status}


def turn_caps() -> dict[str, int]:
    """Each persona's `maxTurns`, from the agent files beside the shared contract (`contract_path`: the run
    checkout's, else the one the installed `references` link leads to); empty when neither holds them."""
    from crew.core.review.assemble_inputs import contract_path

    found: dict[str, int] = {}
    for path in contract_path().parent.parent.glob("reviewer-*.md"):
        block, _ = frontmatter_text(path.read_text(encoding="utf-8", errors="replace"))
        if block and (cap := re.search(r"^maxTurns:[ \t]*(\d+)[ \t]*$", block, re.MULTILINE)):
            found[path.stem.removeprefix("reviewer-")] = int(cap.group(1))
    return found


def usage(top: Path, repo: str, since: str) -> tuple[float | None, list[Row], list[Row]]:
    """`(median dollars per review, a row per agent, a row per tool)` over the usage records saved since `since`, plus
    the orchestrator of each finished review. The median covers only reviews with a measured orchestrator, so a review
    is never counted without it. The `address` row is outside the median. A run on a model with no price leaves its dollars unknown, counted in `unpriced`."""
    agents: dict[str, list[float | None]] = {}
    reviews: dict[Path, list[float | None]] = {}
    tools: dict[str, Counter[str]] = {}
    turns: dict[str, list[int]] = {}  # a record saved before turns were counted has none, so it is left out

    def kept(path: Path) -> bool:
        return (not repo or repo.casefold() in path.relative_to(top).parts[0].casefold()) and date.fromtimestamp(path.stat().st_mtime).isoformat() >= since

    records_of = [(path.parent, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(top.glob("*/*/*.usage.json")) if kept(path)]
    orchestrated = [(path.parent, used) for path in sorted(top.glob(f"*/*/{SESSION}")) if kept(path) and (used := orchestration(path.parent))]
    records_of += [(folder, {"persona": ORCHESTRATOR, **used}) for folder, used in orchestrated]
    records_of += [
        (path.parent, {"persona": ADDRESS, **used}) for path in sorted(top.glob(f"*/*/{SESSION}")) if kept(path) and (used := addressing(path.parent))
    ]
    for folder, record in records_of:
        cost = dollars(record["models"])
        agents.setdefault(record["persona"], []).append(cost)
        if isinstance(record.get("turns"), int):
            turns.setdefault(record["persona"], []).append(record["turns"])
        if record["persona"] not in (PROBE, ADDRESS):  # the address step follows the review; it is not in the review's price
            reviews.setdefault(folder, []).append(cost)
        for name, counted in record["tools"].items():
            tools.setdefault(name, Counter()).update(counted)
    complete = {folder for folder, _ in orchestrated}
    totals = [sum(cost for cost in costs if cost is not None) for folder, costs in reviews.items() if folder in complete and None not in costs]
    rows = []
    caps = turn_caps()
    for name, costs in sorted(agents.items()):
        priced = [cost for cost in costs if cost is not None]
        per_run = round(sum(priced) / len(priced), 2) if priced else None
        row: Row = {"name": name, "runs": len(costs), "unpriced": len(costs) - len(priced), "usd_per_run": per_run}
        if used := turns.get(name):
            # A run at its cap was cut off: it may have no final reply, so it reads like a quiet run without this count.
            # A resumed run's saved transcript holds its resume too, so its messages count: a run resumed once can
            # reach the cap without having been cut off.
            row |= {"turns_max": max(used), "at_cap": sum(count >= caps[name] for count in used) if name in caps else None}
        rows.append(row)
    return round(median(totals), 2) if totals else None, rows, [{"name": name, **counted} for name, counted in sorted(tools.items())]


def review_metrics(repo: str = "", since: str = "") -> Metrics:
    """Per-lens and per-label outcome counts over the recorded reviews, with each one's accepted rate, and what the
    agents cost and which tools they called.

    Args:
        repo: keep only reviews whose repository folder contains this text (default: every repository)
        since: keep only decisions recorded on or after this ISO date, e.g. 2026-11-01 (default: all)
    """
    try:
        since = date.fromisoformat(since).isoformat() if since else ""
    except ValueError as error:  # compared as text, a malformed date would filter silently
        raise ToolError("usage", f"since is not an ISO date: {since}", "since", "pass YYYY-MM-DD", 2) from error
    personas: dict[str, Counter[str]] = {}
    labels: dict[str, Counter[str]] = {}
    kept = {key: record for key, record in decisions(RuntimePaths.default().reviews, repo).items() if str(record.get("ts", "")) >= since}
    for record in kept.values():
        named = record.get("persona")
        for lens in named if isinstance(named, list) else [named]:
            personas.setdefault(str(lens or "unknown"), Counter())[record["outcome"]] += 1
        labels.setdefault(str(record.get("label") or "unknown"), Counter())[record["outcome"]] += 1
    return Metrics(
        len({review for review, _ in kept}),
        len(kept),
        [rates(lens, counts) for lens, counts in sorted(personas.items())],
        [rates(label, counts) for label, counts in sorted(labels.items())],
        *usage(RuntimePaths.default().reviews, repo, since),
    )
