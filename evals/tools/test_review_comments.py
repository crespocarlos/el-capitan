#!/usr/bin/env python3
"""Paste-ready review comments, dropped-finding records, and the layer-reply parse gate.

Three gaps this suite pins, all from one measured PR review:

- The protocol ended at `report.md`, so turning findings into comments on someone else's PR meant
  hand assembly: re-wording each one, choosing the anchor, and re-deciding that posting is external
  state. `comments.md` now carries one body per anchor and never posts.
- Three legitimate nits were dropped to stay inside the nit budget and left no artifact, so a
  reviewer could not tell whether theirs had been seen. `dropped` now lands in `DROPPED.md`.
- `reviewer-layers` emitted a stray comma inside its fenced block; coverage only failed later, or
  not at all when the block was hand-repaired before writing. `check-map` parses it first.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from review_fixture import ANSWERED

from crew.core.review.review_findings import normalize_findings, read_findings
from crew.core.review.review_layers import write_map
from crew.core.review.review_pr_plan import review_comments
from crew.core.review.review_report import Persist, Persisted, persist_review
from crew.lib.cli import ToolError

HEAD = "0123456789abcdef0123456789abcdef01234567"
RENDERED = Path(__file__).resolve().parent / "fixtures" / "render"  # outputs pinned byte for byte


def pr_persist(directory: Path, report: Path) -> Persisted:
    """`persist_review` of a PR review over the directory's consolidation.json."""
    findings = read_findings(directory / "consolidation.json")
    return persist_review(Persist(directory, report.read_text(), findings, "pr", [], ["adversarial", "code-quality"], HEAD))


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
    for persona in ("adversarial", "code-quality"):
        (directory / f"{persona}.in.md").write_text("in")
        (directory / f"{persona}.out.md").write_text(ANSWERED)
    (directory / "consolidation.json").write_text(json.dumps({"findings": findings}))
    return directory


DRAFTED = [
    finding(comment="Does this publish twice when the status is already set?"),
    finding(title="Silent skip", file="b.ts", line=4, label="blocking", evidence="b.ts:4@0ec93ba", excerpt=None,
            comment="This drops the event when the rule is gone.", suggestion="```ts\nsend(event);\n```"),
]


@pytest.mark.parametrize(("findings", "head", "golden"), [(DRAFTED, "0ec93baa", "comments.md"), ([], "", "comments-none.md")])
def test_comments_are_drafted_per_anchor_and_never_posted(findings: list[dict], head: str, golden: str, tmp: Path) -> None:
    """`comments.md` as committed: one section per emitted comment with its verified lines, a `---` rule between two,
    and an intro saying nothing was posted; a clean review says none was drafted."""
    directory = review_dir(tmp, findings)
    assert review_comments(directory, head=head).drafted == len(findings)
    assert (directory / "comments.md").read_text() == (RENDERED / golden).read_text()


@pytest.mark.parametrize("label", ["attention", "nit"])
def test_a_missing_comment_body_is_refused_until_passed(label: str, tmp: Path) -> None:
    """A finding with no drafted wording is named and no partial file is written; a body passed by fingerprint is
    recorded and renders; a nit is worded like any other."""
    directory = review_dir(tmp, [finding(label=label, comment=None, fingerprint="f1")])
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
                excerpt="helper line",
            )
        ],
    )
    review_comments(directory)
    text = (directory / "comments.md").read_text()
    assert "Fix: return early when the list is empty." in text, text
    assert "```suggestion\nif (!rows.length) return;\n```" in text, text
    assert "Verified lines from `src/helper.ts:3`:" in text, text
    assert text.index("Fix:") < text.index("```suggestion"), text


@pytest.mark.parametrize("suggestion", [None, "  \n\t\n"])
def test_no_replacement_renders_no_fence(suggestion: str | None, tmp: Path) -> None:
    """A decision has no replacement to commit, nor is whitespace one: an empty fence offers a one-click deletion."""
    directory = review_dir(tmp, [finding(comment="Your call which way the value moves.", suggestion=suggestion)])
    review_comments(directory)
    assert "```suggestion" not in (directory / "comments.md").read_text()


def test_a_carried_suggestion_survives_a_merge(tmp: Path) -> None:
    """Two lenses flagging one defect: the one that supplied the code keeps it through the merge."""
    body = {
        "findings": [
            finding(comment="First lens.", fix="handle the empty list.", suggestion="const first = rows[0] ?? null;"),
            finding(comment="Second lens."),
        ]
    }
    directory = review_dir(tmp, [])
    (directory / "consolidation.json").write_text(json.dumps(body))
    merged = normalize_findings(read_findings(directory / "consolidation.json"), []).to_json()
    kept = [f for f in merged["findings"] if f.get("suggestion")]
    assert kept and kept[0]["suggestion"] == "const first = rows[0] ?? null;", merged
    assert kept[0]["fix"] == "handle the empty list.", merged


def test_a_suggestion_is_only_code(tmp: Path) -> None:
    """The field carries the replacement lines, so a fence or prose in it renders a broken block."""
    directory = review_dir(tmp, [
        finding(comment="Safer as ?? null.", suggestion="const first = rows[0] ?? null;"),
        finding(title="Second", file="b.ts", comment="Same shape here.",
                suggestion="```ts\nconst x = 1;\n```"),
    ])
    review_comments(directory)
    text = (directory / "comments.md").read_text()
    assert "```ts" not in text, "a language tag inside `suggestion` would demote the block"
    assert text.count("```suggestion") == 2, text


def test_a_clean_review_writes_a_file_saying_so(tmp: Path) -> None:
    """No findings is a result: the report links this path, so the file must exist."""
    directory = review_dir(tmp, [])
    assert review_comments(directory).drafted == 0
    assert "No comments were drafted for this review." in (directory / "comments.md").read_text()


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


def test_dispatch_writes_the_layer_map_and_refuses_a_hunk_left_out(tmp: Path) -> None:
    """The layer map is the reply's crew-reply block (`test_capture_all_agents.py` covers a missing or malformed one)."""
    (tmp / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}, {"id": "h2"}]}))
    layer = {"id": "a", "kind": "core", "title": "t", "explainer": "e", "review_focus": "- f", "hunks": ["h1", "h2"], "hunk_notes": {"h2": "the fix"}}
    (tmp / "layers.out.md").write_text(f"Here is the map.\n\n```crew-reply\n{json.dumps({'layers': [layer]})}\n```\n")
    write_map(tmp)
    assert json.loads((tmp / "layers.json").read_text())["layers"][0]["hunk_notes"] == {"h2": "the fix"}
    (tmp / "layers.out.md").write_text(f"```crew-reply\n{json.dumps({'layers': [{**layer, 'hunks': ['h1'], 'hunk_notes': {}}]})}\n```\n")
    with pytest.raises(ValueError, match="h2"):
        write_map(tmp)
    assert json.loads((tmp / "layers.json").read_text())["layers"][0]["hunk_notes"] == {"h2": "the fix"}, "a refused map leaves the earlier one"
    (tmp / "layers.out.md").unlink()
    write_map(tmp)  # no reply, a map already written: nothing to do
    (tmp / "layers.json").unlink()
    write_map(tmp)  # no reply, one file: prepare's one-layer map case, nothing to refuse
    (tmp / "hunks.json").write_text(json.dumps({"files": [{"path": "a"}, {"path": "b"}], "hunks": [{"id": "h1"}, {"id": "h2"}]}))
    with pytest.raises(ValueError, match="no layer map"):
        write_map(tmp)
