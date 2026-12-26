"""What a report carries: rendered findings, sections and the degraded mark.

The score joins the label (`[attention · 4]`); the decision footer is written once from the findings.
A body that already holds a generated section is refused. A saved reply and its provenance are `review_provenance`.
"""

from __future__ import annotations

from typing import Literal

from crew.core.review.review_models import Finding
from crew.core.review.review_vocabulary import ABSENT, ASSESSMENT_ORDER, Verdict
from crew.lib.markdown import Section, atx_headings, render_joined, render_round_trip

CAP_NOTE = "The lenses were not independent agents, so the verdict is capped at WARN."
ASSESSMENT_HEADING = "### Assessment of the change"
LENS_HEADING = "#### Each lens, and why"
REVIEWERS_HEADING = "### Reviewers"
# A lens's reason past this many characters is cut, its remainder reported.
CLAUSE_DISPLAY_MAX = 600


def capped(verdict: Verdict, degraded: bool) -> Verdict:
    """`WARN` for a degraded `PASS`; every other verdict, and every non-degraded one, unchanged."""
    return Verdict.WARN if degraded and verdict == Verdict.PASS else verdict


def banner(agents: int, lenses: int) -> str:
    """The first line of a degraded review."""
    return f"Degraded: {agents} agent{'' if agents == 1 else 's'}, {lenses} lenses"


def with_banner(body: str, line: str) -> str:
    """`body` opened by the banner and the cap note; a body that already starts with one is kept."""
    return body if body.startswith("Degraded:") else f"{line}\n{CAP_NOTE}\n\n{body}"


def assessment_section(rows: dict) -> str:
    """The lenses' judgement on the change, or "" when there is nothing at all to report.

    `rows` is the gate's report, so this renders the verdicts already parsed and gated rather than
    re-reading every reply. The reading order is the vocabulary's own, so a word added there cannot
    silently disappear from the tally; an unexpected word gets its own line instead of being dropped.

    Two views of one fact, because they answer different questions. The tally says whether the lenses
    agree — "3 of 5 request changes" is what routes a decision. The per-lens lines say *why* each one
    landed there, so a reader acting on the review does not have to open four persona files to learn
    that one approved for a different reason than another. A clause past the display cap is cut with
    its length and the file that holds the rest, because a silently shortened reason reads as complete.

    A run with no tally still emits the section when a lens was skipped or never finished: the reader
    of `REVIEW.md` needs those names, and "no lens was asked" is a different, worse fact than "every
    lens approved" — which is why the tally alone cannot decide whether the section appears.
    """
    assessed = rows.get("assessed") or {}
    unavailable = rows.get("unavailable") or {}
    if not (assessed or unavailable):
        return ""
    by_word: dict[str, list[str]] = {}
    for persona, (word, _clause) in assessed.items():
        by_word.setdefault(word, []).append(persona)
    tally = [""]
    for word in ASSESSMENT_ORDER:
        names = by_word.pop(word, [])
        if names:
            tally.append(f"- **{word}** — {', '.join(sorted(names))}")
    for word in sorted(by_word):
        tally.append(f"- **{word}** — {', '.join(sorted(by_word[word]))}")
    if unavailable:
        named = ", ".join(f"{name} ({outcome})" for name, outcome in sorted(unavailable.items()))
        tally.append(f"- no assessment — {named}")
    if assessed:
        tally.append("")
    parts = [Section(ASSESSMENT_HEADING, "".join(f"{line}\n" for line in tally))]
    if assessed:
        reasons = [f"- **{persona}** — {assessed[persona][0]}: {clause_text(persona, assessed[persona][1])}" for persona in sorted(assessed)]
        parts.append(Section(LENS_HEADING, "".join(f"{line}\n" for line in reasons)))
    return render_round_trip(parts)


def clause_text(persona: str, clause: str, limit: int = CLAUSE_DISPLAY_MAX) -> str:
    """One lens's reason, shortened only when it has to be, and never without saying so.

    The clause is the evidence a reader weighs, so it is reproduced as written. Past the cap it is cut
    at a word boundary with the remaining length and the file that holds the whole line, because a
    reason that ends mid-sentence with no marker is indistinguishable from one the persona wrote short.
    """
    text = " ".join(clause.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:—-")
    return f"{cut}… (+{len(text) - len(cut)} chars; see `{persona}.out.md`)"


def score_suffix(finding: Finding) -> str:
    """` · 4` when the finding carries a score, empty when it was written before the field existed.

    Empty rather than a placeholder: a historical review has no score to show, and printing ` · ?`
    would claim the reviewer was asked and said nothing.
    """
    return "" if finding.confidence is ABSENT else f" · {finding.confidence}"


def label_with_score(finding: Finding) -> str:
    """The label and its score as one bracketed token, which is how every report line carries it."""
    return f"[{finding.label}{score_suffix(finding)}]"


def headline(word: Verdict | Literal[""], findings: list[Finding]) -> str:
    """The first line a reader sees: the outcome and how many emitted findings carry each label, worst first. It never
    starts with `Verdict:`, so `verdict_word` keeps reading the footer."""
    emitted = [f for f in findings if f.is_emitted()]
    if not word:
        return ""
    counts = [f"{sum(f.label == label for f in emitted)} {label}" for label in dict.fromkeys(f.label for f in emitted)]
    return f"**{word}**: {', '.join(counts)}" if counts else f"**{word}**: no findings"


def footer(word: Verdict | Literal[""], head: str) -> str:
    """The decision block persisted last: the verdict and reviewed commit when available."""
    lines: list[str] = []
    if word:
        lines.insert(0, f"Verdict: {word}")
    if head:
        lines.append(f"Reviewed at: {head}")
    return "\n".join(lines)


def with_reviewers(body: str, lines: tuple) -> str:
    """`body` with `lines` at the end of its `### Reviewers` section, which is added last when absent."""
    if not lines:
        return body
    text = body.rstrip("\n").split("\n")
    starts = [found.line for found in atx_headings(body)]
    start = next((number for number in starts if text[number].rstrip() == REVIEWERS_HEADING), None)
    if start is None:
        return render_joined([Section("", body.rstrip("\n") + "\n"), Section(REVIEWERS_HEADING, "\n".join(lines) + "\n")], "\n")
    end = next((number for number in starts if number > start), len(text))
    while end > start + 1 and not text[end - 1].strip():
        end -= 1
    return "\n".join([*text[:end], *lines, *text[end:]]) + "\n"
