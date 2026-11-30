"""What a report and a persona reply carry: rendered findings, sections, degraded mark, provenance.

The score joins the label (`[attention · 4]`); the decision footer is written once from the findings.
A body that already holds a generated section is refused. The capture hook stores a reply's raw bytes beside
`<persona>.provenance.json`; persist checks its sha256 and counts agents (fewer than lenses: degraded).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.core.review.review_models import Finding
from crew.core.review.review_vocabulary import ABSENT, ASSESSMENT_ORDER, LAYERS, PROBE, SPEC_AGENTS, Mode, Verdict, canonical_personas, persona_outcome
from crew.lib.files import atomic_write, utc_stamp
from crew.lib.markdown import Section, atx_headings, render_joined, render_round_trip
from crew.lib.next_steps import next_sentence, review_step

CAP_NOTE = "The lenses were not independent agents, so the verdict is capped at WARN."
ASSESSMENT_HEADING = "### Assessment of the change"
LENS_HEADING = "#### Each lens, and why"
COVERAGE_HEADING = "### Coverage by layer"
FILES_HEADING = "### Files reviewed"
PROVENANCE_HEADING = "### Provenance"
REVIEWERS_HEADING = "### Reviewers"
# A lens's reason past this many characters is cut, its remainder reported.
CLAUSE_DISPLAY_MAX = 600
# The stage key per mode, so the footer asks the shared table for its next step instead of restating
# it. A code review branches on the verdict it just derived — `BLOCK` resolves findings first, `PASS`
# and `WARN` commit — and the other three modes each have one successor. `pr` is the one entry that
# names a person's action, because a PR review's findings go to `comments.md` and nothing is posted.
STAGE_BY_MODE: dict[str, str] = {Mode.SELF: "review", Mode.CHANGES: "review", Mode.PR: "review.pr", Mode.SPEC: "review.spec", Mode.IDEA: "review.idea"}
SCHEMA_VERSION = 1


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


def stage_key(mode: str, word: Verdict | Literal[""]) -> str:
    """The `next-steps.json` key for this mode and its verdict."""
    stage = STAGE_BY_MODE.get(mode)
    if stage is None:
        raise ValueError(f"no next-step stage for mode {mode!r}: {', '.join(sorted(STAGE_BY_MODE))}")
    return f"build.{stage}.{(word or 'pass').lower()}" if stage == "review" else f"build.{stage}"


def score_suffix(finding: Finding) -> str:
    """` · 4` when the finding carries a score, empty when it was written before the field existed.

    Empty rather than a placeholder: a historical review has no score to show, and printing ` · ?`
    would claim the reviewer was asked and said nothing.
    """
    return "" if finding.confidence is ABSENT else f" · {finding.confidence}"


def label_with_score(finding: Finding) -> str:
    """The label and its score as one bracketed token, which is how every report line carries it."""
    return f"[{finding.label}{score_suffix(finding)}]"


def footer(word: Verdict | Literal[""], head: str, mode: str, next_step: str = "", status: str = "") -> str:
    """The decision block persisted last: the verdict (none for a review without findings), the next step from
    `next-steps.json` for the reviewed task's `status` unless `next_step` overrides it, and the reviewed commit when
    there is one."""
    step = next_step or next_sentence(review_step(stage_key(mode, word), status))
    lines = [f"> Next: {step}"]
    if word:
        lines.insert(0, f"Verdict: {word}")
    if head:
        lines.append(f"Reviewed at: {head}")
    return "\n".join(lines)


@dataclass
class Trail:
    """The provenance facts a persisted report states about itself."""

    section: str = ""
    degraded: str = ""
    reviewers: tuple = ()


def hand_saved(name: str, record: dict | None) -> str:
    """The `### Reviewers` line for a reply taken from the payload's `summary`, not the transcript, or ""."""
    if record and record.get("reply_from") == "summary":
        return f"- {name}: reply is the harness's summary of the agent's output, not its transcript"
    return ""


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


def read_record(review_dir: Path, persona: str) -> dict | None:
    """The persona's provenance record, None when absent, ValueError when unreadable."""
    path = review_dir / f"{persona}.provenance.json"
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path.name} is not valid JSON ({error})") from None
    if not isinstance(record, dict) or "sha256" not in record:
        raise ValueError(f"{path.name} carries no sha256")
    return record


def agent_key(persona: str, record: dict | None) -> tuple:
    """Which agent answered: replies sharing an agent id collapse to one key."""
    if record is None or record.get("resumed") or not record.get("agent_id"):
        return ("persona", persona)
    return ("id", record["agent_id"])


def check(review_dir: Path, personas: list[str]) -> Trail:
    """Verify each saved reply's hash and say how many agents answered; ValueError on a mismatch."""
    names = canonical_personas(personas, split_commas=False)
    records = {name: read_record(review_dir, name) for name in names}
    for name, record in records.items():
        reply = review_dir / f"{name}.out.md"
        if record and hashlib.sha256(reply.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(
                f"{reply.name} does not match its provenance record (sha256 mismatch): it was edited after the hook saved it; re-dispatch the persona"
            )
    verified = [name for name, record in records.items() if record]
    legacy = [name for name in names if name not in verified]
    if not verified:
        line = "provenance: absent (legacy)"
    else:
        line = f"provenance: verified ({len(verified)} of {len(names)} replies hashed at capture)"
        if legacy:
            line += f"; absent (legacy) for {', '.join(legacy)}"
    agents = len({agent_key(name, record) for name, record in records.items()})
    degraded = banner(agents, len(names)) if agents < len(names) else ""
    reviewers = tuple(filter(None, (hand_saved(name, record) for name, record in records.items())))
    return Trail(section=f"{PROVENANCE_HEADING}\n- {line}\n", degraded=degraded, reviewers=reviewers)


def provenance_path(review_dir: Path, persona: str) -> Path:
    return review_dir / f"{persona}.provenance.json"


def saved_persona(name: str) -> str:
    """The file stem a reply is saved under: `probe`, `layers`, a crew-spec subagent's name (`SPEC_AGENTS`), or
    the canonical persona name (ValueError otherwise)."""
    if name.strip().lower() in SPEC_AGENTS:
        return name.strip().lower()
    named = name.strip().lower().removeprefix("reviewer-")
    (persona,) = [named] if named in (PROBE, LAYERS) else canonical_personas([name], split_commas=False)
    return persona


@dataclass
class Saver:
    """Who answered: the review directory, the persona, and the harness, agent and model that ran it."""

    review_dir: Path
    persona: str
    harness: str
    agent_id: str | None = None
    model: str | None = None
    resume: bool = False


def store_reply(saver: Saver, raw: bytes, nonce: str | None = None, reply_from: str | None = None) -> dict:
    """The saved reply, its record's hash and its outcome."""
    persona = saved_persona(saver.persona)
    if not saver.review_dir.is_dir():
        raise ValueError(f"no such review directory: {saver.review_dir}")
    if not raw.strip():
        raise ValueError("the reply is empty: there is nothing to save")
    target = saver.review_dir / f"{persona}.out.md"
    target.write_bytes(raw)
    record = {
        "schema_version": SCHEMA_VERSION,
        "persona": persona,
        "harness": saver.harness,
        "agent_id": saver.agent_id or None,
        "model": saver.model or None,
        "time": utc_stamp(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "resumed": saver.resume,
        "nonce": nonce,
        "source": "hook",
        **({"reply_from": reply_from} if reply_from else {}),
    }
    atomic_write(provenance_path(saver.review_dir, persona), json.dumps(record, indent=2) + "\n")
    return {"saved": str(target), "sha256": record["sha256"], "outcome": persona_outcome(target)}
