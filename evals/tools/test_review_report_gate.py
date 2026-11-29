#!/usr/bin/env python3
"""What `persist_review` writes around the report `review-finish` rendered: the footer (derived verdict, next step,
reviewed commit), the lenses' assessments read from their crew-reply blocks, and the two runs that must never be
gated: one with no findings and one with no head.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from crew.core.review.review_models import to_finding
from crew.core.review.review_report import Persist, persist_review

ROOT = Path(__file__).resolve().parents[2]


def local_commit() -> str:
    """A commit this checkout really contains, which a non-PR head must resolve to."""
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def reply(word: str = "approve", clause: str = "the change does what its spec measures") -> str:
    return f"Prose.\n\n```crew-reply\n{json.dumps({'assessment': {'word': word, 'clause': clause}, 'findings': []})}\n```\n"


def attention() -> dict:
    return {"title": "Guard missing", "label": "attention", "file": "a.ts", "line": 3, "disposition": "patch", "kind": "correctness",
            "confidence": 4, "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9; the guard is absent"}


def persist(tmp: Path, payload: list[dict] | None, replies: dict[str, str] | None = None, **request: object) -> str:
    """Persist one rendered report and return the task's REVIEW file; `payload=None` is a run with no findings."""
    directory = tmp / "task" / "review" / "ts"
    directory.mkdir(parents=True)
    replies = replies or {"adversarial": reply()}
    for persona, text in replies.items():
        (directory / f"{persona}.in.md").write_text("in")
        (directory / f"{persona}.out.md").write_text(text)
    findings = None if payload is None else [to_finding(finding, index) for index, finding in enumerate(payload, 1)]
    done = persist_review(Persist(directory, "## Review: changes\n", findings, files=["a.ts"], personas=list(replies), **request))  # type: ignore[arg-type]
    return Path(done.review).read_text()


def test_the_footer_closes_the_report(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The last three lines are the decision: verdict, next step, and the reviewed commit, checked in the reviewed
    checkout `root` even when the process runs outside any repository."""
    head = local_commit()
    monkeypatch.chdir(tmp)
    lines = [line for line in persist(tmp, [attention()], head=head, root=str(ROOT)).splitlines() if line]
    assert lines[-3] == "Verdict: WARN" and lines[-2].startswith("> Next: ") and lines[-1] == f"Reviewed at: {head}", lines[-4:]


def test_finish_defaults_to_the_head_of_the_recorded_checkout(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finish's default head is the HEAD of the checkout prepare recorded, never the process cwd's; none recorded refuses."""
    from crew.core.review.review_flow import reviewed_head

    monkeypatch.chdir(tmp)
    full = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    assert reviewed_head(tmp, "self", "", str(ROOT)) == full
    with pytest.raises(ValueError, match="records no checkout"):
        reviewed_head(tmp, "self", "", "")
    with pytest.raises(ValueError, match="cannot read HEAD in the recorded checkout .*gone: "):
        reviewed_head(tmp, "self", "", str(tmp / "gone"))


def test_a_run_without_head_omits_the_reviewed_line_and_next_overrides_the_default(tmp: Path) -> None:
    text = persist(tmp, [], next="run `crew log`.")
    assert "Verdict: PASS" in text and "> Next: run `crew log`." in text and "Reviewed at:" not in text


def test_a_head_that_is_not_a_commit_is_rejected(tmp: Path) -> None:
    with pytest.raises(ValueError, match="is not a commit in"):
        persist(tmp, [], head="0ec93ba", root=str(ROOT))


def test_a_head_without_a_recorded_checkout_is_refused(tmp: Path) -> None:
    """A non-PR head is checked in the reviewed checkout; with none recorded there is nowhere to check it."""
    with pytest.raises(ValueError, match="records no checkout"):
        persist(tmp, [], head=local_commit())


def test_a_run_without_findings_is_never_rejected(tmp: Path) -> None:
    """Spec and idea reviews persist with no findings beside them; nothing to compare is not a mismatch."""
    persist(tmp, None, mode="spec")
    assert (tmp / "task" / "REVIEW.spec.md").is_file()


@pytest.mark.parametrize(("clause", "needle"), [
    ("bounds the symptom, not the loop the spec measured", "- **adversarial** — request-changes: bounds the symptom"),
    (" ".join(["word"] * 300), "see `adversarial.out.md`"),
], ids=["the report carries the lens's reason", "an overlong clause is cut with its remainder reported"])
def test_the_assessment_comes_from_the_block(tmp: Path, clause: str, needle: str) -> None:
    text = persist(tmp, [], replies={"adversarial": reply("request-changes", clause), "architecture": reply()})
    assert "### Assessment of the change" in text and "**request-changes** — adversarial" in text and needle in text, text
    assert "- **architecture** — approve: the change does what its spec measures" in text
