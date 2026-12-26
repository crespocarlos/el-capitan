"""A finished review's findings with their recorded outcomes (`review_outcomes`), and recording a decision on each
(`review_record_outcome`). The journal itself is `review_records`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypedDict

from crew.core.memory.memory_paths import memory_root
from crew.core.review import review_records as records
from crew.core.review.review_coverage import assessment_fingerprint, requested_changes
from crew.core.review.review_status import REVIEW_FILE, verdict_word
from crew.core.review.review_vocabulary import Label, Outcome, Verdict
from crew.lib.cli import ToolError


@dataclass
class Reviewed:
    """A review run: its findings (fingerprint, persona, label, confidence, title, anchor) and its recorded outcomes."""

    review_dir: str
    findings: list[dict]
    outcomes: dict


def review_outcomes(review_dir: str, acted: list[str] | None = None) -> Reviewed:
    """A review's findings with their fingerprints and its recorded outcomes; refuses while an acted finding has none.
    At BLOCK, each lens requesting changes is listed too, as an `assessment:<lens>` entry to decide. `candidates_due`
    names each acted, rejected finding that no memory draft or entry cites yet.

    Args:
        review_dir: the review run's directory
        acted: the fingerprints this run applied, adapted or rejected; each needs a recorded outcome
    """
    found = Path(review_dir).resolve() if review_dir else None
    if found is None or not (found / "consolidation.json").is_file():
        raise ToolError("review", f"no finished review in {review_dir or 'the arguments'}", "review_dir", "finish a review first, then pass its directory", 2)
    items = json.loads((found / "consolidation.json").read_text(encoding="utf-8")).get("findings", [])
    keys = ("fingerprint", "persona", "label", "confidence", "title", "file", "line")
    findings = [{key: item.get(key) for key in keys if item.get(key) not in (None, "", [])} for item in items if isinstance(item, dict)]
    try:
        blocked = (verdict_word((found / REVIEW_FILE).read_text(encoding="utf-8")) or "").upper() == Verdict.BLOCK
    except OSError:
        blocked = False
    asked = requested_changes(found) if blocked else {}  # a BLOCK a lens holds: one outcome per lens, as for a finding
    findings += [
        {"fingerprint": assessment_fingerprint(lens), "persona": lens, "label": Label.BLOCKING, "title": f"{lens} requested changes: {clause}"}
        for lens, clause in asked.items()
    ]
    missing = records.missing(found, acted or [])
    if missing:
        raise ToolError("refused", f"no recorded outcome for: {', '.join(missing)}", "outcomes", "record each with review-record-outcome")
    decided = records.decided(found)
    rejected = [fingerprint for fingerprint in acted or [] if decided.get(fingerprint) == Outcome.REJECTED]
    cited = memory_text() if rejected else ""
    due = [fingerprint for fingerprint in rejected if f"finding {fingerprint}" not in cited]
    return Reviewed(str(found), findings, {**records.summary(found), **({"candidates_due": due} if due else {})})


def memory_text() -> str:
    """The text of every memory draft and entry, read once: a rejected finding's candidate cites it as `finding <fingerprint>`."""
    return "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in sorted(memory_root().rglob("*.md")) if path.is_file())


class Moved(TypedDict, total=False):
    memory_id: list[str]
    confidence: int
    confidence_from: int
    validation: str
    probe: Literal["confirmed", "refuted", "inconclusive"]


class Decision(Moved):
    """What happened to one finding: `fingerprint`, `persona` and `label` as `review-outcomes` lists them."""

    fingerprint: str
    persona: str
    label: Label
    outcome: Outcome
    reason: str


@dataclass
class Recorded:
    recorded: list[str]  # the fingerprints written


def scored(review_dir: Path) -> dict[str, int]:
    """Each finding's confidence as the finished review recorded it; {} without one."""
    try:
        items = json.loads((review_dir / "consolidation.json").read_text(encoding="utf-8")).get("findings", [])
    except (OSError, ValueError):
        return {}
    return {item["fingerprint"]: item["confidence"] for item in items if isinstance(item, dict) and item.get("confidence") is not None}


def review_record_outcome(review_dir: Path, decisions: list[Decision]) -> Recorded:
    """Record what happened to each finding decided on, all in one call.

    Args:
        review_dir: the review run's directory
        decisions: one object per finding: fingerprint, persona, label, outcome (fixed, rejected, deferred or skipped)
            and a one-line reason; optionally memory_id (recalled units relied on), and for a score move confidence,
            confidence_from, validation (the read that settled it) and probe
    """
    done = Recorded([])
    scores = scored(review_dir)
    for given in decisions:
        decision = given.copy()
        # The score repeated with nothing to move from is no move: agents send it with every decision.
        if "confidence_from" not in decision and "confidence" in decision and decision["confidence"] == scores.get(decision.get("fingerprint", "")):
            del decision["confidence"]
        try:
            records.append_outcome(records.Outcome(review_dir, **decision))
        except (OSError, TypeError, ValueError) as error:
            message = f"{decision.get('fingerprint', '?')}: {error}; already recorded: {', '.join(done.recorded) or 'none'}"
            raise ToolError("review", message, "outcome", "send that decision and the ones after it again", 2) from error
        done.recorded.append(decision["fingerprint"])
    return done
