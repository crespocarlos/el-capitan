"""The report a finished review writes from `consolidation.json`: `report.md` with each emitted finding as a reviewer would
leave it, `details.md` with what backs each one up, and the findings that were not emitted. The grouping and anchoring
that precede it are `review_consolidate`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from core.review.review_consolidate import Consolidated, rank
from core.review.review_findings import is_path_prefix, read_findings
from core.review.review_models import Finding
from core.review.review_pr_plan import suggestion_block
from core.review.review_render import CLAUSE_DISPLAY_MAX, label_with_score
from core.review.review_vocabulary import EVIDENCE_LOCATION, OVER_CAP
from lib.files import atomic_write
from lib.markdown import Section, blank_fences, fence, plural, render_document, render_section


@dataclass(frozen=True)
class ReviewedSource:
    """The immutable GitHub source a PR report links its anchors to."""

    repository: str
    sha: str


def anchor_text(finding: Finding) -> str:
    """`file:line` as `persist` reads it back: the record's own file and line, else its evidence."""
    if finding.text("file") and finding.text("line").isdigit():
        return f"{finding.text('file')}:{finding.text('line')}"
    return finding.text("evidence")


def markdown_escape(text: str) -> str:
    """Escape Markdown punctuation in one visible inline label."""
    return re.sub(r"([\\`*_[\]<>()#+\-.!|{}])", r"\\\1", text)


def permalink(finding: Finding, source: ReviewedSource | None) -> str:
    """A PR-head blob link for a valid anchor, else the report's plain anchor text."""
    return location_link(finding.text("file"), finding.text("line"), source, anchor_text(finding))


def location_link(path: str, line: str, source: ReviewedSource | None, fallback: str) -> str:
    """A PR-head blob link for a valid path and line, else its plain fallback."""
    if not source or not path or not line.isdigit() or int(line) < 1:
        return fallback
    owner, separator, repository = source.repository.partition("/")
    if not separator or not owner or not repository or not source.sha:
        return fallback
    destination = "https://github.com/" + "/".join(quote(part, safe="") for part in (owner, repository, "blob", source.sha, *path.split("/")))
    return f"[{markdown_escape(f'{path}:{line}')}]({destination}#L{line})"


def evidence_reference(finding: Finding, source: ReviewedSource | None) -> str:
    """The linked evidence location when it differs from the comment anchor, else ""."""
    location = EVIDENCE_LOCATION.match(finding.text("evidence"))
    if not location:
        return ""
    path, line = location.group("path"), location.group("line")
    if is_path_prefix(finding.text("file"), path) and finding.text("line") == line:
        return ""
    fallback = f"{path}:{line}"
    return location_link(path, line, source, fallback)


def originals(findings: list[Finding], representative: Finding) -> list[Finding]:
    """The merged findings whose `merged_into` is the representative's group id."""
    group = representative.group
    return [f for f in findings if group and f.disposition == "merged" and f.merged_into == group]


def body_text(finding: Finding) -> str:
    """The first paragraph of the finding's `comment`, else its `validation`, outside a fence and capped."""
    for name in ("comment", "validation"):
        for paragraph in re.split(r"\n\s*\n", blank_fences(finding.text(name)).strip()):
            if paragraph.strip():
                text = " ".join(paragraph.split())
                return text if len(text) <= CLAUSE_DISPLAY_MAX else text[: CLAUSE_DISPLAY_MAX - 1].rstrip() + "…"
    return ""


def excerpt_block(finding: Finding) -> list[str]:
    """A finding's `excerpt` as an indented evidence fence, else []."""
    excerpt = finding.text("excerpt").strip("\n")
    if not excerpt.strip():
        return []
    return ["   Evidence excerpt:", *(f"   {line}" for line in fence(excerpt).splitlines())]


def fix_lines(finding: Finding) -> list[str]:
    """The optional prose direction, separate from a one-click replacement."""
    fix = finding.text("fix").strip()
    if not fix:
        return []
    lines = fix.splitlines()
    return [f"   Fix: {lines[0]}", *(f"   {line}" for line in lines[1:])]


def suggestion_lines(finding: Finding) -> list[str]:
    """A finding's normalized replacement suggestion, indented under its report entry."""
    return [f"   {line}" for line in suggestion_block(finding).splitlines()]


def entry(number: int, finding: Finding, absorbed: list[Finding], source: ReviewedSource | None = None) -> list[str]:
    """One emitted finding as a reviewer would leave it: the title line, where, the message to the author and the
    `suggestion` block that applies the fix, with a prose `Fix:` only when there is no block. Evidence and merged
    originals are in `details`; `absorbed` is theirs, kept so a caller passes one finding's inputs."""
    del absorbed
    anchor, body = anchor_text(finding), body_text(finding)
    block = suggestion_lines(finding)
    lines = [
        f"{number}. {label_with_score(finding)} — {finding.title}",
        f"   Anchor: {permalink(finding, source)}" if anchor else "",
        f"   {finding.text('reason')}." if finding.text("reason").startswith("line dropped:") else "",
        f"   {body}" if body else "",
        *([] if block else fix_lines(finding)),
        *block,
        "   Outside the diff: read at the reviewed head, not a changed hunk." if finding.outside_diff else "",
        f"   Relabelled: {finding.text('reason')}" if finding.text("reason").startswith("refused:") else "",
        f"   Group severity: {finding.group_severity}" if finding.group_severity and finding.group_severity != finding.label else "",
    ]
    return [line for line in lines if line]


def own_words(finding: Finding) -> str:
    """What a merged original said and proposed at its own place, on one line; "" when it said nothing."""
    said = " ".join(filter(None, (body_text(finding), " ".join(f.strip() for f in fix_lines(finding)))))
    return f": {said}" if said else ""


def details(number: int, finding: Finding, absorbed: list[Finding], source: ReviewedSource | None = None) -> list[str]:
    """What backs finding `number` up, for `details.md`: the linked evidence, the citation mapping, the excerpt and the
    originals merged into it. Empty when it has none."""
    evidence = evidence_reference(finding, source)
    lines = [
        f"Evidence: {evidence}" if evidence else "",
        f"The persona cited line {finding.text('anchor_from')} of its review input; mapped to the file line." if finding.text("anchor_from") else "",
        *(line.strip() if i == 0 else line[3:] for i, line in enumerate(excerpt_block(finding))),
        f"Merged {plural(len(absorbed), 'duplicate')}; originals:" if absorbed else "",
        *(f"- {label_with_score(o)} {o.title} ({', '.join(o.persona) or 'unattributed'}; {anchor_text(o) or 'no anchor'}){own_words(o)}" for o in absorbed),
    ]
    found = [line for line in lines if line]
    return [f"### {number}. {finding.title}", *found] if found else []


def unemitted(findings: list[Finding]) -> str:
    """`### Over the cap` (lens, label, title, `file:line` and `[fingerprint]`, which an outcome is recorded against) and
    `### Not emitted` (every other finding neither emitted nor merged, with its reason), each omitted when empty: a
    finding is listed once."""
    left = [f for f in findings if not f.is_emitted() and f.disposition != "merged"]
    lens = lambda f: ", ".join(f.persona) or "unattributed"  # noqa: E731 - a local one-liner used by the lines below
    over = "".join(f"- {lens(f)}: {label_with_score(f)} {f.title} — `{anchor_text(f)}` [{f.fingerprint}]\n" for f in left if f.text("reason") == OVER_CAP)
    disproved = lambda f: f" (`{f.text('evidence')}`)" if f.text("result") == "dropped" and f.text("evidence") else ""  # noqa: E731 - a local one-liner used by the lines below
    rest = "".join(
        f"- {lens(f)}: {label_with_score(f)} {f.title} — {f.text('reason') or f.disposition}{disproved(f)} [{f.fingerprint}]\n"
        for f in left
        if f.text("reason") != OVER_CAP
    )
    return render_document([Section("### Over the cap", over), Section("### Not emitted", rest)], separator="\n")


def add_run_record(review_dir: Path, lines: tuple[str, ...]) -> None:
    """Add how the run went to the end of the `details.md` `render_report` just wrote, or start the file with it."""
    path = review_dir / "details.md"
    before = path.read_text(encoding="utf-8").rstrip("\n") + "\n\n" if path.is_file() else ""
    atomic_write(path, before + render_section(Section("## Run", "\n".join(lines) + "\n")))


def render_report(review_dir: Path, mode: str, *, source: ReviewedSource | None = None) -> Consolidated:
    """`report.md` from `consolidation.json`: the counts, each emitted finding, then the ones not emitted."""
    findings = read_findings(review_dir / "consolidation.json")
    by_severity = lambda f: rank({"label": f.label, "confidence": f.confidence})  # noqa: E731  # stable: ties keep lens order
    emitted = sorted((f for f in findings if f.is_emitted()), key=by_severity)
    merged = [f for f in findings if f.disposition == "merged"]
    counts = f"Consolidated {len(findings)} candidates: {len(emitted)} emitted, " + (f"merged {len(merged)} duplicates." if merged else "no duplicates merged.")
    items = ["\n".join(entry(number, finding, originals(findings, finding), source)) for number, finding in enumerate(emitted, 1)]
    backing = {number: details(number, finding, originals(findings, finding), source) for number, finding in enumerate(emitted, 1)}
    backing = {number: lines for number, lines in backing.items() if lines}
    target, extra = review_dir / "report.md", review_dir / "details.md"
    if backing:
        atomic_write(extra, render_section(Section("# Details", "\n\n".join("\n".join(lines) for lines in backing.values()) + "\n")))
    else:
        extra.unlink(missing_ok=True)
    pointer = [f"Evidence, excerpts and merged originals for findings {', '.join(map(str, backing))}: `{extra}`"] if backing else []
    body = "\n\n".join([counts, *(items or ["No emitted findings."]), *pointer]) + "\n"
    atomic_write(target, render_section(Section(f"## Review: {mode}", body)) + unemitted(findings))
    return Consolidated(str(target), len(findings), len(merged), emitted=len(emitted))
