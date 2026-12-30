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
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import median

from core.review import review_records as records
from core.review.outcome_schema import metric
from core.review.review_capture import SESSION
from core.review.review_personas import BY_NAME, lens_of
from core.review.review_transcript import entries
from core.review.review_vocabulary import PROBE, Outcome
from core.review.review_workspace import ran_light
from core.usage import dollars, measure
from lib.cli import ToolError
from lib.files import atomic_write
from lib.markdown import frontmatter_text
from lib.runtime import RuntimePaths

Row = dict[str, float | int | str | None]
ORCHESTRATOR = "orchestrator"
ADDRESS = "address"


def typed(item: dict) -> bool:
    """A prompt a person sent, not a tool result, a notification or injected text."""
    return item.get("type") == "user" and (item.get("origin") or {}).get("kind") == "human"


def orchestration(review_dir: Path) -> dict | None:
    """`session_share` of a review, saved as `orchestrator.json` so it outlives the transcript: remeasured while the
    transcript is there, since the share can still grow, and read back once it is gone."""
    saved = review_dir / "orchestrator.json"
    if used := session_share(review_dir):
        atomic_write(saved, json.dumps(used) + "\n")
        return used
    return json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else None


def session_share(review_dir: Path) -> dict | None:
    """`measure` of the main session's share of a finished review: from the last typed prompt before the review
    directory is first named, to the first one typed after the report was written. None while unfinished, or when the
    transcript is gone or was never recorded. Two reviews run under one prompt would share lines."""
    pointer, report = review_dir / SESSION, review_dir / "REVIEW.md"
    if not (pointer.is_file() and report.is_file() and (session := Path(pointer.read_text(encoding="utf-8").strip())).is_file()):
        return None
    found, done = entries(session), datetime.fromtimestamp(report.stat().st_mtime, UTC)
    named = next((index for index, item in enumerate(found) if review_dir.name in json.dumps(item["message"])), None)
    if named is None:
        return None
    start = next((index for index in range(named, -1, -1) if typed(found[index])), named)
    later = (index for index in range(named + 1, len(found)) if typed(found[index]) and datetime.fromisoformat(found[index]["timestamp"]) > done)
    end = next(later, len(found))
    if window := address_window(found, review_dir, done):
        end = min(end, max(window[0], start + 1))  # the address step is priced in its own row, not twice
    return measure(found[start:end])


def address_window(found: list[dict], review_dir: Path, done: datetime) -> tuple[int, int] | None:
    """Line range of the address step of a finished review, fixes and report included, up to the owner's next prompt. The
    review is the one whose directory the first `review_outcomes` call after the report names; the step begins at the
    address skill's start before that call, else at the call, and runs from the typed prompt before it to the next typed
    prompt, or to the end so far. Answers to its questions, and what follows them, are not in it. None without that call."""

    def called(item: dict, tool: str, text: str) -> bool:
        return any(
            isinstance(block, dict) and block.get("type") == "tool_use" and str(block.get("name")).endswith(tool) and text in json.dumps(block.get("input"))
            for block in item["message"].get("content") or []
        )

    after = next((index for index, item in enumerate(found) if datetime.fromisoformat(item.get("timestamp") or "1970-01-01T00:00:00+00:00") > done), len(found))
    begun = next((index for index in range(after, len(found)) if called(found[index], "review_outcomes", review_dir.name)), None)
    if begun is None:
        return None
    anchor = next((index for index in range(begun, after - 1, -1) if called(found[index], "Skill", "address-review")), begun)
    start = next((index for index in range(anchor, after - 1, -1) if typed(found[index])), anchor)
    return start, next((index for index in range(anchor + 1, len(found)) if typed(found[index])), len(found))


def address_share(review_dir: Path) -> dict | None:
    """`measure` of the address step of a finished review (`address_window`). None when the step is missing or the
    transcript is gone."""
    pointer, report = review_dir / SESSION, review_dir / "REVIEW.md"
    if not (pointer.is_file() and report.is_file() and (session := Path(pointer.read_text(encoding="utf-8").strip())).is_file()):
        return None
    found = entries(session)
    window = address_window(found, review_dir, datetime.fromtimestamp(report.stat().st_mtime, UTC))
    return measure(found[window[0] : window[1]]) if window else None


def addressing(review_dir: Path) -> dict | None:
    """`address_share`, saved as `address.json` so it outlives the transcript, as `orchestration` does."""
    saved = review_dir / "address.json"
    if used := address_share(review_dir):
        atomic_write(saved, json.dumps(used) + "\n")
        return used
    return json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else None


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
    light_reviews: int = 0  # finished reviews that ran the light tier, of `finished_reviews`
    finished_reviews: int = 0


def tier_counts(top: Path, repo: str, since: str) -> tuple[int, int]:
    """`(light, finished)`: the finished reviews (a `REVIEW.md` written since `since`) whose `assemble.json` recorded a light tier."""
    runs = [path.parent for path in sorted(top.glob("*/*/REVIEW.md")) if (not repo or repo.casefold() in path.relative_to(top).parts[0].casefold())]
    runs = [run for run in runs if date.fromtimestamp((run / "REVIEW.md").stat().st_mtime).isoformat() >= since]
    return sum(ran_light(run) for run in runs), len(runs)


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
    from core.review.assemble_inputs import contract_path

    found: dict[str, int] = {}
    for path in contract_path().parent.parent.glob("reviewer-*.md"):
        block, _ = frontmatter_text(path.read_text(encoding="utf-8", errors="replace"))
        if block and (cap := re.search(r"^maxTurns:[ \t]*(\d+)[ \t]*$", block, re.MULTILINE)):
            found[path.stem.removeprefix("reviewer-")] = int(cap.group(1))
    return found


def usage(top: Path, repo: str, since: str) -> tuple[float | None, list[Row], list[Row]]:
    """`(median dollars per review, a row per agent, a row per tool)` over the usage records saved since `since`, plus
    the orchestrator of each finished review. The median covers only reviews with a measured orchestrator, so a review
    is never counted without it. The `address` row is outside the median. A run on a model with no price leaves its dollars unknown, counted in `unpriced`.
    A split lens's reviewers of one review are one run, which costs what they cost together."""
    agents: dict[str, dict[tuple[Path, int], list[float | None]]] = {}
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
    for number, (folder, record) in enumerate(records_of):
        cost, lens = dollars(record["models"]), lens_of(record["persona"])
        split = lens in BY_NAME and BY_NAME[lens].split
        agents.setdefault(lens, {}).setdefault((folder, -1 if split else number), []).append(cost)
        if isinstance(record.get("turns"), int):
            turns.setdefault(lens, []).append(record["turns"])
        if record["persona"] not in (PROBE, ADDRESS):  # the address step follows the review; it is not in the review's price
            reviews.setdefault(folder, []).append(cost)
        for name, counted in record["tools"].items():
            tools.setdefault(name, Counter()).update(counted)
    complete = {folder for folder, _ in orchestrated}
    totals = [sum(cost for cost in costs if cost is not None) for folder, costs in reviews.items() if folder in complete and None not in costs]
    rows = []
    caps = turn_caps()
    for name, runs in sorted(agents.items()):
        priced = [sum(cost for cost in costs if cost is not None) for costs in runs.values() if None not in costs]
        per_run = round(sum(priced) / len(priced), 2) if priced else None
        row: Row = {"name": name, "runs": len(runs), "unpriced": len(runs) - len(priced), "usd_per_run": per_run}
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
        *tier_counts(RuntimePaths.default().reviews, repo, since),
    )
