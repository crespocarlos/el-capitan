"""The review's sequence in code: `review-dispatch` writes the layer map from `layers.out.md`, then writes, checks and
returns each persona's prompt; `review-finish` keeps each valid `elcap-reply` block's findings (no block: `.unanswered`,
named in the report; none at all: refused), keeps each anchor a file line (`check_anchors`), probes once what a read
could not settle (self, changes, the owner's own PR branch; never a nit or a concern: confirmed raises, refuted drops, else `[needs more info]`),
mends a refused record and keeps it (as `[needs more info]` when only its label is refused) or lists it, cuts past the
caps by label then score (never a blocking, core or attack attention finding; cut ones listed),
consolidates, normalizes, renders, persists, records the verdict.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, TypedDict

from core.replies import Handoff, Probe, ReplyError, parse, write_expect
from core.review.assemble_build import assemble
from core.review.assemble_inputs import RunConfig, check_inputs, read_config
from core.review.review_capture import no_reply, write_unanswered
from core.review.review_consolidate import (
    PACKAGE,
    check_anchors,
    draft,
    group_repeats,
    kept_excerpt,
    mend_hunk_refs,
    name_places,
    pasted_holds,
    rank,
    read_hunks,
)
from core.review.review_context import head_file
from core.review.review_entries import ReviewedSource, add_run_record, render_report
from core.review.review_findings import check_findings, normalize_findings, read_findings
from core.review.review_models import check_confidence_raise, check_probe_move, to_finding
from core.review.review_parse import parse as parse_diff
from core.review.review_personas import lens_of, worker_for
from core.review.review_records import append_run
from core.review.review_report import NO_REPLY, Persist, persist_review, reply_notes, reviewer_lines, run_lines
from core.review.review_verify import numbered, settle_findings, verify_prompt
from core.review.review_vocabulary import (
    ACTED_CONFIDENCE,
    CODE_MODES,
    DISPOSITION,
    EMITTED,
    EVIDENCE_LOCATION,
    LENSES,
    MAX_FINDINGS,
    MAX_NITS,
    OVER_CAP,
    PROBE,
    QUESTIONS_MAX,
    QUESTIONS_MIN,
    VERIFIER,
    Label,
    Mode,
    Verdict,
    selected,
    uncapped,
)
from core.review.review_workspace import read_run
from lib.cli import ToolError
from lib.files import atomic_write
from lib.git import GitError, rev_parse
from lib.markdown import Section, fence, fill, render_joined

PROBE_STRENGTH = 4  # a confirmed probe is a measurement: `strong`
UNPROBED = (Label.NIT, Label.CONCERN)  # a polish or a judgement call: no command settles either


@dataclass
class Step:
    """A dispatched lens, as the harness's progress panel shows it."""

    id: str
    title: str
    active_form: str


@dataclass
class Dispatched:
    """The prompt to send each agent, verbatim, the size, skip and slice lines, the next call, and each lens's step."""

    prompts: dict[str, str]
    sizes: list[str]
    next: str
    steps: list[Step] = field(default_factory=list)


def run_mode(review_dir: Path) -> Mode:
    """The mode `prepare` recorded: `mode_kind` in `assemble.json`, else `run.json`'s (`self` when neither names one)."""
    try:
        mode = read_config(review_dir).mode_kind
    except ValueError:
        mode = ""
    mode = mode or read_run(review_dir).get("mode")
    return next((known for known in Mode if known == mode), Mode.SELF)


def opening(review_dir: Path, name: str) -> str:
    """The marker: a fresh nonce in `<name>.expect`, which the capture hook checks."""
    return write_expect(review_dir, name)


def dispatch_prompt(review_dir: Path, persona: str, questions: list[str] | None = None) -> str:
    """The prompt a lens is sent: its marker, its package, and its questions first seen before the evidence (the
    package repeats them last, after it)."""
    asked = [text for item in questions or [] if (text := " ".join(str(item).split()))]
    return fill(__name__, "persona-dispatch.md", opening=opening(review_dir, persona), package=review_dir / f"{persona}.in.md", questions=asked)


def prompt_key(name: str) -> str:
    """The key of one reviewer's prompt: its agent, then `#<number>` for a later piece of a split lens."""
    agent = f"reviewer-{lens_of(name)}"
    return agent if lens_of(name) == name else f"{agent}#{name.rsplit('-', 1)[1]}"


def finish_call(review_dir: Path) -> str:
    return f'review_finish(review_dir="{review_dir}")'


def send_to(job: str, review_dir: Path) -> str:
    """The `next` line of a probe or verify step: the prompt goes verbatim to the registry's agent for `job`."""
    return f"send prompt verbatim to {worker_for(job).agent}; once it has returned, {finish_call(review_dir)}"


class Excerpt(TypedDict):
    """A span of a PR-head file every package carries: `path` under `head/files/` or `head/context/`, lines `start` to
    `end`, and why."""

    path: str
    start: int
    end: int
    reason: str


def span_text(lines: list[str], start: int, end: int, shown: set[int]) -> str:
    """Lines `start` to `end`, numbered; each run the diff already shows is named once instead of repeated."""
    out, number = [], start
    while number <= end:
        last = number
        while number in shown and last < end and last + 1 in shown:
            last += 1
        out.append(f"{number}-{last}: [in the diff above]" if last > number else f"{number}: {lines[number - 1]}")
        number = last + 1
    return "\n".join(out)


def shown_lines(review_dir: Path) -> dict[str, set[int]]:
    """Each file's new-side line numbers that `package.diff` prints."""
    path = review_dir / "package.diff"
    found: dict[str, set[int]] = {}
    for hunk in parse_diff(path.read_text(encoding="utf-8"))["hunks"] if path.is_file() else []:
        found.setdefault(hunk["file"], set()).update(row["n"] for row in hunk["lines"] if row.get("t") in {"+", " "})
    return found


def head_excerpts(review_dir: Path, excerpts: list[Excerpt], shown: dict[str, set[int]] | None = None) -> str:
    """The PR-head excerpts, each span numbered and labelled `path:line@headSHA7`, without the lines `shown` says the
    diff prints; `ToolError` naming each excerpt that is not a PR-head file or not within its lines."""
    if not excerpts:
        return ""
    root = review_dir / "head" / "files"
    if not root.is_dir():
        raise ToolError("review", "excerpts are PR mode only: this review has no head/files", "excerpts", hint="dispatch again without excerpts")
    sha = json.loads((review_dir / "head" / "index.json").read_text(encoding="utf-8"))["head"][:7]
    parts, wrong = [], []
    for item in excerpts:
        path, start, end = head_file(review_dir, item["path"]), item["start"], item["end"]
        lines = path.read_text(encoding="utf-8").splitlines() if path else None
        if lines is None or not 1 <= start <= end <= len(lines):
            wrong.append(f"{item['path']}:{start}-{end} is " + ("not a PR-head file" if lines is None else f"outside its {len(lines)} lines"))
            continue
        body = span_text(lines, start, end, (shown or {}).get(item["path"], set()))
        parts.append(Section(f"### `{item['path']}:{start}@{sha}` ({item['reason']})", fence(body) + "\n"))
    if wrong:
        valid = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())[:5]
        raise ToolError(
            "review", "; ".join(wrong) + f"; PR-head files include: {', '.join(valid)}", "excerpts", "pick spans from prepare's head_files and dispatch again"
        )
    return render_joined(parts, "\n")


def take_questions(review_dir: Path, config: RunConfig, questions: dict[str, list[str]], size_gate: str, problems: list[str] | None = None) -> None:
    """Record the lenses asked (the selection), their questions and the size gate in `assemble.json`; `ToolError`
    naming each lens or gate out of rule, with the `problems` the caller already found (the excerpts')."""
    mode = run_mode(review_dir)
    asked: dict[str, list[str]] = {lens: [q.strip() for q in items if q.strip()] for lens, items in sorted(questions.items())}
    wrong = [*(problems or []), *(f"{lens} is not a lens" for lens in asked if lens not in LENSES)]
    base = list(selected(mode, [], False, False))
    required = config.required or base  # a run prepared before `required`: the mode's base lenses
    if config.light and set(asked) - set(required):
        required = base  # a light run asked for another lens is a full review: Adversarial comes with it
    wrong += [f"{lens} is required in {mode} mode; pass its questions" for lens in required if lens not in asked]
    span = f"write {QUESTIONS_MIN} to {QUESTIONS_MAX}"
    wrong += [f"{lens} has {len(qs)} question(s); {span}" for lens, qs in asked.items() if not QUESTIONS_MIN <= len(qs) <= QUESTIONS_MAX]
    if mode in CODE_MODES and bool(size_gate.strip()) == bool(config.size_gate):
        wrong.append("prepare wrote the size gate; pass none" if config.size_gate else "the diff is spine-sized: pass size_gate with the spine strategy")
    if wrong:
        raise ToolError("review", "; ".join(wrong), "questions", "call review_dispatch again with every problem named fixed")
    config.selected, config.questions, config.size_gate = list(asked), asked, config.size_gate or size_gate.strip()
    config.light = config.light if set(asked) <= set(config.required) else ""  # more lenses than the light one: not a light review
    write_config(review_dir, config)


def write_config(review_dir: Path, config: RunConfig) -> None:
    atomic_write(review_dir / "assemble.json", json.dumps(config.to_json(), indent=2) + "\n")


def review_dispatch(review_dir: Path, questions: dict[str, list[str]], size_gate: str = "", excerpts: list[Excerpt] | None = None) -> Dispatched:
    """Assemble one reviewer package per lens asked, check them, and return the prompt to send each.

    Args:
        review_dir: the review run's directory (`<task>/review/<timestamp>`)
        questions: the lenses to dispatch, each with 2 to 5 questions written from the diff and the spec's risks,
            as an object: {"core": ["Does ... hold when ...?", "What breaks if ...?"]}
        size_gate: the spine size-gate line, only when prepare found the diff spine-sized
        excerpts: PR mode: spans of head files (path, start, end, reason) every package carries
    """
    from core.review.review_coverage import package_problems

    review_dir = review_dir.resolve()
    try:
        config = read_config(review_dir)
    except ValueError as error:
        raise ToolError("review", str(error), "assemble", hint="pass the review_dir review_prepare returned, or prepare again", exit=2) from error
    check_inputs(review_dir, config)
    # a spine-sized diff has no size gate and may be sliced per lens, so there every excerpt stays whole
    extra, excerpt_problems = "", []
    try:
        extra = head_excerpts(review_dir, excerpts or [], shown_lines(review_dir) if config.size_gate else None)
    except ToolError as error:  # reported together with the questions' problems, so one retry fixes both
        excerpt_problems = [str(error)]
    take_questions(review_dir, config, questions, size_gate, excerpt_problems)  # raises when `excerpt_problems` is not empty
    assembled, lines = assemble(review_dir, config, extra)
    sent = [name for name, _, _ in assembled]
    config.pieces = [name for name in sent if lens_of(name) != name]
    write_config(review_dir, config)
    problems = package_problems(review_dir, sent, run_mode(review_dir))
    if problems:
        raise ToolError("review", "; ".join(problems), "check-packages", "fix the named package input and dispatch again")
    prompts = {prompt_key(name): dispatch_prompt(review_dir, name, config.questions.get(lens_of(name))) for name in sent}
    to = "its agent (the key up to `#`: one agent takes several)" if config.pieces else "its agent"
    follow = f"send each prompt verbatim to {to}, all in parallel; once every one has returned, {finish_call(review_dir)}"
    append_run(str(review_dir), "steps", steps=sent)
    return Dispatched(prompts, lines, follow, [Step(lens, f"{lens} review", f"Reviewing {lens}") for lens in sent])


@dataclass
class Finished:
    """`probe` or `verify`: send `prompt` to reviewer-probe or reviewer-verifier, then the `next` call; `done`: the
    persisted report, the complete reply, and in `next` the step its footer
    names."""

    status: Literal["probe", "verify", "done"]
    prompt: str = ""
    next: str = ""
    report: str = ""
    review: str = ""
    verdict: Verdict | Literal[""] = ""
    comments: str = ""
    unanswered: list[str] = field(default_factory=list)
    reasons: dict[str, str] = field(default_factory=dict)  # each unanswered lens's reason (its violations, or `no reply yet`)
    completed: list[str] = field(default_factory=list)  # `done`: the lens steps finished (answered lenses)
    warning: str = ""  # `done`: why `next` is empty (a next-step lookup failed); the review is persisted


def candidates(review_dir: Path, personas: list[str], repo: str = "", mode: str = "") -> tuple[list[dict], dict[str, str]]:
    """Every finding of every valid reply, as a candidate record, and each persona whose reply is no answer with its
    reason: `no reply yet` for none saved (nothing written), else the reply's violations, also left in `.unanswered`
    (a valid reply removes it). A finding verified at an `@sha` keeps the fetched head's lines (`kept_excerpt`); with no
    head fetched, its pasted excerpt, which with `repo` (a self or changes review's checkout) must hold at that sha
    (`pasted_holds`). `mode` is the review's: it decides which findings are stamped `uncapped`."""
    found, unanswered = [], {}
    for persona in personas:
        try:
            reply = parse((review_dir / f"{persona}.out.md").read_text(encoding="utf-8"), persona)
        except OSError:
            unanswered[persona] = NO_REPLY
            continue
        except ReplyError as error:
            write_unanswered(review_dir, persona, error)
            unanswered[persona] = str(error)
            continue
        (review_dir / f"{persona}.unanswered").unlink(missing_ok=True)
        for finding in reply.findings:
            record = {key: value for key, value in asdict(finding).items() if value not in ("", [], None) and key != "preexisting"}
            disposition = "defer" if finding.preexisting else DISPOSITION[finding.label]
            if "@" in finding.evidence:  # the record keeps the lines read, so it re-reads offline
                pasted = finding.excerpt if not repo or pasted_holds(repo, finding.evidence, finding.excerpt) else ""
                record.pop("excerpt", None)
                evidence = EVIDENCE_LOCATION.match(finding.evidence)
                lines = kept_excerpt(review_dir, evidence.group("path"), int(evidence.group("line")), pasted) if evidence and evidence.group("sha") else ""
                record |= {"excerpt": lines} if lines else {}
            lens = lens_of(persona)
            stamp = {"uncapped": True} if uncapped(finding.label, lens, mode) else {}  # read from the label as raised, before any relabel
            stamp |= {PACKAGE: persona} if persona != lens else {}
            found.append({**record, "persona": lens, "disposition": disposition, **stamp})
        found += [handed_off(lens_of(persona), handoff) for handoff in getattr(reply, "handoffs", []) if handoff.lens not in personas]
    return found, unanswered


def handed_off(persona: str, handoff: Handoff) -> dict:
    """A handoff to a lens not dispatched, as a `[needs more info]` finding of the lens that raised it: its owner never
    saw it, so the address step, the outcomes and the PR summary carry it like any finding."""
    clause = " ".join(handoff.clause.split())
    return {
        "label": Label.NEEDS_MORE_INFO.value,
        "title": f"Handoff to {handoff.lens}: {clause}",
        "kind": "other",
        "confidence": ACTED_CONFIDENCE,
        "file": handoff.file,
        "line": handoff.line,
        "verified": False,
        "comment": f"{clause} ({persona} handed this to {handoff.lens}, which was not in this run: confirm it or dispatch {handoff.lens}.)",
        "persona": persona,
        "disposition": DISPOSITION[Label.NEEDS_MORE_INFO],
        "uncapped": True,  # the contract allows a handoff only for a serious defect: no cap cuts it a second time
    }


def probe_prompt(review_dir: Path, unsettled: list[dict]) -> str:
    """The marker, then each claim a read could not settle, numbered from 1, for reviewer-probe."""
    fields = ("title", "file", "line", "comment", "validation")
    claims = json.dumps([{"claim": number, **{key: f.get(key) for key in fields}} for number, f in enumerate(unsettled, 1)], indent=2)
    run, where = read_run(review_dir), ""
    if run.get("checkout"):  # a PR review: the head lives only on GitHub until a throwaway worktree checks it out
        sha = json.loads((review_dir / "head" / "index.json").read_text(encoding="utf-8"))["head"]
        where = "\n\n" + fill(__name__, "probe-pr-head.md", checkout=run["checkout"], remote=run["remote"], pr=run["pr"], sha=sha)
    return fill(__name__, "probe-dispatch.md", opening=opening(review_dir, PROBE)) + where + f"\n\n{fence(claims, 'json')}\n"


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
            finding.update(label=Label.NEEDS_MORE_INFO, disposition="decide", reason=skipped or "the probe did not settle it")


def probe_step(review_dir: Path, mode: str, run: dict, unsettled: list[dict], skipped: str) -> str:
    """The probe's prompt while it has not replied to claims it can probe here, else "" with each unsettled claim
    settled. A PR probes only the owner's own branch, in its repository's checkout (`probe_target`)."""
    local = run.get("checkout")
    if mode == Mode.PR and not local:
        skipped = skipped or str(run.get("probe_withheld") or "")
    reply, probe = review_dir / f"{PROBE}.out.md", None
    if unsettled and (mode in (Mode.SELF, Mode.CHANGES) or local) and not skipped:
        if not reply.is_file():
            return probe_prompt(review_dir, unsettled)
        try:
            probe = parse(reply.read_text(encoding="utf-8"), PROBE)
        except ReplyError as error:
            write_unanswered(review_dir, PROBE, error)
            skipped = f"probe reply invalid: {error}"
    settle(unsettled, probe, skipped)
    return ""


def verify_step(review_dir: Path, skipped: str) -> tuple[str, str]:
    """A PR review's verify step, after consolidation: `("", prompt)` while reviewer-verifier has not replied, else
    `(line, "")` with its results applied to `candidates.json` and the line saying so; `("", "")` with
    nothing emitted to verify."""
    if skipped:
        return f"- not verified: {skipped}", ""
    findings = json.loads((review_dir / "candidates.json").read_text(encoding="utf-8"))["findings"]
    if not numbered(findings):
        return "", ""
    reply = review_dir / f"{VERIFIER}.out.md"
    if not reply.is_file():
        return "", verify_prompt(review_dir, findings)
    resume = f"resume {worker_for('verifier').agent} once with this message, then finish again"
    try:
        return settle_findings(review_dir, parse(reply.read_text(encoding="utf-8"), VERIFIER)), ""
    except ReplyError as error:
        write_unanswered(review_dir, VERIFIER, error)
        raise ToolError("review", f"the verifier's reply is not valid: {error}", "verify", resume) from error
    except ValueError as error:
        raise ToolError("review", str(error), "verify", resume) from error


def refusal(finding: dict, index: int) -> str:
    """Why the per-finding gate refuses this record, else ""."""
    try:
        check_findings([to_finding(finding, index)])
    except ValueError as error:
        return str(error)
    return ""


def mend(finding: dict, index: int) -> None:
    """Clear what no label fixes: `verified` with no validation sentence becomes false, and a refused score move is
    undone (the score it came from restored)."""
    validation = finding.get("validation")
    if finding.get("verified") is True and not (isinstance(validation, str) and validation.strip()):
        finding["verified"] = False
    if "confidence_from" in finding:
        record = to_finding(finding, index)
        try:
            check_confidence_raise(record)
            check_probe_move(record)
        except ValueError:
            finding["confidence"] = finding.pop("confidence_from")


def cap(found: list[dict], hunks: list[dict] | None = None, files: list[str] | None = None, pr: bool = False) -> None:
    """`mend_refused`, `group_repeats` on what it left emitted, then `cut`; `uncapped`, stamped by `candidates`,
    survives every relabel."""
    mend_refused(found, hunks, files or [], pr)
    group_repeats(found)
    cut(found)


def mend_refused(found: list[dict], hunks: list[dict] | None, files: list[str], pr: bool) -> None:
    """Mend a finding its own record refuses, keep it (as `[needs more info]` when only its label refuses it) or else
    drop it, the refusal its reason; then, with `hunks`, `mend_hunk_refs`. Every record left emitted passes
    `check_findings` and `check_hunk_refs`, so normalize never refuses one."""
    for index, finding in enumerate(found, 1):
        if finding["disposition"] == "dropped" or not (error := refusal(finding, index)):
            continue
        try:
            mend(finding, index)
        except ValueError:  # mend re-reads a score move, and the vocabulary refuses the record itself (an invalid kind)
            finding.update(disposition="dropped", reason=f"refused: {error}")
            continue
        if not (after := refusal(finding, index)):
            finding["reason"] = f"refused: {error}"
        elif not refusal({**finding, "label": Label.NEEDS_MORE_INFO}, index):  # the evidence rule
            kept = DISPOSITION[Label.NEEDS_MORE_INFO] if finding["disposition"] in EMITTED else finding["disposition"]  # a deferral stays
            finding.update(label=Label.NEEDS_MORE_INFO, disposition=kept, reason=f"refused: {after}")
        else:
            finding.update(disposition="dropped", reason=f"refused: {after}")
    if hunks is not None:
        mend_hunk_refs(found, hunks, files, pr)


def cut(found: list[dict]) -> None:
    """Cut past the caps by label, then score: a lower label goes before a higher one, an `uncapped` record never."""
    emitted = sorted((f for f in found if f["disposition"] in EMITTED), key=rank)
    kept = sum(bool(f.get("uncapped")) and f["label"] != Label.NIT for f in emitted)  # never cut: the budget of the rest shrinks instead
    cuttable = [f for f in emitted if not f.get("uncapped")]
    severe, nits = [f for f in cuttable if f["label"] != Label.NIT], [f for f in cuttable if f["label"] == Label.NIT]
    for finding in severe[max(MAX_FINDINGS - kept, 0) :] + nits[MAX_NITS:]:
        finding.update(disposition="dropped", reason=OVER_CAP)


def reviewed_head(review_dir: Path, mode: str, head: str, root: str) -> str:
    """The given head, else the PR head prepare fetched, else the HEAD of the checkout prepare recorded (`root`)."""
    if head or mode == Mode.PR:
        return head or json.loads((review_dir / "head" / "index.json").read_text(encoding="utf-8"))["head"]
    if not root:
        raise ValueError("the review directory records no checkout; pass head (the reviewed commit)")
    try:
        return rev_parse(Path(root), "HEAD")
    except GitError as error:
        raise ValueError(f"cannot read HEAD in the recorded checkout {root}: {error}; pass head (the reviewed commit)") from error


def refuse_finished(review_dir: Path) -> None:
    """`ToolError` for a review already reported: it is rewritten only for a reply that arrived after its report."""
    report = review_dir / "REVIEW.md"
    if report.is_file() and not any(reply.stat().st_mtime_ns > report.stat().st_mtime_ns for reply in review_dir.glob("*.out.md")):
        raise ToolError("review", f"already finished, no newer reply: {report}", "finish", "read that report, or prepare a new review")


def review_finish(review_dir: Path, head: str = "", probe_skipped: str = "", verify_skipped: str = "") -> Finished:
    """Collect and validate every persona's reply, probe what a read could not settle, verify a PR review's findings at
    its head, then persist the review.

    Args:
        review_dir: the review run's directory
        head: the reviewed commit (default: the PR head prepare fetched, else HEAD)
        probe_skipped: why the probe cannot run here (no-runtime, no-network or external-service, with the detail)
        verify_skipped: why reviewer-verifier cannot run in this harness; the report then says the findings are unverified
    """
    review_dir = review_dir.resolve()
    try:
        mode = run_mode(review_dir)
        personas = (config := read_config(review_dir)).reviewers()
        refuse_finished(review_dir)
        if personas and not any((review_dir / f"{persona}.out.md").exists() for persona in personas):
            why, hint = no_reply(review_dir, personas)
            raise ToolError("review", f"no persona has replied yet: {why}", "finish", hint)
        found, reasons = candidates(review_dir, personas, config.repo if mode in (Mode.SELF, Mode.CHANGES) else "", mode)
        unanswered = list(reasons)
        if personas and len(unanswered) == len(personas):
            raise ToolError("review", f"no persona answered with a valid elcap-reply block: {', '.join(unanswered)}", "finish", "resume each persona once")
        check_anchors(review_dir, found, read_hunks(review_dir), config.repo, pr=mode == Mode.PR)
        unsettled = [f for f in found if f["confidence"] < ACTED_CONFIDENCE and f["label"] not in UNPROBED]
        run = read_run(review_dir) if mode == Mode.PR else {}
        if asked := probe_step(review_dir, mode, run, unsettled, probe_skipped):
            follow = send_to("probe", review_dir)
            return Finished("probe", prompt=asked, next=follow, unanswered=unanswered, reasons=reasons)
        paths, hunks = review_dir / "paths.txt", review_dir / "hunks.json"
        files = paths.read_text(encoding="utf-8").split() if paths.is_file() else []
        cap(found, read_hunks(review_dir) if hunks.is_file() else None, files, pr=mode == Mode.PR)
        atomic_write(review_dir / "raw-candidates.json", json.dumps(found, indent=2) + "\n")
        draft(review_dir)
        verified, held = verify_step(review_dir, verify_skipped) if mode == Mode.PR else ("", "")
        if held:
            follow = send_to("verifier", review_dir)
            return Finished("verify", prompt=held, next=follow, unanswered=unanswered, reasons=reasons)
        sha = reviewed_head(review_dir, mode, head, config.repo)
        settled = name_places(read_findings(review_dir / "candidates.json"))
        normalized = normalize_findings(settled, files, hunks if hunks.is_file() else None, pr=mode == Mode.PR)
        atomic_write(review_dir / "consolidation.json", json.dumps(normalized.to_json(), indent=2, sort_keys=True) + "\n")
        repo_key = str(run.get("repo_key") or "")
        source = ReviewedSource(repo_key, sha) if mode == Mode.PR and repo_key else None
        report = Path(render_report(review_dir, mode, source=source).path).read_text(encoding="utf-8")
        completed = [persona for persona in personas if persona not in unanswered]
        append_run(str(review_dir), "steps", completed=completed)  # before persist's end line, which stays the last
        notes, handoffs = reply_notes(review_dir, completed, personas)
        checked = tuple(filter(None, [verified]))
        lines = (*reviewer_lines(review_dir, personas, reasons, found), *(checked if verify_skipped else ()))
        add_run_record(review_dir, (*run_lines(review_dir, personas, completed, found), *notes, *(() if verify_skipped else checked)))
        written = persist_review(
            Persist(review_dir, report, normalized.findings, mode, files, personas, sha, root=config.repo, reviewers=lines, handoffs=handoffs)
        )
    except (OSError, ValueError, KeyError) as error:
        raise ToolError("review", str(error), "finish", "fix the named reply or artifact and finish again") from error
    review = Path(written.review)
    report = review.read_text(encoding="utf-8")
    done = Finished("done", report=report, review=str(review), verdict=written.verdict, comments=written.comments)
    done.unanswered, done.reasons, done.completed = unanswered, reasons, completed
    return done
