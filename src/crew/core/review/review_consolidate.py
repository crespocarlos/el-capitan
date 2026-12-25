#!/usr/bin/env python3
"""Three steps of `review_finish`: `check_anchors` keeps each anchor a line of its file; group candidates, resolve hunks
and draft `candidates.json`; render `report.md` from `consolidation.json`.

Grouping never rewrites a finding, its title or its label: two emitted findings (`patch`, `decide`)
link when they name the same file and `kind`, their line ranges overlap and their titles share a content word that is
not part of the anchored file's path (`claim_words`); a group is a set whose every pair links. The representative keeps
`group_severity`, the others become `merged`. The report numbers emitted findings with their bodies.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from crew.core.review.review_context import head_file
from crew.core.review.review_findings import is_path_prefix, mark_outside, read_findings
from crew.core.review.review_hunks import GUTTER
from crew.core.review.review_models import Finding, to_finding
from crew.core.review.review_parse import header_paths
from crew.core.review.review_pr_plan import suggestion_block
from crew.core.review.review_render import CLAUSE_DISPLAY_MAX, label_with_score
from crew.core.review.review_vocabulary import ACTED_LABELS, DISPOSITION, EMITTED, EVIDENCE_LOCATION, OVER_CAP, Label
from crew.lib.files import atomic_write
from crew.lib.git import GitError, blob_at
from crew.lib.markdown import Section, blank_fences, fence, plural, render_document, render_section

SCHEMA_VERSION = 1
SEVERITY_ORDER = (Label.BLOCKING, Label.ATTENTION, Label.CONCERN, Label.NEEDS_MORE_INFO, Label.NIT)
PRINTED = re.compile(rf"^ *(\d+){GUTTER}")  # a package row's file line, as `numbered` prints it
QUOTED = ("evidence", "comment", "validation")  # where a finding quotes the code it anchors
Row = tuple[str, int, str]  # a package row: its file, the line its gutter prints, its code
NEAR = 3  # how many lines either side of the cited line a pasted excerpt may come from
CLAIM_WORD_MIN = 4  # shorter words ("the", "is", "on") never make two titles one claim
# 4+-letter words that carry no claim, so two titles sharing only these never group
STOP_WORDS = frozenset({
    "that", "this", "with", "from", "when", "does", "into", "than", "then", "they", "their", "which", "while", "only", "also",
    "more", "most", "none", "some", "each", "every", "make", "makes", "made", "have", "been", "being", "would", "could",
    "should", "there", "where", "what", "your",
})  # fmt: skip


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


def claim_words(title: object) -> set[str]:
    """The title's content words: lowercased, 4+ letters, not in `STOP_WORDS`, one trailing `s` removed."""
    words = re.split(r"[^a-z0-9]+", str(title or "").lower())
    return {word.removesuffix("s") for word in words if len(word) >= CLAIM_WORD_MIN and word not in STOP_WORDS}


def cites(finding: dict, other: tuple[str, int, int]) -> bool:
    """True when `finding`'s evidence is a line within `other`'s anchored range."""
    cited = EVIDENCE_LOCATION.match(str(finding.get("evidence") or ""))
    return bool(cited) and cited["path"] == other[0] and other[1] <= int(cited["line"]) <= other[2]


def clusters(findings: list[dict]) -> list[list[int]]:
    """Index lists of emitted findings, linked pairwise when their titles share a claim word that is not a word of their
    file's path and either their ranges in one file overlap, or one's evidence is a line of the other's range in another
    file (one defect seen from its cause and from its symptom). A group is a set in which every pair links: a chain
    (A with B, B with C, A not with C) is two defects and stays two findings, each with its own fix. Lenses pick `kind`
    loosely (one defect arrives as `other` and `documentation`), so only `security` keeps its own bucket, never folded
    into another."""
    spans = {i: s for i, f in enumerate(findings) if f.get("disposition") in EMITTED and (s := span(f))}
    kind = lambda i: str(findings[i].get("kind", "")).strip().lower() == "security"  # noqa: E731
    words = {i: claim_words(findings[i].get("title")) - claim_words(spans[i][0]) for i in spans}
    links: set[frozenset[int]] = set()
    for path, same in sorted({(s[0], kind(i)) for i, s in spans.items()}):
        bucket = sorted((i for i, s in spans.items() if s[0] == path and kind(i) == same), key=lambda i: spans[i][1])
        for n, i in enumerate(bucket):
            links |= {frozenset((i, j)) for j in bucket[n + 1 :] if spans[j][1] <= spans[i][2] and words[i] & words[j]}
    links |= {
        frozenset((i, j))
        for i in spans
        for j in spans
        if spans[i][0] != spans[j][0] and kind(i) == kind(j) and cites(findings[j], spans[i]) and words[i] & words[j]
    }
    groups: list[list[int]] = []
    for i in sorted(spans, key=lambda i: (spans[i][0], kind(i), spans[i][1])):
        home = next((group for group in groups if all(frozenset((i, member)) in links for member in group)), None)
        if home is None:
            groups.append([i])
        else:
            home.append(i)
    return [group for group in groups if len(group) > 1]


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
        if finding["label"] in ACTED_LABELS and not record.outside_diff:
            why = f"{finding['label']} finding {finding['title']!r} cites no hunk inside the diff"
            finding.update(label=Label.NEEDS_MORE_INFO, disposition=DISPOSITION[Label.NEEDS_MORE_INFO], reason=f"refused: {why}")


def head_lines(review_dir: Path, path: str, line: int) -> str:
    """Lines `line - 1` to `line + 1` of `path` as prepare fetched it at the PR head (`head/files`, `head/context`)."""
    source = head_file(review_dir, path)
    lines = source.read_text(encoding="utf-8").splitlines() if source else []
    return "\n".join(lines[max(line - 2, 0) : line + 1])


def kept_excerpt(review_dir: Path, path: str, line: int, pasted: str) -> str:
    """The excerpt an `@sha` finding keeps: the fetched head's lines around `line`, "" when a head was fetched but lacks
    them, and the `pasted` one only when no head was fetched (no `head/files`)."""
    return head_lines(review_dir, path, line) if (review_dir / "head" / "files").is_dir() else pasted


def pasted_holds(repo: str, evidence: str, excerpt: str) -> bool:
    """Every non-blank line of a pasted `excerpt` is a whole line within `NEAR` lines of the line the evidence's
    `path:line@sha` cites, in that file at that sha in the checkout `repo`; an excerpt with no such line never holds.
    True when git itself cannot run, since nothing then can check it."""
    cited = EVIDENCE_LOCATION.match(evidence)
    wanted = [line.strip() for line in excerpt.splitlines() if line.strip()]
    if not (cited and cited["sha"] and wanted):
        return False
    try:
        text = blob_at(Path(repo), f"{cited['sha']}:{cited['path']}")
    except GitError as error:
        return isinstance(error.__cause__, OSError)
    line = int(cited["line"])
    window = {row.strip() for row in text.splitlines()[max(line - 1 - NEAR, 0) : line + NEAR]}
    return all(row in window for row in wanted)


def file_length(review_dir: Path, path: str, repo: str, pr: bool) -> int | None:
    """How many lines `path` has as reviewed: at the PR head prepare fetched, else in the recorded checkout; None when
    it cannot be read."""
    source = head_file(review_dir, path) if pr else Path(repo) / path if repo else None
    return len(source.read_text(encoding="utf-8").splitlines()) if source and source.is_file() else None


def package_rows(review_dir: Path, persona: str) -> list[Row | None]:
    """Per line of the persona's package: `(file, line, code)` for a row whose gutter prints a file line, read under the
    last `diff --git` path; else None."""
    package = review_dir / f"{persona}.in.md"
    rows: list[Row | None] = []
    path = ""
    for line in package.read_text(encoding="utf-8").split("\n") if package.is_file() else []:
        if line.startswith("diff --git "):
            path = header_paths(line)[1]
        printed = PRINTED.match(line) if path else None
        rows.append((path, int(printed.group(1)), line[printed.end() + 1 :]) if printed else None)
    return rows


def row_at(rows: list[Row | None], line: int, path: str) -> Row | None:
    """Package line `line` when it is a numbered row of `path`, else None."""
    row = rows[line - 1] if 0 < line <= len(rows) else None
    return row if row and is_path_prefix(path, row[0]) else None


def in_hunks(path: str, line: int, hunks: list[dict]) -> bool:
    """True when `line` is a row of a hunk of `path`, or no hunk of `path` has a numbered row."""
    rows = {
        row["n"]
        for hunk in hunks
        if isinstance(hunk.get("file"), str) and is_path_prefix(path, hunk["file"])
        for row in hunk.get("lines") or []
        if isinstance(row.get("n"), int)
    }
    return not rows or line in rows


def quotes(finding: dict, code: str) -> bool:
    """True when the finding's evidence, comment or validation quotes `code` verbatim."""
    code = code.strip()
    return bool(code) and any(code in str(finding.get(name, "")) for name in QUOTED)


def remap(review_dir: Path, finding: dict, line: int, cited: int, rows: list[Row | None]) -> None:
    """Move the anchor and aligned evidence from package line `line` to the file line it shows."""
    path, end = finding["file"], finding.pop("line_end", None)
    finding.update(line=cited, anchor_from=line)
    if isinstance(end, int) and (last := row_at(rows, end, path)) and last[1] >= cited:
        finding["line_end"] = last[1]
    raw_evidence = finding.get("evidence")
    evidence = EVIDENCE_LOCATION.match(raw_evidence) if isinstance(raw_evidence, str) else None
    evidence_aligned = bool(evidence and is_path_prefix(path, evidence.group("path")) and int(evidence.group("line")) == line)
    if evidence_aligned:
        finding["evidence"] = re.sub(rf":{line}(?!\d)", f":{cited}", finding["evidence"], count=1)
    if "excerpt" in finding and (not finding.get("evidence") or evidence_aligned):
        finding["excerpt"] = kept_excerpt(review_dir, path, cited, finding["excerpt"])
        if not finding["excerpt"]:
            del finding["excerpt"]


def check_anchors(review_dir: Path, found: list[dict], hunks: list[dict], repo: str, pr: bool) -> None:
    """Keep each anchor a line of its file, never of the package a persona read. One past the end of its file moves to
    the file line its package line prints when that line is a numbered row of the file; one inside its file but, in a PR
    review, outside every hunk of it moves only when the finding quotes that row's code, else keeps its line
    (`anchor_from` keeps the package line for the report). An emitted one past the end that cannot move loses only its
    `line` and `line_end`, with a `line dropped:` reason, so `comments.md` lists it without a line and its label stands."""
    packages: dict[str, list[Row | None]] = {}
    for finding in found:
        path, line = finding.get("file"), finding.get("line")
        if not isinstance(path, str) or isinstance(line, bool) or not isinstance(line, int):
            continue
        length = file_length(review_dir, path, repo, pr)
        past = length is not None and line > length
        if not past and (not pr or in_hunks(path, line, hunks)):
            continue
        persona = finding["persona"]
        if persona not in packages:
            packages[persona] = package_rows(review_dir, persona)
        row = row_at(packages[persona], line, path)
        if row and (past or quotes(finding, row[2])):
            remap(review_dir, finding, line, row[1], packages[persona])
        elif past and finding["disposition"] in EMITTED:
            finding["reason"] = f"line dropped: anchor {path}:{line} is past the end of its {length}-line file and no numbered row of it"
            finding.pop("line", None)
            finding.pop("line_end", None)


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
        local = [s for i in members if (s := span(findings[i])) and s[0] == findings[rep]["file"]]  # a cross-file member has no line here
        first, last = min(s[1] for s in local), max(s[2] for s in local)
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


@dataclass(frozen=True)
class ReviewedSource:
    """The immutable GitHub source a PR report links its anchors to."""

    repository: str
    sha: str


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


def details(number: int, finding: Finding, absorbed: list[Finding], source: ReviewedSource | None = None) -> list[str]:
    """What backs finding `number` up, for `details.md`: the linked evidence, the citation mapping, the excerpt and the
    originals merged into it. Empty when it has none."""
    evidence = evidence_reference(finding, source)
    lines = [
        f"Evidence: {evidence}" if evidence else "",
        f"The persona cited line {finding.text('anchor_from')} of its review input; mapped to the file line." if finding.text("anchor_from") else "",
        *(line.strip() if i == 0 else line[3:] for i, line in enumerate(excerpt_block(finding))),
        f"Merged {plural(len(absorbed), 'duplicate')}; originals:" if absorbed else "",
        *(f"- {label_with_score(o)} {o.title} ({', '.join(o.persona) or 'unattributed'}; {anchor_text(o) or 'no anchor'})" for o in absorbed),
    ]
    found = [line for line in lines if line]
    return [f"### {number}. {finding.title}", *found] if found else []


def unemitted(findings: list[Finding]) -> str:
    """`### Over the cap` (lens, label, title, `file:line` and `[fingerprint]`, which an outcome is recorded against) and
    `### Not emitted` (every other finding neither emitted nor merged, with its reason), each omitted when empty: a
    finding is listed once."""
    left = [f for f in findings if not f.is_emitted() and f.disposition != "merged"]
    lens = lambda f: ", ".join(f.persona) or "unattributed"  # noqa: E731
    over = "".join(f"- {lens(f)}: {label_with_score(f)} {f.title} — `{anchor_text(f)}` [{f.fingerprint}]\n" for f in left if f.text("reason") == OVER_CAP)
    disproved = lambda f: f" (`{f.text('evidence')}`)" if f.text("result") == "dropped" and f.text("evidence") else ""  # noqa: E731
    rest = "".join(
        f"- {lens(f)}: {label_with_score(f)} {f.title} — {f.text('reason') or f.disposition}{disproved(f)} [{f.fingerprint}]\n"
        for f in left
        if f.text("reason") != OVER_CAP
    )
    return render_document([Section("### Over the cap", over), Section("### Not emitted", rest)], separator="\n")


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
