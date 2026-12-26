"""Persisting a review: `persist_review` writes the report `review_finish` rendered with its generated sections, the
task's REVIEW file and the deferred records, after the persona and layer gates.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypedDict

from crew.core.memory.memory_paths import memory_root
from crew.core.review import review_pr_plan as comments
from crew.core.review import review_records as records
from crew.core.review.assemble_inputs import read_config
from crew.core.review.review_coverage import assessment_fingerprint, check_assessments, check_personas_present, requested_changes, requesting, strict_gates
from crew.core.review.review_findings import check_strict
from crew.core.review.review_models import Finding
from crew.core.review.review_provenance import check as check_provenance
from crew.core.review.review_records import append_run
from crew.core.review.review_render import ASSESSMENT_HEADING, assessment_section, capped, footer, headline, with_banner, with_reviewers
from crew.core.review.review_status import REVIEW_FILE, verdict_word
from crew.core.review.review_vocabulary import CODE_MODES, EMITTED, FULL_ASK, LENSES, OVER_CAP, AssessmentWord, Label, Mode, Outcome, Verdict, verdict
from crew.core.review.review_workspace import MANIFEST_FILE, read_run
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write
from crew.lib.git import GitError, rev_parse
from crew.lib.markdown import Section, render_document
from crew.lib.runtime import RuntimePaths

NO_REPLY = "no reply yet"  # a lens with no saved reply: shown, never written to `.unanswered`
HANDOFFS_HEADING = "### Handoffs"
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
    handoffs: tuple[str, ...] = ()  # the lenses' handoffs (`reply_notes`), the `### Handoffs` section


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
    """The repository directory the review directory belongs to; ValueError for a run persist cannot write."""
    if request.review_dir.resolve().parent.parent != RuntimePaths.default().reviews.resolve():
        raise ValueError(f"--review-dir must be {RuntimePaths.default().reviews}/<repo>/<timestamp>, got {request.review_dir}")
    if request.mode in (Mode.SELF, Mode.CHANGES) and request.findings is None:
        raise ValueError(f"--mode {request.mode} requires --findings: the report and probe gates read it")
    if request.mode == Mode.PR and not request.head.strip():
        raise ValueError("--mode pr requires --head with the reviewed GitHub SHA")
    return request.review_dir.parent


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
        light = config.light
    except ValueError:  # no run config: nothing says the light tier ran
        light = ""
    lines += [f"- light tier: one lens ran ({light.removeprefix('light: ')}); {FULL_ASK}"] if light else []
    lines.append(f"- lenses run: {', '.join(completed) or 'none'}")
    lines += [unanswered_line(lens, reason) for lens, reason in reasons.items()]
    for lens in (lens for lens in LENSES if lens not in selected):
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


def one_line(text: str) -> str:
    """`text` as one line of a report list item: its whitespace, newlines included, collapsed to single spaces."""
    return " ".join(text.split())


def reply_notes(review_dir: Path, completed: list[str], dispatched: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What each answered lens's block says beside its findings: `### Reviewers` lines for the files it read beyond
    its package (the lenses that read none on one line) and its code-search note, and one `### Handoffs` line per
    handoff, saying whether the lens named answered, was `dispatched` with no reply, or is not in this run. Every
    reply text is one line, so none can open a heading or a `Verdict:` line of its own."""
    from crew.core.replies import ReplyError, parse

    said: list[str] = []
    handed: list[str] = []
    none: list[str] = []
    for lens in (name for name in completed if name in LENSES):
        reply = review_dir / f"{lens}.out.md"
        try:
            found = parse(reply.read_text(encoding="utf-8"), lens)
        except (OSError, ReplyError):
            continue  # an unanswered lens is reported by `reviewer_lines`
        if found.read_beyond:
            said.append(f"- {lens} read beyond the package: {', '.join(one_line(path) for path in found.read_beyond)}")
        elif found.read_beyond is not None:
            none.append(lens)
        if note := one_line(found.code_search_note):
            said.append(f"- {lens} code search: {note}")
        for handoff in found.handoffs:
            ran = "in this run" if handoff.lens in completed else "no reply" if handoff.lens in dispatched else "not in this run; a finding above"
            where = one_line(handoff.file).replace("`", "'")
            handed.append(f"- {lens} → {handoff.lens} ({ran}): `{where}:{handoff.line}` {one_line(handoff.clause)}")
    said += [f"- read nothing beyond the package: {', '.join(none)}"] if none else []
    return tuple(said), tuple(handed)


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
    coverage_gap = strict_gates(request.review_dir, request.personas, findings)
    check_strict(emitted)
    generated = [
        Section(HANDOFFS_HEADING, "\n".join(request.handoffs) + "\n" if request.handoffs else ""),
        Section("", assessment_section(assessments)),
        Section("", trail.section),
        Section("### Coverage", f"- {coverage_gap}\n" if coverage_gap else ""),
        Section("", footer(word, head)),
    ]
    body = with_banner(body, trail.degraded) if trail.degraded else body
    if lead := headline(word, findings):
        banner, gap, rest = body.partition("\n\n") if body.startswith("Degraded:") else ("", "", body)
        body = f"{banner}{gap}{lead}\n\n{rest}"
    tidy = [Section(part.heading, part.body.strip("\n") + "\n" if part.body.strip() else "") for part in generated]
    report = body.rstrip("\n") + "\n" + render_document(tidy, "\n")
    rows = [f for f in findings if f.disposition in records.RECORDED_DISPOSITIONS]
    run_report = request.review_dir / REVIEW_FILE
    atomic_write(run_report, report)
    task_report = owner / (REVIEW_FILE if request.mode in CODE_MODES else f"REVIEW.{request.mode}.md")
    atomic_write(task_report, report)
    counts = records.append(owner, rows) if rows else {}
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
    )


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
