"""The review's sequence in code: `review-dispatch` writes the layer map from `layers.reply.md`, then writes, checks and
returns each persona's prompt; `review-finish` keeps each valid `crew-reply` block's findings (no block: `.unanswered`,
named in the report; none at all: refused), probes once what a read could not settle (self and changes, never a nit or
a concern: confirmed raises, refuted drops, else `[needs more info]`), sets dispositions from the label and the caps
(a blocking finding is never cut), then consolidates, normalizes, renders, persists and records the verdict.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, get_args

from crew.core.replies import Probe, ReplyError, parse
from crew.core.review.assemble_build import assemble
from crew.core.review.assemble_inputs import read_config
from crew.core.review.review_consolidate import draft, render_report
from crew.core.review.review_findings import check_findings, normalize_findings, read_findings
from crew.core.review.review_layers import write_map
from crew.core.review.review_models import to_finding
from crew.core.review.review_report import Persist, persist_review
from crew.core.review.review_vocabulary import ACTED_CONFIDENCE, DISPOSITION, EMITTED, MAX_FINDINGS, MAX_NITS, Mode, Verdict
from crew.core.task.task_progress import append_metric
from crew.lib.errors import ToolError
from crew.lib.files import atomic_write
from crew.lib.git import GitError, rev_parse
from crew.lib.reply_marker import write_expect

PROBE_STRENGTH = 4  # a confirmed probe is a measurement: `strong`
INLINE_MAX = 120_000  # above this a package goes by path: an inline send that large predictably truncates
UNPROBED = ("nit", "concern")  # a polish or a judgement call: no command settles either


@dataclass
class Prompt:
    """One persona's dispatch: the agent to run and the whole prompt to send it, its marker line first."""

    persona: str
    agent: str
    delivery: Literal["inline", "path"]
    prompt: str


@dataclass
class Dispatched:
    """The prompts to send, one per selected persona, and the size, skip and slice lines."""

    prompts: list[Prompt]
    sizes: list[str]


def run_mode(review_dir: Path) -> Mode:
    """The mode `prepare` recorded in `run.json` (`self` for a directory made without it or with another word)."""
    path = review_dir / "run.json"
    mode = json.loads(path.read_text(encoding="utf-8")).get("mode") if path.is_file() else None
    return next((known for known in get_args(Mode) if known == mode), "self")


def dispatch_prompt(review_dir: Path, persona: str, content: str) -> Prompt:
    """The marker (a fresh nonce in `<persona>.expect`, which the capture hook checks), then the package inline, or
    past `INLINE_MAX` the path to read it from."""
    marker, size = write_expect(review_dir, persona), len(content.encode())
    if size <= INLINE_MAX:
        return Prompt(persona, f"reviewer-{persona}", "inline", f"{marker}\n\n{content}")
    return Prompt(persona, f"reviewer-{persona}", "path", f"{marker}\n\nYour package is {review_dir / f'{persona}.in.md'} ({size} bytes): read it whole first.")


def review_dispatch(review_dir: Path) -> Dispatched:
    """Assemble one reviewer package per persona, check them, and return the prompt to send each selected persona.

    Args:
        review_dir: the review run's directory (`<task>/review/<timestamp>`)
    """
    from crew.core.review.review_coverage import package_problems

    review_dir = review_dir.resolve()
    try:
        config = read_config(review_dir)
    except ValueError as error:
        raise ToolError("review", str(error), "assemble", exit=2) from error
    try:
        write_map(review_dir)
    except ValueError as error:
        raise ToolError("review", str(error), "layers", "re-dispatch layers once with this error; if it fails again, delete layers.reply.md") from error
    assembled, lines = assemble(review_dir, config)
    selected = config.selected or [persona for persona, _, _ in assembled]
    problems = package_problems(review_dir, selected, run_mode(review_dir))
    if problems:
        raise ToolError("review", "; ".join(problems), "check-packages", "fix assemble.json and dispatch again")
    return Dispatched([dispatch_prompt(review_dir, persona, content) for persona, content, _ in assembled if persona in selected], lines)


@dataclass
class Finished:
    """`probe`: send `prompt` to reviewer-probe, then finish again; `done`: the persisted report, its text included."""

    status: Literal["probe", "done"]
    prompt: str = ""
    report: str = ""
    review: str = ""
    verdict: Verdict | Literal[""] = ""
    comments: str = ""
    unanswered: list[str] = field(default_factory=list)


def candidates(review_dir: Path, personas: list[str]) -> tuple[list[dict], list[str]]:
    """Every finding of every valid reply, as a candidate record, and the personas whose reply has no valid block."""
    found, unanswered = [], []
    for persona in personas:
        try:
            reply = parse((review_dir / f"{persona}.out.md").read_text(encoding="utf-8"), persona)
        except (OSError, ReplyError) as error:
            atomic_write(review_dir / f"{persona}.unanswered", f"{error}\n")
            unanswered.append(persona)
            continue
        for finding in getattr(reply, "findings", []):  # an explorer's sections are context, never findings
            record = {key: value for key, value in asdict(finding).items() if value not in ("", [], None) and key != "preexisting"}
            disposition = "defer" if finding.preexisting else DISPOSITION[finding.label]
            if "@" in finding.evidence:  # read at a PR head: the record keeps the lines, so it re-reads offline
                record["excerpt"] = head_lines(review_dir, finding.file, finding.line)
            found.append({**record, "persona": persona, "disposition": disposition})
    return found, unanswered


def head_lines(review_dir: Path, path: str, line: int) -> str:
    """Lines `line - 1` to `line + 1` of `path` as prepare fetched it at the PR head (`head/files`)."""
    source = review_dir / "head" / "files" / path
    lines = source.read_text(encoding="utf-8").splitlines() if source.is_file() else []
    return "\n".join(lines[max(line - 2, 0) : line + 1])


def probe_prompt(review_dir: Path, unsettled: list[dict]) -> str:
    """The marker, then each claim a read could not settle, numbered from 1, for reviewer-probe."""
    fields = ("title", "file", "line", "comment", "validation")
    claims = json.dumps([{"claim": number, **{key: f.get(key) for key in fields}} for number, f in enumerate(unsettled, 1)], indent=2)
    return f"{write_expect(review_dir, 'probe')}\n\nProbe each claim below and reply as reviewer-probe.md says.\n\n```json\n{claims}\n```\n"


def settle(unsettled: list[dict], probe: Probe | None, skipped: str) -> None:
    """Apply the probe's outcome to each claim by its number; a claim it did not settle is `[needs more info]`."""
    results = {result.claim: result for result in probe.results} if probe else {}
    for number, finding in enumerate(unsettled, 1):
        result = results.get(number)
        if result and result.outcome in ("confirmed", "refuted"):
            finding.update(probe=result.outcome, validation=f"probe: `{result.command}` printed {result.observed}")
        if result and result.outcome == "confirmed":
            finding.update(confidence_from=finding["confidence"], confidence=PROBE_STRENGTH)
        elif result and result.outcome == "refuted":
            finding.update(disposition="dropped", reason="refuted by the probe")
        else:
            finding.update(label="needs more info", disposition="decide", reason=skipped or "the probe did not settle it")


def cap(found: list[dict]) -> None:
    """Drop a finding its own record refuses, then cut past the caps, worst first."""
    for index, finding in enumerate(found, 1):
        try:
            check_findings([to_finding(finding, index)])
        except ValueError as error:
            finding.update(disposition="dropped", reason=str(error))
    emitted = sorted((f for f in found if f["disposition"] in EMITTED), key=lambda f: -f["confidence"])
    blocking = sum(f["label"] == "blocking" for f in emitted)  # never cut: the budget of the rest shrinks instead
    severe = [f for f in emitted if f["label"] not in ("nit", "blocking")]
    for finding in severe[max(MAX_FINDINGS - blocking, 0) :] + [f for f in emitted if f["label"] == "nit"][MAX_NITS:]:
        finding.update(disposition="dropped", reason="past the review's cap")


def reviewed_head(review_dir: Path, mode: str, head: str) -> str:
    if head or mode == "pr":
        return head or json.loads((review_dir / "head" / "index.json").read_text(encoding="utf-8"))["head"]
    try:
        return rev_parse(None, "HEAD")
    except GitError:
        return ""


def review_finish(review_dir: Path, head: str = "", probe_skipped: str = "") -> Finished:
    """Collect and validate every persona's reply, probe what a read could not settle, then persist the review.

    Args:
        review_dir: the review run's directory
        head: the reviewed commit (default: the PR head prepare fetched, else HEAD)
        probe_skipped: why the probe cannot run here (no-runtime, no-network or external-service, with the detail)
    """
    review_dir = review_dir.resolve()
    try:
        mode = run_mode(review_dir)
        personas = read_config(review_dir).selected
        found, unanswered = candidates(review_dir, personas)
        if personas and len(unanswered) == len(personas):
            raise ToolError("review", f"no persona answered with a valid crew-reply block: {', '.join(unanswered)}", "finish", "resume each persona once")
        unsettled = [f for f in found if f["confidence"] < ACTED_CONFIDENCE and f["label"] not in UNPROBED]
        reply, probe = review_dir / "probe.out.md", None
        if unsettled and mode in ("self", "changes") and not probe_skipped:
            if not reply.is_file():
                return Finished("probe", prompt=probe_prompt(review_dir, unsettled), unanswered=unanswered)
            try:
                probe = parse(reply.read_text(encoding="utf-8"), "probe")
            except ReplyError as error:
                atomic_write(review_dir / "probe.unanswered", f"{error}\n")
                probe_skipped = f"probe reply invalid: {error}"
        settle(unsettled, probe, probe_skipped)
        cap(found)
        atomic_write(review_dir / "raw-candidates.json", json.dumps(found, indent=2) + "\n")
        draft(review_dir)
        paths = review_dir / "paths.txt"
        files = paths.read_text(encoding="utf-8").split() if paths.is_file() else []
        hunks = review_dir / "hunks.json"
        sha = reviewed_head(review_dir, mode, head)
        normalized = normalize_findings(read_findings(review_dir / "candidates.json"), files, hunks if hunks.is_file() else None, head=sha)
        atomic_write(review_dir / "consolidation.json", json.dumps(normalized.to_json(), indent=2, sort_keys=True) + "\n")
        report = Path(render_report(review_dir, mode).path).read_text(encoding="utf-8")
        written = persist_review(Persist(review_dir, report, normalized.findings, mode, files, personas, sha))
    except (OSError, ValueError, KeyError) as error:
        raise ToolError("review", str(error), "finish", "fix the named reply or artifact and finish again") from error
    review, owner = Path(written.review), review_dir.parent.parent
    if mode in ("self", "changes") and (owner / "SPEC.md").is_file():  # the pipeline's record of the review's outcome
        append_metric(owner, f"review verdict={written.verdict.lower()}")
    report = review.read_text(encoding="utf-8")
    return Finished("done", report=report, review=str(review), verdict=written.verdict, comments=written.comments, unanswered=unanswered)
