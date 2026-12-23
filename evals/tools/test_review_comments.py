#!/usr/bin/env python3
"""Paste-ready review comments and dropped-finding records.

Gaps this suite pins, from one measured PR review:

- The protocol ended at `report.md`, so turning findings into comments on someone else's PR meant
  hand assembly: re-wording each one, choosing the anchor, and re-deciding that posting is external
  state. `comments.md` now carries one body per anchor and never posts.
- Three legitimate nits were dropped to stay inside the nit budget and left no artifact, so a
  reviewer could not tell whether theirs had been seen. `dropped` now lands in `DROPPED.md`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from review_fixture import ANSWERED

from crew.core.review.review_findings import read_findings
from crew.core.review.review_pr_plan import review_comments
from crew.core.review.review_report import Persist, Persisted, persist_review
from crew.lib.cli import ToolError

HEAD = "0123456789abcdef0123456789abcdef01234567"


def pr_persist(directory: Path, report: Path) -> Persisted:
    """`persist_review` of a PR review over the directory's consolidation.json."""
    findings = read_findings(directory / "consolidation.json")
    return persist_review(Persist(directory, report.read_text(), findings, "pr", [], ["attack", "core"], HEAD))


def finding(**overrides: object) -> dict:
    """A verified attention finding at a PR head, with the excerpt the PR-head gate requires."""
    record = {"title": "Status is published twice", "label": "attention", "file": "a.ts", "line": 12,
              "disposition": "patch", "kind": "correctness", "confidence": 4,
              "verified": True, "evidence": "a.ts:12@0ec93ba",
              "validation": "read a.ts:10-20; both branches call publish",
              "excerpt": "if (changed) {\n  publish(event);\n}"}
    for key, value in overrides.items():
        if value is None:
            record.pop(key, None)
        else:
            record[key] = value
    return record


@pytest.fixture(autouse=True)
def reviews_home(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Persist writes only under `~/.agent/reviews`: each test's runs live under its own HOME."""
    monkeypatch.setenv("HOME", str(tmp))


def review_dir(tmp: Path, findings: list[dict]) -> Path:
    """A PR-shaped review directory: personas present, findings consolidated."""
    directory = tmp / ".agent" / "reviews" / "review-root" / "ts"
    directory.mkdir(parents=True)
    for persona in ("attack", "core"):
        (directory / f"{persona}.in.md").write_text("in")
        (directory / f"{persona}.out.md").write_text(ANSWERED)
    (directory / "consolidation.json").write_text(json.dumps({"findings": findings}))
    return directory


def test_a_missing_comment_body_is_refused_until_passed(tmp: Path) -> None:
    """A finding with no drafted wording is named and no partial file is written; a body passed by fingerprint is
    recorded and renders."""
    directory = review_dir(tmp, [finding(comment=None, fingerprint="f1")])
    with pytest.raises(ToolError, match="no comment drafted for: Status is published twice"):
        review_comments(directory)
    assert not (directory / "comments.md").exists()
    assert review_comments(directory, bodies={"f1": "nit: could this reuse the helper?"}).drafted == 1
    assert "nit: could this reuse the helper?" in (directory / "comments.md").read_text()


def test_persist_drafts_comments_for_a_pr_review(tmp: Path) -> None:
    """A PR review writes comments.md beside its report, and a self-review does not."""
    directory = review_dir(tmp, [finding(comment="Does this publish twice?")])
    report = tmp / "report.md"
    report.write_text("## Review: PR — one finding\n\n"
                      "1. [attention · 4] **`a.ts:12`** — Status is published twice\n\n"
                      "Verdict: WARN — one real duplication.\n")
    assert pr_persist(directory, report).comments.endswith("comments.md")
    assert (directory / "comments.md").is_file()


def test_prose_fix_and_exact_github_suggestion_render_as_distinct_fields(tmp: Path) -> None:
    """Prose direction is readable guidance; only the exact code replacement gets GitHub's suggestion fence."""
    directory = review_dir(
        tmp,
        [
            finding(
                comment="The caller can receive no rows.",
                fix="return early when the list is empty.",
                suggestion="if (!rows.length) return;",
                evidence="src/helper.ts:3@abc1234",
                excerpt="\n  helper line\n    nested line\n",
            ),
            # A suggestion that arrives fenced renders one `suggestion` block, never its language tag.
            finding(title="Second", file="b.ts", comment="Same shape here.", suggestion="```ts\nconst x = 1;\n```"),
        ],
    )
    review_comments(directory)
    text = (directory / "comments.md").read_text()
    assert "Fix: return early when the list is empty." in text, text
    assert "```suggestion\nif (!rows.length) return;\n```" in text, text
    assert "Verified lines from `src/helper.ts:3`:\n\n```\n  helper line\n    nested line\n```" in text, "the excerpt keeps its first line's indent"
    assert text.index("Fix:") < text.index("```suggestion"), text
    assert "```ts" not in text, "a language tag inside `suggestion` would demote the block"
    assert text.count("```suggestion") == 2, text


@pytest.mark.parametrize("suggestion", ["  \n\t\n"])
def test_no_replacement_renders_no_fence(suggestion: str, tmp: Path) -> None:
    """Whitespace is no replacement to commit: an empty fence offers a one-click deletion."""
    directory = review_dir(tmp, [finding(comment="Your call which way the value moves.", suggestion=suggestion)])
    review_comments(directory)
    assert "```suggestion" not in (directory / "comments.md").read_text()


def test_a_clean_pr_review_still_writes_the_file(tmp: Path) -> None:
    """No findings is a result. Step 8 reports this path, so a clean review must produce the file."""
    directory = review_dir(tmp, [])
    report = tmp / "report.md"
    report.write_text("## Review: PR #1 — nothing to fix\n")
    assert pr_persist(directory, report).comments
    text = (directory / "comments.md").read_text()
    assert "No comments were drafted for this review." in text, text


def test_findings_without_bodies_do_not_claim_a_clean_review(tmp: Path, capsys: pytest.CaptureFixture) -> None:
    """A body-less PR review must not read as finished: the file is the deliverable, and "none drafted" is a lie."""
    directory = review_dir(tmp, [finding(comment=None)])
    report = tmp / "report.md"
    report.write_text("## Review: PR #1 — one finding\n\n"
                      "1. [attention · 4] **`a.ts:12`** — Status is published twice\n\n"
                      "Verdict: WARN — one real duplication.\n")
    assert pr_persist(directory, report).comments_missing and (directory / "REVIEW.md").is_file()
    assert not (directory / "comments.md").exists()
    warned = capsys.readouterr().err
    assert "no comment drafted for 1 finding(s)" in warned and "review-comments" in warned, warned


def test_dropped_findings_are_recorded_not_lost(tmp: Path) -> None:
    """A finding cut in consolidation lands in DROPPED.md, apart from the deferred list."""
    directory = review_dir(tmp, [
        finding(title="Deferred thing", label="attention", disposition="defer"),
        finding(title="Cut nit", label="nit", disposition="dropped", comment=None,
                reason="budget: 12 candidates for 4 slots"),
    ])
    report = tmp / "report.md"
    report.write_text("## Review: PR — one finding\n")
    result = pr_persist(directory, report)
    owner = directory.parent
    dropped = (owner / "DROPPED.md").read_text()
    assert "Cut nit" in dropped and "budget: 12 candidates for 4 slots" in dropped
    deferred = (owner / "DEFERRED.md").read_text()
    assert "Deferred thing" in deferred
    assert "Cut nit" not in deferred
    assert result.dropped == 1 and result.deferred == 1
