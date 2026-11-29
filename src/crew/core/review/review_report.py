"""Persisting a review: `persist_review` writes the report `review_finish` rendered with its generated sections, the
task's REVIEW file and the deferred records, after the persona and layer gates.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from crew.core.review import review_pr_plan as comments
from crew.core.review import review_records as records
from crew.core.review.review_coverage import check_assessments, check_personas_present, strict_gates
from crew.core.review.review_findings import check_strict
from crew.core.review.review_models import Finding
from crew.core.review.review_render import assessment_section, capped, footer, with_banner, with_reviewers
from crew.core.review.review_render import check as check_provenance
from crew.core.review.review_vocabulary import CODE_MODES, METRIC_MODES, Label, Mode, Outcome, Verdict, verdict
from crew.core.review.review_workspace import REVIEWS, record_task_review
from crew.core.task.task_status import REVIEW_FILE, recorded_review_dir
from crew.lib.errors import ToolError
from crew.lib.files import atomic_write
from crew.lib.git import GitError, rev_parse
from crew.lib.markdown import Section, render
from crew.lib.runs import append_run


@dataclass
class Persist:
    """What to persist: the rendered body, the findings (`None`: a spec or idea review with none), and the run."""

    review_dir: Path
    body: str
    findings: list[Finding] | None
    mode: Mode = "self"
    files: list[str] = field(default_factory=list)
    personas: list[str] = field(default_factory=list)
    head: str = ""
    next: str = ""
    lenient: bool = False
    root: str = ""  # the reviewed checkout, where a non-PR head must be a commit


@dataclass
class Persisted:
    """The task's REVIEW file, its verdict, the deferred and dropped counts, the lines appended, and the PR comments."""

    review: str
    verdict: Verdict | Literal[""]
    deferred: int
    dropped: int
    appended: int
    degraded: str = ""
    comments: str = ""
    comments_missing: bool = False


def owner_of(request: Persist) -> Path:
    """The task directory the review directory belongs to; ValueError for a run persist cannot write."""
    in_task = request.review_dir.parent.name == "review"
    if not in_task and request.review_dir.resolve().parent.parent != (Path.home() / REVIEWS).resolve():
        raise ValueError(f"--review-dir must be <task>/review/<timestamp> or ~/{REVIEWS}/<repo>/<timestamp>, got {request.review_dir}")
    owner = request.review_dir.parent.parent if in_task else request.review_dir.parent
    if request.mode in ("self", "changes") and request.findings is None:
        raise ValueError(f"--mode {request.mode} requires --findings: the report and probe gates read it")
    if request.mode == "pr" and not request.head.strip():
        raise ValueError("--mode pr requires --head with the reviewed GitHub SHA")
    if request.mode == "pr" and (owner / "SPEC.md").is_file():
        raise ValueError(f"PR reviews must persist outside task state; use ~/{REVIEWS}/<repo>/<timestamp>")
    return owner


def reviewed_head(head: str, mode: str, root: str) -> str:
    """The reviewed commit, checked as a commit of the checkout `root` outside PR mode (a PR head is never fetched);
    "" for none."""
    head = head.strip()
    if head and not re.fullmatch(r"[0-9a-f]{7,40}", head):
        raise ValueError(f"--head must be a commit SHA, got {head!r}")
    if head and mode != "pr":
        if not root:
            raise ValueError("the review records no checkout to check --head in; pass the reviewed checkout")
        try:
            rev_parse(Path(root), f"{head}^{{commit}}")
        except GitError:
            raise ValueError(f"--head {head} is not a commit in {root}") from None
    return head


def persist_review(request: Persist) -> Persisted:
    """Write the report with its generated sections, the task's REVIEW file, the deferred records and the run's end."""
    request.review_dir = request.review_dir.resolve()
    owner, findings = owner_of(request), request.findings or []
    emitted = [f for f in findings if f.is_emitted()]
    check_personas_present(request.review_dir, request.personas)
    trail = check_provenance(request.review_dir, request.personas)
    assessments = check_assessments(request.review_dir, request.personas)
    word = capped(verdict(findings), bool(trail.degraded)) if request.findings is not None else ""
    if word and word != "BLOCK" and assessments["unavailable"]:  # a lens that never answered cannot pass the change
        word = "INCOMPLETE"
    body = with_reviewers(request.body, trail.reviewers)
    head = reviewed_head(request.head, request.mode, request.root)
    coverage_section = coverage_gap = ""
    if not request.lenient:
        coverage_section, coverage_gap = strict_gates(request.review_dir, request.mode, request.personas, owner, findings)
        check_strict(emitted)
    generated = [
        Section("", assessment_section(assessments)),
        Section("", trail.section),
        Section("", coverage_section),
        Section("### Coverage", f"- {coverage_gap}\n" if coverage_gap else ""),
        Section("### Files reviewed", "".join(f"- `{name}`\n" for name in request.files)),
        Section("", footer(word, head, request.mode, request.next)),
    ]
    body = with_banner(body, trail.degraded) if trail.degraded else body
    tidy = [Section(part.heading, part.body.strip("\n") + "\n" if part.body.strip() else "") for part in generated]
    report = body.rstrip("\n") + "\n" + render(tidy, separator="\n")
    rows = [f for f in findings if f.disposition in records.RECORDED_DISPOSITIONS]
    run_report = request.review_dir / REVIEW_FILE
    atomic_write(run_report, report)
    task_report = owner / (REVIEW_FILE if request.mode in CODE_MODES else f"REVIEW.{request.mode}.md")
    atomic_write(task_report, report)
    record_task_review(str(owner), request.review_dir)
    counts = records.append(owner, rows) if rows else {}
    records.record_cost(owner if request.mode in METRIC_MODES else None, request.review_dir, (request.review_dir / "layers.json").is_file())
    drafted = comments.write_for_mode(request.review_dir, findings, request.mode, request.head)
    append_run(str(request.review_dir), "end", outcome=word or "done", report=str(run_report))
    return Persisted(
        str(task_report),
        word,
        sum(1 for f in rows if f.disposition == "defer"),
        sum(1 for f in rows if f.disposition == "dropped"),
        counts.get("DEFERRED.md", 0) + counts.get("DROPPED.md", 0),
        trail.degraded,
        str(drafted or ""),
        request.mode == "pr" and not drafted,
    )


@dataclass
class Reviewed:
    """A review run: its findings (fingerprint, persona, label, confidence, title, anchor) and its recorded outcomes."""

    review_dir: str
    findings: list[dict]
    outcomes: dict


def review_outcomes(review_dir: str = "", task_dir: str = "", acted: list[str] | None = None) -> Reviewed:
    """A review's findings with their fingerprints and its recorded outcomes; refuses while an acted finding has none.

    Args:
        review_dir: the review run's directory (default: the one the task's run.json records)
        task_dir: the task whose recorded review to read
        acted: the fingerprints this run applied, adapted or rejected; each needs a recorded outcome
    """
    found = Path(review_dir).resolve() if review_dir else recorded_review_dir(Path(task_dir)) if task_dir else None
    if found is None or not (found / "consolidation.json").is_file():
        raise ToolError("review", f"no finished review in {review_dir or task_dir or 'the arguments'}", "review_dir", "run crew review first", 2)
    items = json.loads((found / "consolidation.json").read_text(encoding="utf-8")).get("findings", [])
    keys = ("fingerprint", "persona", "label", "confidence", "title", "file", "line")
    findings = [{key: item.get(key) for key in keys if item.get(key) not in (None, "", [])} for item in items if isinstance(item, dict)]
    missing = records.missing(found, acted or [])
    if missing:
        raise ToolError("refused", f"no recorded outcome for: {', '.join(missing)}", "outcomes", "record each with review-record-outcome")
    return Reviewed(str(found), findings, records.summary(found))


def review_record_outcome(
    review_dir: Path,
    fingerprint: str,
    persona: str,
    label: Label,
    outcome: Outcome,
    reason: str,
    memory_id: list[str] | None = None,
    confidence: int | None = None,
    confidence_from: int | None = None,
    validation: str = "",
    probe: Literal["", "confirmed", "refuted", "inconclusive"] = "",
) -> records.Outcome:
    """Record what happened to one finding (fixed, rejected, deferred, skipped), with the score it was decided under.

    Args:
        review_dir: the review run's directory
        label: blocking, attention, concern, needs more info or nit
        outcome: fixed, rejected, deferred or skipped
        confidence: the score this decision was made under, after any raise
        confidence_from: the score it arrived with, when this decision raised it
        validation: the read or probe that settled a score move; required for one
        probe: confirmed, refuted or inconclusive: the probe outcome behind a lowered score
    """
    found = records.Outcome(review_dir, fingerprint, persona, label, outcome, reason, memory_id or [], confidence, confidence_from)
    found.validation, found.probe = validation or None, probe or None
    try:
        records.append_outcome(found)
    except (OSError, ValueError) as error:
        raise ToolError("review", str(error), "outcome", exit=2) from error
    return found
