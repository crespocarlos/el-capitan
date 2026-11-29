#!/usr/bin/env python3
"""Two steps of `review_finish`: group candidates, resolve hunks and draft `candidates.json`; render `report.md` from
`consolidation.json`.

Grouping never rewrites a finding, its title or its label: two emitted findings (`patch`, `decide`)
group when they name the same file and `kind` and their line ranges overlap. The representative keeps
`group_severity`, the others become `merged`. The report numbers emitted findings with their bodies.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from crew.core.review.review_findings import is_path_prefix, mark_outside, read_findings
from crew.core.review.review_models import Finding, to_finding
from crew.core.review.review_render import CLAUSE_DISPLAY_MAX, label_with_score
from crew.core.review.review_vocabulary import DISPOSITION, OVER_CAP
from crew.lib.files import atomic_write
from crew.lib.markdown import Section, plural, render

SCHEMA_VERSION = 1
SEVERITY_ORDER = ("blocking", "attention", "concern", "needs more info", "nit")
EMITTED = ("patch", "decide")


def rank(finding: dict) -> tuple[int, int]:
    label = str(finding.get("label", "")).lower()
    score = finding.get("confidence")
    return (
        SEVERITY_ORDER.index(label) if label in SEVERITY_ORDER else len(SEVERITY_ORDER),
        -(score if isinstance(score, int) and not isinstance(score, bool) else 0),
    )


def span(finding: dict) -> tuple[str, int, int] | None:
    """`(file, first, last)` for a finding anchored to a file and a line, else None (never grouped)."""
    path, line = finding.get("file"), finding.get("line")
    if not isinstance(path, str) or not path or isinstance(line, bool) or not isinstance(line, int):
        return None
    end = finding.get("line_end")
    return path, line, end if isinstance(end, int) and not isinstance(end, bool) and end >= line else line


def clusters(findings: list[dict]) -> list[list[int]]:
    """Index lists of emitted findings sharing a file with transitively overlapping ranges (size 2 or more)."""
    spans = {i: s for i, f in enumerate(findings) if f.get("disposition") in EMITTED and (s := span(f))}
    kind = lambda i: str(findings[i].get("kind", "")).strip().lower()  # noqa: E731
    done: list[list[int]] = []
    for path, same in sorted({(s[0], kind(i)) for i, s in spans.items()}):
        current: list[int] = []
        reach = 0
        for i in sorted((i for i, s in spans.items() if s[0] == path and kind(i) == same), key=lambda i: spans[i][1]):
            if current and spans[i][1] > reach:
                done.append(current)
                current = []
            current.append(i)
            reach = max(reach, spans[i][2]) if len(current) > 1 else spans[i][2]
        done.append(current)
    return [c for c in done if len(c) > 1]


def resolve_hunks(finding: dict, hunks: list[dict]) -> list[str]:
    """Hunk ids whose new-file lines cover the finding's file and line range."""
    found = span(finding)
    if not found:
        return []
    path, first, last = found
    ids = []
    for hunk in hunks:
        if not isinstance(hunk.get("file"), str) or not is_path_prefix(path, hunk["file"]):
            continue
        if any(isinstance(row.get("n"), int) and first <= row["n"] <= last for row in hunk.get("lines") or []):
            ids.append(hunk["id"])
    return ids


def read_hunks(review_dir: Path) -> list[dict]:
    """The hunk records of the review's `hunks.json`, [] when it has none."""
    path = review_dir / "hunks.json"
    return json.loads(path.read_text(encoding="utf-8")).get("hunks", []) if path.is_file() else []


def mend_hunk_refs(found: list[dict], hunks: list[dict], files: list[str], pr: bool) -> None:
    """Keep each emitted record's known hunk ids (a non-list `hunks` cites none), else the ones its file and line resolve
    to; a blocking or attention one left citing none inside the diff is relabelled `needs more info`, the refusal its
    `refused: …` reason, so normalize's `check_hunk_refs` never refuses the review."""
    known = {hunk.get("id") for hunk in hunks}
    for index, finding in enumerate(found, 1):
        if finding["disposition"] not in EMITTED:
            continue
        refs = finding.pop("hunks", [])
        refs = [ref for ref in refs if isinstance(ref, str) and ref in known] if isinstance(refs, list) else []
        if refs := refs or resolve_hunks(finding, hunks):
            finding["hunks"] = refs
            continue
        record = to_finding(finding, index)
        if files:
            mark_outside([record], files, pr)
        if finding["label"] in ("blocking", "attention") and not record.outside_diff:
            why = f"{finding['label']} finding {finding['title']!r} cites no hunk inside the diff"
            finding.update(label="needs more info", disposition=DISPOSITION["needs more info"], reason=f"refused: {why}")


def group_all(findings: list[dict]) -> list[dict]:
    """Mark members in place (`group`, `merged_into`, `group_severity`) and return the side list."""
    groups = []
    for number, members in enumerate(clusters(findings), 1):
        gid = f"g{number}"
        rep = min(members, key=lambda i: (rank(findings[i]), i))
        for i in members:
            findings[i]["group"] = gid
            if i != rep:
                findings[i]["disposition"] = "merged"
                findings[i]["merged_into"] = gid
        findings[rep]["group_severity"] = findings[rep]["label"]
        first, last = min(span(findings[i])[1] for i in members), max(span(findings[i])[2] for i in members)
        groups.append(
            {
                "id": gid,
                "file": findings[rep]["file"],
                "lines": [first, last],
                "representative": findings[rep].get("title"),
                "group_severity": min(
                    (findings[i]["label"] for i in members),
                    key=lambda label: SEVERITY_ORDER.index(str(label).lower()) if str(label).lower() in SEVERITY_ORDER else 99,
                ),
                "members": [findings[i].get("title") for i in members],
            }
        )
    return groups


@dataclass
class Consolidated:
    """What a step wrote (candidates.json, or report.md) and its counts."""

    path: str
    findings: int
    merged: int
    groups: int = 0
    emitted: int = 0


def draft(review_dir: Path) -> Consolidated:
    source = review_dir / "raw-candidates.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    findings = data.get("findings") if isinstance(data, dict) else data
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise ValueError(f"{source}: expected a JSON list of findings or an object with a findings list")
    for f in findings:
        for key in ("group", "group_severity", "merged_into"):
            f.pop(key, None)
    hunks = read_hunks(review_dir)
    for f in findings:
        if "hunks" not in f and (ids := resolve_hunks(f, hunks)):
            f["hunks"] = ids
    groups = group_all(findings)
    target = review_dir / "candidates.json"
    atomic_write(target, json.dumps({"schema_version": SCHEMA_VERSION, "findings": findings, "groups": groups}, indent=2) + "\n")
    return Consolidated(str(target), len(findings), sum(1 for f in findings if f.get("disposition") == "merged"), len(groups))


def anchor_text(finding: Finding) -> str:
    """`file:line` as `persist` reads it back: the record's own file and line, else its evidence."""
    if finding.text("file") and finding.text("line").isdigit():
        return f"{finding.text('file')}:{finding.text('line')}"
    return finding.text("evidence")


def originals(findings: list[Finding], representative: Finding) -> list[Finding]:
    """The merged findings whose `merged_into` is the representative's group id."""
    group = representative.group
    return [f for f in findings if group and f.disposition == "merged" and f.merged_into == group]


def body_text(finding: Finding) -> str:
    """The first paragraph of the finding's `comment`, else its `validation`, outside a fence and capped."""
    for name in ("comment", "validation"):
        for paragraph in re.split(r"\n\s*\n", finding.text(name).strip()):
            if paragraph.strip() and not paragraph.lstrip().startswith(("```", "~~~")):
                text = " ".join(paragraph.split())
                return text if len(text) <= CLAUSE_DISPLAY_MAX else text[: CLAUSE_DISPLAY_MAX - 1].rstrip() + "…"
    return ""


def excerpt_block(finding: Finding) -> list[str]:
    """A `[blocking]` finding's `excerpt` as an indented fence (finding formats: its anchored snippet), else []."""
    excerpt = finding.text("excerpt").strip("\n")
    if finding.label != "blocking" or not excerpt.strip():
        return []
    fence = "````" if "```" in excerpt else "```"
    return [f"   {fence}", *(f"   {line}" for line in excerpt.splitlines()), f"   {fence}"]


def entry(number: int, finding: Finding, absorbed: list[Finding]) -> list[str]:
    """One emitted finding's lines in the report, empty ones dropped."""
    anchor, body = anchor_text(finding), body_text(finding)
    lines = [
        f"{number}. {label_with_score(finding)} — {finding.title}",
        f"   Anchor: {anchor}" if anchor else "",
        f"   {body}" if body else "",
        *excerpt_block(finding),
        "   Outside the diff: read at the reviewed head, not a changed hunk." if finding.outside_diff else "",
        f"   Relabelled: {finding.text('reason')}" if finding.text("reason").startswith("refused:") else "",
        f"   Group severity: {finding.group_severity}" if finding.group_severity else "",
        f"   Merged {plural(len(absorbed), 'duplicate')}; originals:" if absorbed else "",
        *(f"   - {label_with_score(o)} {o.title} ({', '.join(o.persona) or 'unattributed'}; {anchor_text(o) or 'no anchor'})" for o in absorbed),
    ]
    return [line for line in lines if line]


def unemitted(findings: list[Finding]) -> str:
    """`### Over the cap` (lens, label, title, `file:line` and `[fingerprint]`, which an outcome is recorded against) and
    `### Not emitted` (every other finding neither emitted nor merged, with its reason), each omitted when empty: a
    finding is listed once."""
    left = [f for f in findings if not f.is_emitted() and f.disposition != "merged"]
    lens = lambda f: ", ".join(f.persona) or "unattributed"  # noqa: E731
    over = "".join(f"- {lens(f)}: {label_with_score(f)} {f.title} — `{anchor_text(f)}` [{f.fingerprint}]\n" for f in left if f.text("reason") == OVER_CAP)
    rest = "".join(
        f"- {lens(f)}: {label_with_score(f)} {f.title} — {f.text('reason') or f.disposition} [{f.fingerprint}]\n" for f in left if f.text("reason") != OVER_CAP
    )
    return render([Section("### Over the cap", over), Section("### Not emitted", rest)], separator="\n")


def render_report(review_dir: Path, mode: str) -> Consolidated:
    """`report.md` from `consolidation.json`: the counts, each emitted finding, then the ones not emitted."""
    findings = read_findings(review_dir / "consolidation.json")
    emitted = [f for f in findings if f.is_emitted()]
    merged = [f for f in findings if f.disposition == "merged"]
    counts = f"Consolidated {len(findings)} candidates: {len(emitted)} emitted, " + (f"merged {len(merged)} duplicates." if merged else "no duplicates merged.")
    items = ["\n".join(entry(number, finding, originals(findings, finding))) for number, finding in enumerate(emitted, 1)]
    target = review_dir / "report.md"
    atomic_write(target, "\n\n".join([f"## Review: {mode}", counts, *(items or ["No emitted findings."])]) + "\n" + unemitted(findings))
    return Consolidated(str(target), len(findings), len(merged), emitted=len(emitted))
