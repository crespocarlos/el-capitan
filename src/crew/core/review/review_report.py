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
from crew.core.review.assemble_inputs import read_config
from crew.core.review.review_coverage import assessment_fingerprint, check_assessments, check_personas_present, requested_changes, requesting, strict_gates
from crew.core.review.review_findings import check_strict
from crew.core.review.review_models import Finding
from crew.core.review.review_records import append_run
from crew.core.review.review_render import ASSESSMENT_HEADING, assessment_section, capped, footer, with_banner, with_reviewers
from crew.core.review.review_render import check as check_provenance
from crew.core.review.review_vocabulary import (
    CODE_MODES,
    EMITTED,
    METRIC_MODES,
    OVER_CAP,
    AssessmentWord,
    Label,
    Lens,
    Mode,
    Outcome,
    Verdict,
    full_command,
    verdict,
)
from crew.core.review.review_workspace import MANIFEST_FILE, REVIEWS, read_run, record_task_review
from crew.core.task.task_next import review_answer
from crew.core.task.task_status import REVIEW_FILE, recorded_review_dir, verdict_word
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write
from crew.lib.git import GitError, rev_parse
from crew.lib.markdown import Section, render_document

NO_REPLY = "no reply yet"  # a lens with no saved reply: shown, never written to `.unanswered`
COUNTS = ("raised", "emitted", "cut", "deferred", "refuted", "refused")
NOT_EMITTED = {"cut": "cut past the review's cap", "deferred": "deferred as pre-existing", "refuted": "refuted by the probe", "refused": "dropped as refused"}


@dataclass
class Persist:
    """What to persist: the rendered body, the findings (`None`: a spec or idea review with none), and the run."""

    review_dir: Path
    body: str
    findings: list[Finding] | None
    mode: Mode = Mode.SELF
    files: list[str] = field(default_factory=list)
    personas: list[str] = field(default_factory=list)
    head: str = ""
    root: str = ""  # the reviewed checkout, where a non-PR head must be a commit
    reviewers: tuple[str, ...] = ()  # `review_finish`'s `### Reviewers` lines (`reviewer_lines`)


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
    next: str = ""  # the footer's next step (`task_next.review_answer`)
    warning: str = ""  # why there is no next step; the review is persisted all the same


def owner_of(request: Persist) -> Path:
    """The task directory the review directory belongs to; ValueError for a run persist cannot write."""
    in_task = request.review_dir.parent.name == "review"
    if not in_task and request.review_dir.resolve().parent.parent != (Path.home() / REVIEWS).resolve():
        raise ValueError(f"--review-dir must be <task>/review/<timestamp> or ~/{REVIEWS}/<repo>/<timestamp>, got {request.review_dir}")
    owner = request.review_dir.parent.parent if in_task else request.review_dir.parent
    if request.mode in (Mode.SELF, Mode.CHANGES) and request.findings is None:
        raise ValueError(f"--mode {request.mode} requires --findings: the report and probe gates read it")
    if request.mode == Mode.PR and not request.head.strip():
        raise ValueError("--mode pr requires --head with the reviewed GitHub SHA")
    if request.mode == Mode.PR and (owner / "SPEC.md").is_file():
        raise ValueError(f"PR reviews must persist outside task state; use ~/{REVIEWS}/<repo>/<timestamp>")
    return owner


def reviewed_head(head: str, mode: str, root: str) -> str:
    """The reviewed commit, checked as a commit of the checkout `root` outside PR mode (a PR head is never fetched);
    "" for none."""
    head = head.strip()
    if head and not re.fullmatch(r"[0-9a-f]{7,40}", head):
        raise ValueError(f"--head must be a commit SHA, got {head!r}")
    if head and mode != Mode.PR:
        if not root:
            raise ValueError("the review records no checkout to check --head in; pass the reviewed checkout")
        try:
            rev_parse(Path(root), f"{head}^{{commit}}")
        except GitError:
            raise ValueError(f"--head {head} is not a commit in {root}") from None
    return head


def coverage(found: list[dict], lenses: list[str]) -> dict[str, dict[str, int]]:
    """Per lens, after the caps and before consolidation merges any: the findings it raised, emitted, `cut` past the
    caps, deferred as pre-existing, refuted by the probe and dropped as `refused`; raised is the sum of the rest."""
    counts: dict[str, dict[str, int]] = {lens: dict.fromkeys(COUNTS, 0) for lens in lenses}
    for finding in found:
        count = counts.setdefault(finding["persona"], dict.fromkeys(COUNTS, 0))
        count["raised"] += 1
        count["emitted"] += finding["disposition"] in EMITTED
        count["cut"] += finding.get("reason") == OVER_CAP
        count["deferred"] += finding["disposition"] == "defer"
        count["refuted"] += finding.get("probe") == "refuted"
        count["refused"] += finding["disposition"] == "dropped" and str(finding.get("reason", "")).startswith("refused:")
    return counts


def unanswered_line(lens: str, reason: str) -> str:
    """The line for a lens with no valid reply: its reason, and for a refused reply the resume that fixes it."""
    return f"- unanswered: {lens} ({reason})" + ("" if reason == NO_REPLY else f"; resume {lens} with these violations")


def reviewer_lines(review_dir: Path, selected: list[str], reasons: dict[str, str], found: list[dict]) -> tuple[str, ...]:
    """The `### Reviewers` lines `review_finish` owns: prepare's summary, the lenses run, unanswered (`reasons`: each
    lens's violations) and skipped (each with its reason), why guidance or a needed PR-head probe was withheld, and each
    lens's findings not emitted, every count in words."""
    run = read_run(review_dir)
    completed = [lens for lens in selected if lens not in reasons]
    try:
        manifest = json.loads((review_dir / MANIFEST_FILE).read_text(encoding="utf-8")).get("personas") or {}
    except (OSError, ValueError):
        manifest = {}
    skips = {item["persona"]: item["reason"] for item in manifest.get("skipped") or []}
    recommended = run.get("recommended") or {}
    lines = [f"- {run['summary']}"] if run.get("summary") else []
    try:
        config = read_config(review_dir)
        light, mode = config.light, config.mode_kind
    except ValueError:  # no run config: nothing says the light tier ran
        light, mode = "", ""
    lines += [f"- light tier: one lens ran ({light.removeprefix('light: ')}); `{full_command(mode)}` runs every lens"] if light else []
    lines.append(f"- lenses run: {', '.join(completed) or 'none'}")
    lines += [unanswered_line(lens, reason) for lens, reason in reasons.items()]
    for lens in (lens for lens in Lens if lens not in selected):
        why = skips.get(lens) or (f"recommended ({recommended[lens]}) but not dispatched" if lens in recommended else "not recommended for this change")
        lines.append(f"- skipped: {lens} ({why})")
    lines += [f"- guidance withheld: {run['guidance_withheld']}"] if run.get("guidance_withheld") else []
    withheld = run.get("probe_withheld")
    lines += [f"- not probed: {withheld}"] if withheld and any(finding.get("reason") == withheld for finding in found) else []
    for lens, count in coverage(found, completed).items():
        unsaid = [f"{count[key]} {words}" for key, words in NOT_EMITTED.items() if count[key]]
        if unsaid:
            lines.append(f"- {lens}: {count['raised']} raised, {count['emitted']} emitted, {', '.join(unsaid)}")
    return tuple(lines)


def assessed_verdict(assessments: dict, word: Verdict | Literal[""]) -> tuple[Verdict | Literal[""], tuple[str, ...]]:
    """The verdict the lenses' assessments allow, with its `### Reviewers` line: any lens requesting changes holds it
    at BLOCK, whatever relabelling left of the findings; a BLOCK some lens approved and none asked to change is said."""
    assessed, below = assessments.get("assessed") or {}, f"({ASSESSMENT_HEADING.lstrip('# ')}, below)"
    asking = requesting(assessments)
    if asking and word != Verdict.BLOCK:
        was = f", not {word}" if word else ""
        return Verdict.BLOCK, (f"- the verdict is BLOCK{was}: {', '.join(asking)} requested changes {below}",)
    if word == Verdict.BLOCK and not asking and any(said == AssessmentWord.APPROVE for said, _ in assessed.values()):
        return word, (f"- the verdict {word} and the lenses' assessments disagree: weigh both {below}",)
    return word, ()


def persist_review(request: Persist) -> Persisted:
    """Write the report with its generated sections, the task's REVIEW file, the deferred records and the run's end."""
    request.review_dir = request.review_dir.resolve()
    owner, findings = owner_of(request), request.findings or []
    emitted = [f for f in findings if f.is_emitted()]
    check_personas_present(request.review_dir, request.personas)
    trail = check_provenance(request.review_dir, request.personas)
    assessments = check_assessments(request.review_dir, request.personas)
    word = capped(verdict(findings), bool(trail.degraded)) if request.findings is not None else ""
    if word and word != Verdict.BLOCK and assessments["unavailable"]:  # a lens that never answered cannot pass the change
        word = Verdict.INCOMPLETE
    word, said = assessed_verdict(assessments, word)
    body = with_reviewers(request.body, (*request.reviewers, *trail.reviewers, *said))
    head = reviewed_head(request.head, request.mode, request.root)
    coverage_section, coverage_gap = strict_gates(request.review_dir, request.mode, request.personas, owner, findings)
    check_strict(emitted)
    try:  # a gap in the table must not lose a finished review
        step, warning = review_answer(request.review_dir, request.mode, word).next, ""
    except (OSError, ValueError, ToolError) as error:
        step, warning = "", f"no next step: {error}"
    generated = [
        Section("", assessment_section(assessments)),
        Section("", trail.section),
        Section("", coverage_section),
        Section("### Coverage", f"- {coverage_gap}\n" if coverage_gap else ""),
        Section("### Files reviewed", "".join(f"- `{name}`\n" for name in request.files)),
        Section("", footer(word, head, step or warning)),
    ]
    body = with_banner(body, trail.degraded) if trail.degraded else body
    tidy = [Section(part.heading, part.body.strip("\n") + "\n" if part.body.strip() else "") for part in generated]
    report = body.rstrip("\n") + "\n" + render_document(tidy, "\n")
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
        request.mode == Mode.PR and not drafted,
        step,
        warning,
    )


@dataclass
class Reviewed:
    """A review run: its findings (fingerprint, persona, label, confidence, title, anchor) and its recorded outcomes."""

    review_dir: str
    findings: list[dict]
    outcomes: dict


def review_outcomes(review_dir: str = "", task_dir: str = "", acted: list[str] | None = None) -> Reviewed:
    """A review's findings with their fingerprints and its recorded outcomes; refuses while an acted finding has none.
    At BLOCK, each lens requesting changes is listed too, as an `assessment:<lens>` entry to decide.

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
