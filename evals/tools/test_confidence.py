#!/usr/bin/env python3
"""The per-finding confidence score: its gate, its outcome record, and how duplicates and deferrals keep it.

Confidence was removed once on the reasoning that nothing gated on it, which was wrong in one way:
it was ungated but read. This suite pins the replacement: a 1-5 score per finding, a floor for
anything the review asks the author to act on, and an outcome record that keeps the score a decision
was made under.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from cli_runner import run as cli
from review_fixture import ANSWERED

from crew.core.review.review_findings import normalize_findings, read_findings
from crew.core.review.review_records import decisions
from crew.core.review.review_report import Persist, Persisted, persist_review

ROOT = Path(__file__).resolve().parents[2]
AGENT_TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"


def base(**overrides: object) -> dict:
    """A complete `attention` finding at confidence 4; overrides replace or drop a field."""
    finding = {"title": "Guard missing", "label": "attention", "file": "a.ts", "line": 3,
               "disposition": "patch", "verified": True, "evidence": "a.ts:3",
               "kind": "correctness", "confidence": 4,
               "validation": "read a.ts:1-9; the guard is absent"}
    for key, value in overrides.items():
        if value is None:
            finding.pop(key, None)
        else:
            finding[key] = value
    return finding


def normalize(tmp: Path, payload: list[dict]) -> dict:
    """`normalize_findings` over `payload`, as the JSON `review-finish` writes; ValueError when a gate refuses."""
    source = tmp / "candidates.json"
    source.write_text(json.dumps(payload))
    return normalize_findings(read_findings(source), []).to_json()


@pytest.fixture(autouse=True)
def reviews_home(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Persist writes only under `~/.agent/reviews`: each test's runs live under its own HOME."""
    monkeypatch.setenv("HOME", str(tmp))


def run_path(tmp: Path) -> Path:
    return tmp / ".agent" / "reviews" / "task" / "ts"


def review_dir(tmp: Path) -> Path:
    """A review directory that already satisfies the persona gate."""
    directory = run_path(tmp)
    directory.mkdir(parents=True)
    (directory / "adversarial.in.md").write_text("in")
    (directory / "adversarial.out.md").write_text(ANSWERED)
    return directory


def persist(tmp: Path, payload: list[dict], report_text: str = "## Verdict: PASS\n") -> Persisted:
    directory = review_dir(tmp) if not run_path(tmp).exists() else run_path(tmp)
    findings = tmp / "findings.json"
    findings.write_text(json.dumps(payload))
    return persist_review(Persist(directory, report_text, read_findings(findings), "changes", ["a.ts"], ["adversarial"]))


# --- the field and its gate -------------------------------------------------


# (case, finding, texts the refusal must carry; none: accepted): the `normalize_findings` gate on the score.
NORMALIZE = [
    ("a missing score is refused, naming the bands", base(confidence=None),
     ("has no confidence", "5 confirmed", "4 strong", "3 likely", "2 uncertain", "1 suspicion")),
    ("a score outside the scale", base(confidence=6), ("invalid confidence", "integer 1-5")),
    ("attention below the floor belongs as needs more info", base(confidence=2), ("below 3", "needs more info")),
    ("a question may carry doubt", base(label="needs more info", confidence=1), ()),
    ("a raise with a recorded read reaches the floor", base(confidence=3, confidence_from=2), ()),
    ("a raise with no read", base(confidence=4, confidence_from=2, validation="   "),
     ("records no validation sentence", "from 2 to 4")),
    ("a score only ever moves up", base(confidence=2, confidence_from=4, label="needs more info"),
     ("only ever moves up",)),
    ("a pair naming one score is not a raise", base(confidence=4, confidence_from=4), ("not a raise",)),
]


@pytest.mark.parametrize("case,finding,needles", NORMALIZE, ids=[row[0] for row in NORMALIZE])
def test_the_normalize_score_gate(case: str, finding: dict, needles: tuple[str, ...], tmp: Path) -> None:
    if not needles:
        stored = normalize(tmp, [finding])["findings"][0]
        assert (stored["confidence"], stored.get("confidence_from")) == (finding["confidence"], finding.get("confidence_from"))
        return
    with pytest.raises(ValueError) as refused:
        normalize(tmp, [finding])
    assert all(n in str(refused.value) for n in needles), str(refused.value)


def test_a_probe_moves_a_score_only_with_its_evidence(tmp: Path) -> None:
    """A confirming probe may raise a score; only a refuting probe may lower one, and only off a request."""
    raised = base(confidence_from=2, probe="confirmed", validation="ran `node --test g.js`; it fails without the guard")
    assert normalize(tmp, [raised])["findings"][0]["probe"] == "confirmed"
    asking = {"label": "needs more info", "disposition": "decide", "verified": None, "evidence": None}
    lowered = base(**asking, confidence=1, confidence_from=4, probe="refuted", validation="ran `pytest`; the guard fires first")
    assert normalize(tmp, [lowered])["findings"][0]["confidence"] == 1

    def refused_with(**overrides: object) -> str:
        with pytest.raises(ValueError) as error:
            normalize(tmp, [base(**overrides)])
        return str(error.value)

    unmeasured = refused_with(**{**asking, "verified": True, "evidence": "a.ts:3"}, confidence=2, confidence_from=4)
    assert "only ever moves up" in unmeasured and "refuted" in unmeasured, unmeasured
    request = refused_with(confidence=2, confidence_from=3, probe="refuted")
    assert "refuted request is not a request" in request and "needs more info" in request, request
    for bad in ("refutes", "", 7):
        reason = refused_with(probe=bad)
        assert "invalid probe" in reason and "confirmed, inconclusive, refuted" in reason, (bad, reason)
    bare = {"label": "nit", "probe": "refuted", "verified": None, "evidence": None}
    assert "no validation sentence" in refused_with(**bare, validation=None)
    normalize(tmp, [base(**bare, validation="ran the probe; the guard fires once")])


# --- earning a score back ---------------------------------------------------


def test_a_raise_logged_as_an_outcome_needs_the_read_that_settled_it(tmp: Path) -> None:
    """The outcome journal records a score move with the same evidence a persisted finding does."""
    directory = review_dir(tmp)
    partial = run_outcome(directory, "--confidence", "5")
    assert partial.returncode == 2 and "go together" in partial.stderr, partial.stderr
    unevidenced = run_outcome(directory, "--confidence", "4", "--confidence-from", "2")
    assert unevidenced.returncode == 2 and "--validation" in unevidenced.stderr, unevidenced.stderr
    # An unchanged pair is not a move, and the gates refuse it in a finding record too.
    same = run_outcome(directory, "--confidence", "4", "--confidence-from", "4")
    assert same.returncode == 2 and "not a move" in same.stderr, same.stderr
    evidenced = run_outcome(directory, "--confidence", "4", "--confidence-from", "2",
                            "--validation", "read src/a.ts:30-50; the guard shadows the caller's", "--json")
    assert evidenced.returncode == 0, evidenced.stderr
    record = decisions(directory)["c3"]
    assert record["confidence"] == 4 and record["confidence_from"] == 2, record
    assert "guard shadows" in record["validation"], record
    # A drop needs a refuting probe and its sentence; a refuted finding cannot also be raised.
    drop = ("--confidence", "1", "--confidence-from", "4")
    sentence = ("--validation", "ran the probe; the guard fires first")
    assert "--probe refuted" in run_outcome(directory, *drop, *sentence).stderr
    refuted = run_outcome(directory, *drop, *sentence, "--probe", "refuted", "--json")
    assert refuted.returncode == 0 and decisions(directory)["c3"]["probe"] == "refuted", refuted.stderr
    assert "--validation" in run_outcome(directory, *drop, "--probe", "refuted").stderr
    assert "cannot also raise" in run_outcome(directory, "--confidence", "4", "--confidence-from", "2", *sentence, "--probe", "refuted").stderr


def test_a_duplicate_keeps_the_highest_score_in_either_order(tmp: Path) -> None:
    """Candidate order must not decide whether the run clears the floor gate."""
    low = base(persona="adversarial", confidence=2)
    high = base(persona="code-quality", confidence=5)
    for order in ([low, high], [high, low]):
        stored = normalize(tmp, order)["findings"]
        assert len(stored) == 1, stored
        assert stored[0]["confidence"] == 5, stored
        assert sorted(stored[0]["persona"]) == ["adversarial", "code-quality"], stored


def test_a_deferred_finding_is_not_appended_twice_across_a_score_change(tmp: Path) -> None:
    """Dedupe keys on the title and anchor, so history and a later raise both stay one line."""
    review_dir(tmp)
    # An entry written before the score existed: the old shape must still dedupe a newly scored line.
    (run_path(tmp).parent / "DEFERRED.md").write_text(
        "- [2026-11-01] [attention] Old bug — `a.ts:3` — pre-existing\n")
    deferred = base(title="Old bug", disposition="defer", verified=None, evidence=None,
                    validation=None, confidence=2)
    raised = {**deferred, "confidence": 4, "confidence_from": 2,
              "validation": "read a.ts:1-9; the guard is absent"}
    persist(tmp, [raised], "## Review: changes\n")
    lines = (run_path(tmp).parent / "DEFERRED.md").read_text().splitlines()
    assert len(lines) == 1, lines
    assert "[attention · 4]" not in lines[0], "the legacy line is left as written, not rewritten"


def run_outcome(review_dir: Path, *extra: str) -> subprocess.CompletedProcess:
    """One decision on `c3`; `extra` is `--field value` pairs of it, and a trailing `--json`."""
    pairs = [item for item in extra if item != "--json"]
    moved = {name[2:].replace("-", "_"): int(value) if value.isdigit() else value for name, value in zip(pairs[::2], pairs[1::2], strict=True)}
    decision = {"fingerprint": "c3", "persona": "adversarial", "label": "attention", "outcome": "fixed", "reason": "applied", **moved}
    flags = ["--json"] if "--json" in extra else []
    return cli(AGENT_TOOL, "review-record-outcome", "--review-dir", str(review_dir), "--decisions", json.dumps(decision), *flags)
