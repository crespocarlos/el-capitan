#!/usr/bin/env python3
"""`elcap review-findings` normalize and `persist_review`: their evidence gates, coverage, outcomes, probes, review dirs.

Every subcommand runs in this process through `tests/cli_runner.py`; the reply-capture hook runs under bash.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from cli_runner import launcher
from cli_runner import run as cli
from harness_hook import run as hook

from core.replies import problem, write_expect
from core.review.review_capture import no_reply
from core.review.review_close_records import review_findings, summary_comment
from core.review.review_coverage import package_problems
from core.review.review_entries import ReviewedSource, entry
from core.review.review_findings import normalize_findings, read_findings
from core.review.review_flow import candidates
from core.review.review_layers import check_coverage
from core.review.review_metrics import address_window, review_metrics
from core.review.review_models import to_finding
from core.review.review_provenance import Saver, saved_persona, store_reply
from core.review.review_report import Persist, Persisted, assessed_verdict, persist_review
from core.review.review_vocabulary import Verdict
from core.usage import dollars, measure
from lib.markdown import fill

TOOL = Path(__file__).resolve().parents[2] / "src" / "tools" / "elcap_review_findings.py"


@pytest.fixture(autouse=True)
def reviews_home(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Persist writes only under `~/.agent/reviews`: each test's runs live under its own HOME."""
    monkeypatch.setenv("HOME", str(tmp))


def run(*args: str) -> subprocess.CompletedProcess:
    return cli(TOOL, *args)


def persist(review_dir: Path, report: Path, findings: Path | str | None = None, **fields: object) -> Persisted:
    """`persist_review` over a report file and a findings file (none: a review without findings)."""
    return persist_review(Persist(review_dir, report.read_text(encoding="utf-8"), read_findings(Path(findings)) if findings else None, **fields))  # type: ignore[arg-type]


def refused(review_dir: Path, report: Path, findings: Path | str | None = None, **fields: object) -> str:
    """The reason `persist_review` refuses."""
    with pytest.raises((ValueError, OSError)) as error:
        persist(review_dir, report, findings, **fields)
    return str(error.value)


def normalized(source: Path, files: list[str] | None = None, hunks: Path | None = None, pr: bool = False) -> dict:
    """`normalize_findings` over a candidates file, as the JSON `review-finish` writes to `consolidation.json`."""
    return normalize_findings(read_findings(source), files or [], hunks, pr).to_json()


def normalize_refused(source: Path, **flags: object) -> str:
    """The reason `normalize_findings` refuses."""
    with pytest.raises(ValueError) as error:
        normalized(source, **flags)  # type: ignore[arg-type]
    return str(error.value)


def consolidate_to(source: Path, output: Path, hunks: Path | None = None) -> None:
    """`consolidation.json` from a candidates file, the step `review-finish` takes before rendering."""
    output.write_text(json.dumps(normalized(source, hunks=hunks), indent=2, sort_keys=True) + "\n")


def verb(*args: str) -> subprocess.CompletedProcess:
    """One `elcap tool` verb: `review-finish`, `review-record-outcome`."""
    return cli(TOOL.with_name("elcap_tool.py"), *args)


def answer(word: str = "approve", clause: str = "the change reads as intended and is covered", findings: list | None = None) -> str:
    """A persona's reply: a line of prose, then its elcap-reply block."""
    block = {"assessment": {"word": word, "clause": clause}, "findings": findings or []}
    return f"Nothing in my lane.\n\n```elcap-reply\n{json.dumps(block)}\n```\n"


NONE = answer()


def no_findings(tmp: Path) -> str:
    """An empty findings file: `persist` in self and changes mode requires `--findings`."""
    path = tmp / "no-findings.json"
    path.write_text("[]")
    return str(path)


LAYER = {"id": "L1", "kind": "core", "title": "L1", "explainer": "why", "review_focus": "- verify"}


def write_map(tmp: Path, known: list[str], mapping: list) -> tuple[Path, Path]:
    """Write a hunk index and a layer map, so coverage can be exercised without a real diff."""
    hunks = tmp / "hunks.json"
    hunks.write_text(json.dumps({"files": [], "hunks": [{"id": hunk_id} for hunk_id in known]}))
    layers = tmp / "layers.json"
    layers.write_text(
        json.dumps({"layers": [{**LAYER, "id": f"L{index}", "title": f"L{index}", "hunks": assigned} for index, assigned in enumerate(mapping, 1)]})
    )
    return hunks, layers


def test_normalize_canonicalizes_and_merges_duplicate_personas(tmp: Path) -> None:
    """Two lenses flagging one defect count once, and the merge loses nothing either supplied."""
    source = tmp / "candidates.json"
    source.write_text(
        json.dumps(
            [
                {
                    "title": "Missing null guard",
                    "label": "Blocking",
                    "kind": "correctness",
                    "file": "a.ts",
                    "line": 3,
                    "persona": "Reviewer-Attack",
                    "fix": "handle the empty list.",
                    "suggestion": "const first = rows[0] ?? null;",
                    "disposition": "patch",
                    "verified": True,
                    "confidence": 4,
                    "evidence": "a.ts:3@abc1234",
                    "validation": "read the caller and confirmed the guard is absent",
                },
                {
                    "title": "  missing NULL   guard ",
                    "label": "blocking",
                    "kind": "correctness",
                    "file": "a.ts",
                    "line": 3,
                    "persona": "Core",
                    "disposition": "patch",
                    "verified": True,
                    "confidence": 3,
                    "evidence": "a.ts:3@abc1234",
                    "excerpt": "const value = row.data;\nvalue.length;",
                    "validation": "read the same call site",
                    "comment": "Could this read hit a row with no data?",
                },
            ]
        )
    )
    payload = normalized(source)
    assert len(payload["findings"]) == 1 and len(payload["duplicates"]) == 1, payload
    merged = payload["findings"][0]
    assert (merged["fix"], merged["suggestion"]) == ("handle the empty list.", "const first = rows[0] ?? null;"), merged
    assert merged["excerpt"].startswith("const value"), merged
    assert merged["comment"] == "Could this read hit a row with no data?", merged
    assert merged["persona"] == ["attack", "core"], merged


def test_normalize_rejects_unknown_persona(tmp: Path) -> None:
    source = tmp / "bad.json"
    source.write_text(json.dumps([{"title": "x", "label": "nit", "persona": "nobody"}]))
    assert "unknown persona" in normalize_refused(source)


def test_persist_writes_both_reports_and_appends_deferred(tmp: Path) -> None:
    task = tmp / ".agent" / "reviews" / "task"
    review_dir = task / "2026-10-30T12-00"
    report = tmp / "report.md"
    # The report lists its one emitted finding; the deferred one is appended from JSON and is not
    # part of the numbered list a reader acts on. The gate compares the two in order.
    report.write_text("## Verdict: PASS\n\n1. [nit · 5] — Rename var\n")
    findings = tmp / "findings.json"
    findings.write_text(
        json.dumps(
            [
                {"title": "Old flaky helper", "label": "attention", "file": "b.ts", "line": 4, "disposition": "defer", "kind": "reliability", "confidence": 4},
                {"title": "Rename var", "label": "nit", "disposition": "patch", "kind": "other", "confidence": 5},
            ]
        )
    )
    # Persistence always names its personas and proves each one ran; a report with no
    # persona evidence is indistinguishable from a full review that skipped a lens.
    for persona in ("attack", "core"):
        (review_dir / f"{persona}.in.md").parent.mkdir(parents=True, exist_ok=True)
        (review_dir / f"{persona}.in.md").write_text("in")
        (review_dir / f"{persona}.out.md").write_text(NONE)
    for _ in range(2):
        result = persist(review_dir, report, findings, files=["b.ts"], personas=["attack", "core"])
    for path in (review_dir / "REVIEW.md", task / "REVIEW.md"):
        text = path.read_text()
        assert text.startswith("**PASS**: 1 nit\n\n## Verdict: PASS") and text.endswith("Verdict: PASS\n")  # headline first, footer last
        assert "### Files reviewed" not in text
    assert (review_dir / "REVIEW.md").read_text() == (task / "REVIEW.md").read_text()
    deferred = (task / "DEFERRED.md").read_text().splitlines()
    assert len(deferred) == 1 and all("Old flaky helper — `b.ts:4`" in line for line in deferred)
    assert result.deferred == 1 and result.verdict == "PASS"
    # The gates hold in spec mode too, and a gated run writes nothing.
    gated = {"title": "t", "label": "attention", "disposition": "patch", "kind": "correctness", "confidence": 4}
    findings.write_text(json.dumps([{**gated, "verified": True, "evidence": "a.ts:3"}]))
    assert "records no validation sentence" in refused(review_dir, report, findings, mode="spec", personas=["attack"])
    assert not (task / "REVIEW.spec.md").exists()


def test_persist_rejects_unexpected_review_dir(tmp: Path) -> None:
    report = tmp / "report.md"
    report.write_text("x\n")
    assert "review-dir must be" in refused(tmp / "task" / "other" / "ts", report)
    assert not (tmp / "task" / "REVIEW.md").exists()


def test_normalize_requires_verified_evidence_by_default(tmp: Path) -> None:
    """The evidence gates hold on every call."""
    source = tmp / "c.json"
    base = {"title": "t", "label": "attention", "file": "a.ts", "disposition": "patch", "kind": "correctness", "confidence": 3}
    source.write_text(json.dumps([base]))
    normalize_refused(source)
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9; the guard is absent"}]))
    normalized(source)
    # `verified: true` claims a second read; the gate requires its conclusion too, so a bare
    # boolean cannot pass as evidence of one.
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3"}]))
    assert "validation sentence" in normalize_refused(source)
    for evidence in (True, {}, "verified elsewhere", "a.ts", "src/a.ts", "a.ts:abc", " a.ts:3", "see a.ts:3", "a.ts:3abc"):
        source.write_text(json.dumps([{**base, "verified": True, "evidence": evidence, "validation": "read it"}]))
        normalize_refused(source)
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3@abc1234", "validation": "read it at the PR head"}]))
    # A finding lacking only an excerpt keeps its label.
    normalized(source)
    source.write_text(
        json.dumps([{**base, "verified": True, "evidence": "a.ts:3@abc1234", "validation": "read it at the PR head", "excerpt": "const guard = false;"}])
    )
    normalized(source)
    # A working-tree finding is re-readable from the checkout, so it needs no stored copy.
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9"}]))
    normalized(source)
    # The gate reads the first location of evidence that lists several or explains one.
    for evidence in ("a.ts:3-9; b.json:2", "a.ts:3 (the guard -> its caller)", "app/(auth)/login/page.tsx:12"):
        source.write_text(json.dumps([{**base, "verified": True, "evidence": evidence, "validation": "read a.ts:1-9"}]))
        normalized(source)
    many = [{**base, "title": f"t{i}", "label": "nit"} for i in range(8)]
    source.write_text(json.dumps(many))
    assert "cap" in normalize_refused(source)


def test_normalize_caps_nits_separately_from_total(tmp: Path) -> None:
    source = tmp / "c.json"
    ok = {"verified": True, "evidence": "a.ts:3", "file": "a.ts", "disposition": "patch", "validation": "read a.ts:1-9", "kind": "correctness", "confidence": 3}

    def write(items: list[dict]) -> Path:
        source.write_text(json.dumps(items))
        return source

    # Nits are capped on their own: even one nit over budget fails while the severity findings are
    # far under their cap. This is the regression the tiering exists to prevent, so polish cannot
    # evict severity.
    assert "cap of 4" in normalize_refused(
        write([{**ok, "title": "only", "label": "blocking"}] + [{**ok, "title": f"nit {i}", "label": "nit"} for i in range(5)])
    )

    # The budgets are independent, so both maxima can be reached at once: 12 severity findings plus
    # the 4-nits allowance, which is also the largest nit count any recorded review emitted.
    full = [{**ok, "title": f"a {i}", "label": "attention"} for i in range(12)]
    full += [{**ok, "title": f"nit {i}", "label": "nit"} for i in range(4)]
    normalized(write(full))

    # One more severity finding exceeds the non-nit cap, and the message names the constant so the
    # cap and this test cannot drift apart silently.
    assert "cap of 12" in normalize_refused(write(full + [{**ok, "title": "a 12", "label": "attention"}]))

    # Dropping a nit to make room for a severity finding is accepted: the nit budget bounds polish,
    # never severity.
    normalized(write(full[:12] + full[13:]))


def test_persist_strict_allows_a_nit_with_no_evidence(tmp: Path) -> None:
    """Step 2 requires `verified` + `evidence` of emitted blocking/attention only, so a nit may carry
    none — and the `--files` gate must not dereference a missing location.

    2026-11-18: every emitted finding went through that gate, which called `evidence.split("@")`
    unconditionally. A nit with no evidence raised AttributeError instead of persisting, and the
    traceback made it look as though strict mode *required* evidence on nits.
    """
    review_dir = tmp / ".agent" / "reviews" / "task" / "ts"
    review_dir.mkdir(parents=True)
    (review_dir / "attack.in.md").write_text("in")
    (review_dir / "attack.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n\n1. [nit · 5] — An unanchored nit\n")
    findings = tmp / "findings.json"
    findings.write_text(json.dumps([{"title": "An unanchored nit", "label": "nit", "disposition": "patch", "kind": "other", "confidence": 5}]))
    # `persist` prints no per-finding output and writes no findings file, so retention is proved at
    # `review-finish` (`normalize_findings`), which is the stage that hands `persist` its list.
    consolidated = tmp / "consolidation.json"
    consolidate_to(findings, consolidated)
    assert [f["title"] for f in json.loads(consolidated.read_text())["findings"]] == ["An unanchored nit"]
    persist(review_dir, report, consolidated, mode="changes", files=["a.ts"], personas=["attack"])
    assert (review_dir / "REVIEW.md").is_file()

    def refused_with(extra: dict) -> str:
        findings.write_text(json.dumps([{"title": "probe", "label": "nit", "disposition": "patch", "kind": "other", "confidence": 5, **extra}]))
        return refused(review_dir, report, findings, mode="changes", files=["a.ts"], personas=["attack"])

    # A malformed evidence value is a caller bug, not an absent location — reject it, do not skip it.
    for malformed in (True, {}, 7):
        assert "evidence must be a string" in refused_with({"evidence": malformed}), malformed
    # The severity rule still binds at this call site: an unverified attention finding fails here.
    findings.write_text(
        json.dumps([{"title": "An unverified attention finding", "label": "attention", "disposition": "patch", "kind": "correctness", "confidence": 4}])
    )
    assert "unverified attention finding" in refused(review_dir, report, findings, mode="changes", files=["a.ts"], personas=["attack"])


def test_persist_strict_requires_persona_artifacts(tmp: Path) -> None:
    review_dir = tmp / ".agent" / "reviews" / "task" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("x\n")
    assert "attack.in.md" in refused(review_dir, report, no_findings(tmp), personas=["attack"])
    (review_dir / "attack.in.md").write_text("in")
    (review_dir / "attack.out.md").write_text(NONE)
    persist(review_dir, report, no_findings(tmp), personas=["attack"])
    assert "comma-separated personas" in refused(review_dir, report, no_findings(tmp), personas=["attack,core"])


def test_persist_names_an_unanswered_lens_and_refuses_when_none_answered(tmp: Path) -> None:
    """A reply without a valid block is named as unanswered in the report; with no lens answering there is no review."""
    review_dir = tmp / ".agent" / "reviews" / "task" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("x\n")
    for persona, body in {"attack": NONE, "core": "Assessment: approve — prose, no block.\n"}.items():
        (review_dir / f"{persona}.in.md").write_text("in")
        (review_dir / f"{persona}.out.md").write_text(body)
    assert persist(review_dir, report, no_findings(tmp), personas=["attack", "core"]).verdict == "INCOMPLETE"
    assert "core (unanswered)" in (tmp / ".agent" / "reviews" / "task" / "REVIEW.md").read_text()
    assert "no dispatched persona answered" in refused(review_dir, report, no_findings(tmp), personas=["core"])


def test_persist_pr_mode_accepts_head_absent_from_local_repo(tmp: Path) -> None:
    """A PR review records the GitHub head SHA, which the local checkout never fetches."""
    task = tmp / ".agent" / "reviews" / "task"
    review_dir = task / "ts"
    review_dir.mkdir(parents=True)
    (review_dir / "attack.in.md").write_text("in")
    (review_dir / "attack.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Review: PR\n")
    absent = "0123456789abcdef0123456789abcdef01234567"
    persist(review_dir, report, mode="pr", head=absent, personas=["attack"])
    assert f"Reviewed at: {absent}" in (task / "REVIEW.md").read_text()
    # Non-PR modes still reject a SHA the local repository cannot resolve.
    checkout = str(Path(__file__).resolve().parents[2])
    assert "is not a commit" in refused(review_dir, report, no_findings(tmp), mode="self", head=absent, personas=["attack"], root=checkout)
    # PR mode without a head SHA is refused and writes nothing.
    (review_dir / "REVIEW.md").unlink()
    assert "requires --head" in refused(review_dir, report, mode="pr", personas=["attack"])
    assert not (review_dir / "REVIEW.md").exists()


def test_select_returns_required_personas(tmp: Path) -> None:
    from core.review.review_vocabulary import selected

    paths = [".cursor/skills/x/SKILL.md", "rules/elcap-router.mdc", "evals/a.json"]
    assert sorted(selected("changes", paths, True, False)) == ["acceptance", "conventions", "core", "impact", "prompts"]
    assert sorted(selected("pr", ["x.ts"], False, False)) == ["conventions", "core"]
    assert "prompts" in selected("changes", ["evals/reviewer/helpers.py"], False, False)
    assert "prompts" in selected("self", ["src/core/task/prompts/builder.md"], False, False)
    # Specs and ideas have no diff to derive lenses from; an empty selection would mean
    # a review could pass with no persona dispatched.
    for mode in ("spec", "idea"):
        assert sorted(selected(mode, [], False, False)) == ["acceptance", "attack", "impact"], mode


def test_persist_spec_mode_keeps_code_review(tmp: Path) -> None:
    task = tmp / ".agent" / "reviews" / "task"
    review_dir = task / "20261102"
    review_dir.mkdir(parents=True)
    (review_dir / "attack.in.md").write_text("in")
    (review_dir / "attack.out.md").write_text(NONE)
    (task / "REVIEW.md").write_text("## Verdict: PASS\n")
    report = tmp / "report.md"
    report.write_text("## Review: Spec\n")
    persist(review_dir, report, mode="spec", personas=["attack"])
    assert (task / "REVIEW.md").read_text() == "## Verdict: PASS\n"
    # A spec review persists beside the code review rather than over it, and the body it writes keeps
    # its own heading. No `--findings` was supplied, so no derived verdict is added.
    spec_text = (task / "REVIEW.spec.md").read_text()
    assert spec_text.startswith("## Review: Spec\n"), spec_text
    assert "### Files reviewed" not in spec_text
    assert (review_dir / "REVIEW.md").read_text() == spec_text
    assert "> Next:" not in spec_text
    assert "Verdict: PASS" not in spec_text, spec_text


def test_coverage_rejects_missing_duplicated_and_unknown_hunks(tmp: Path) -> None:
    """Each failure is a hunk nobody was asked to read, or one claimed twice.

    A layer map that passes validation but skips a hunk is the failure mode this gate exists
    for: the review looks complete and one part of the diff was never reviewed.
    """
    known = ["h1", "h2", "h3"]
    assert [layer.hunks for layer in check_coverage(*write_map(tmp, known, [["h1", "h2"], ["h3"]]))] == [["h1", "h2"], ["h3"]]
    cases = {
        "unassigned": [[["h1", "h2"]], "h3"],
        "duplicated": [[["h1", "h2"], ["h2", "h3"]], "both"],
        "unknown": [[["h1", "h2", "h3", "h9"]], "unknown hunk"],
        "empty layer": [[["h1", "h2", "h3"], []], "non-empty"],
        "no layers": [[], "non-empty"],
        "non-string id": [[["h1", ["h2"], "h3"]], r"hunks\[1\] must be a str"],
    }
    for mapping, needle in cases.values():
        with pytest.raises(ValueError, match=needle):
            check_coverage(*write_map(tmp, known, mapping))


def test_persist_strict_runs_coverage_only_when_layers_exist(tmp: Path) -> None:
    review_dir = tmp / ".agent" / "reviews" / "task" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n")
    (review_dir / "attack.in.md").write_text("in")
    (review_dir / "attack.out.md").write_text(NONE)
    args = (review_dir, report, no_findings(tmp))
    # No hunk index and no layer map: nothing to cover, so the gate stays out of the way.
    persist(*args, personas=["attack"])
    (review_dir / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}]}))
    (review_dir / "layers.json").write_text(json.dumps({"layers": [{**LAYER, "hunks": ["h1"]}]}))
    persist(*args, personas=["attack"])
    # An unmapped hunk must block persistence, not warn.
    (review_dir / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}, {"id": "h2"}]}))
    assert "h2" in refused(*args, personas=["attack"])
    # A layer map without an index cannot be checked at all.
    (review_dir / "hunks.json").unlink()
    assert "hunk index" in refused(*args, personas=["attack"])
    # A hunk index with no map means the pre-pass failed: persist, but say coverage was skipped.
    (review_dir / "layers.json").unlink()
    (review_dir / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}]}))
    persist(*args, personas=["attack"])
    assert "not enforced" in (tmp / ".agent" / "reviews" / "task" / "REVIEW.md").read_text()
    # The gap must reach the persisted artifact, not only stderr: a reader never sees stderr.
    assert "hunk coverage was not enforced" in (review_dir / "REVIEW.md").read_text()


def test_normalize_strict_requires_real_hunk_ids_on_emitted_findings(tmp: Path) -> None:
    hunks, _ = write_map(tmp, ["h1", "h2"], [["h1", "h2"]])
    source = tmp / "c.json"
    base = {
        "title": "t",
        "label": "attention",
        "file": "a.ts",
        "disposition": "patch",
        "verified": True,
        "evidence": "a.ts:3",
        "validation": "read a.ts:1-9",
        "kind": "correctness",
        "confidence": 4,
    }
    cases = [
        ({**base, "hunks": ["h2"]}, None),
        (base, "cites no hunk"),
        ({**base, "hunks": ["h9"]}, "unknown hunk"),
        ({**base, "hunks": "h1"}, "list of hunk ids"),
        ({**base, "label": "nit"}, None),
        ({**base, "disposition": "defer"}, None),
    ]
    for finding, message in cases:
        source.write_text(json.dumps([finding]))
        if message is None:
            normalized(source, hunks=hunks)
        else:
            assert message in normalize_refused(source, hunks=hunks), finding
    # Without an index there is nothing to check against, so unanchored findings still pass.
    source.write_text(json.dumps([base]))
    normalized(source)
    # Duplicates merge their hunks, and each is validated before deduplication, so a malformed one cannot disappear.
    base = {**base, "persona": ["attack"]}
    source.write_text(json.dumps([{**base, "hunks": ["h1"]}, {**base, "persona": ["core"], "hunks": ["h2", "h1"]}]))
    merged = normalized(source, hunks=hunks)["findings"][0]
    assert merged["hunks"] == ["h1", "h2"]
    assert merged["persona"] == ["attack", "core"]
    source.write_text(json.dumps([{**base, "hunks": ["h1"]}, {**base, "hunks": "h2"}]))
    assert "list of hunk ids" in normalize_refused(source, hunks=hunks)


SPEC = """# Spec
## Status
IMPLEMENTING
## Summary
Make the parser reject an empty token instead of returning null.
## Acceptance criteria
- [ ] parse("") raises EmptyTokenError
## Tasks
- [ ] Task 1: add EmptyTokenError to src/parser/errors.ts and export it
- [ ] Task 2: throw it from parseToken in src/parser/parse.ts before lookup
```md
## Tasks inside a fence is quoted, not a section
```
## Hints
- The lexer already strips whitespace before parseToken sees the token text
"""


def test_spec_for_keeps_builder_sections_for_acceptance_only() -> None:
    from core.review.review_coverage import spec_for

    assert spec_for("acceptance", SPEC) == SPEC
    other = spec_for("attack", SPEC)
    assert "## Acceptance criteria" in other and 'parse("") raises' in other
    assert "Task 1" not in other and "lexer already strips" not in other
    assert "Tasks and Hints omitted" in other


def test_markdown_fences_include_list_nested_and_tilde_blocks() -> None:
    from lib.markdown import blank_fences, fence, fenced_blocks

    body = "```bash\nx\n```"
    assert fenced_blocks(fence(body, "markdown")) == [f"{body}\n"]
    text = "- step\n  ```gates\n  a: b\n  ```\n~~~\nx\n~~~\nIssue: #1\n"
    assert fenced_blocks(text) == ["a: b\n", "x\n"] and fenced_blocks(text, "gates") == ["a: b\n"]
    assert fenced_blocks("~~~\nstray opener\n```gates\na: b\n```\n", "gates") == ["a: b\n"]
    blanked = blank_fences(text)
    assert "a: b" not in blanked and blanked.splitlines()[-1] == "Issue: #1"
    assert len(blanked) == len(text) and blanked.count("\n") == text.count("\n")


def test_markdown_a_lone_carriage_return_keeps_line_numbers() -> None:
    from lib.markdown import blank_fences, headings, sections

    text = "# T\n\n```\nA\rB\n```\n\n## Tasks\nbody\n\n## Next\nx\n"
    assert headings(text) == ["# T", "## Tasks", "## Next"]
    assert [part.heading for part in sections(text)] == ["", "## Tasks", "## Next"]
    blanked = blank_fences(text)
    assert len(blanked) == len(text) and "A\rB" not in blanked and blanked.replace(" ", "") == "#T\n\n\n\n\n\n##Tasks\nbody\n\n##Next\nx\n"


@pytest.mark.parametrize("text", ["```\nstray opener\n## Later\n[NEEDS CLARIFICATION: which API?]\n"], ids=["unclosed"])
def test_markdown_a_fence_run_to_the_end_hides_nothing(text: str) -> None:
    from lib.markdown import blank_fences, fence_lines, fenced_blocks, headings, lines_of, sections

    marker = next(number for number, line in enumerate(lines_of(text)) if "NEEDS" in line)
    assert "[NEEDS CLARIFICATION" in blank_fences(text) and marker not in fence_lines(text)
    assert not any("NEEDS" in body for body in fenced_blocks(text))
    assert headings(text) == ["## Later"] and sections(text)[-1].heading == "## Later"


CONTRACT_READS = "## Finding things in the codebase\n\nStop calling tools at your budget.\n\n"


def write_packages(tmp: Path, packages: dict[str, str]) -> Path:
    """Packages carrying both contract parts, as the assembler leaves them."""
    task = tmp / ".agent" / "reviews" / "task"
    review_dir = task / "20261118150000"
    review_dir.mkdir(parents=True)
    for persona, text in packages.items():
        (review_dir / f"{persona}.in.md").write_text(CONTRACT_READS + text)
    return review_dir


def check_packages(review_dir: Path, *personas: str, mode: str = "self") -> subprocess.CompletedProcess:
    """The package rules `review-dispatch` applies before any prompt goes out: exit 1 with the problems, else 0."""
    from core.review.review_coverage import package_problems

    found = package_problems(review_dir, list(personas), mode)
    return subprocess.CompletedProcess([], 1 if found else 0, "", "; ".join(found))


def test_check_packages_rejects_generated_hunks_and_persist_strict_agrees(tmp: Path) -> None:
    lock = "diff --git a/yarn.lock b/yarn.lock\n--- a/yarn.lock\n+++ b/yarn.lock\n@@ -1 +1 @@\n-a\n+b\n"
    review_dir = write_packages(tmp, {"attack": lock})
    (review_dir / "hunks.json").write_text(
        json.dumps({"files": [{"path": "yarn.lock", "generated": True, "hunkIds": ["h1"]}], "hunks": [{"id": "h1", "file": "yarn.lock"}]})
    )
    result = check_packages(review_dir, "attack")
    assert result.returncode == 1 and "generated file yarn.lock" in result.stderr
    (review_dir / "attack.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n")
    # A directory packaged before package.diff existed is not held to the package rules.
    persist(review_dir, report, no_findings(tmp), personas=["attack"])
    (review_dir / "package.diff").write_text("")
    assert "generated file yarn.lock" in refused(review_dir, report, no_findings(tmp), personas=["attack"])
    collapsed = lock.split("@@")[0] + "# yarn.lock: likely generated, +1/-1 lines omitted (h1)\n"
    (review_dir / "attack.in.md").write_text(collapsed)
    assert check_packages(review_dir, "attack").returncode == 0
    # A git-quoted header path is matched too.
    (review_dir / "attack.in.md").write_text(CONTRACT_READS + 'diff --git "a/lock files/yarn.lock" "b/lock files/yarn.lock"\n@@ -1 +1 @@\n-a\n+b\n')
    (review_dir / "hunks.json").write_text(
        json.dumps(
            {
                "files": [{"path": "lock files/yarn.lock", "byName": True, "generated": True, "hunkIds": ["h1"]}],
                "hunks": [{"id": "h1", "file": "lock files/yarn.lock"}],
            }
        )
    )
    result = check_packages(review_dir, "attack")
    assert result.returncode == 1 and "generated file lock files/yarn.lock" in result.stderr


def test_check_packages_requires_exact_deleted_file_notes(tmp: Path) -> None:
    review_dir = write_packages(tmp, {"attack": "diff --git a/removed.txt b/removed.txt\n"})
    (review_dir / "hunks.json").write_text(
        json.dumps({"files": [{"path": "removed.txt", "status": "deleted", "hunkIds": ["h1"]}], "hunks": [{"id": "h1", "file": "removed.txt", "deletions": 2}]})
    )
    cases = {
        "": "is missing deletion note",
        "# removed.txt: deleted, -2 lines omitted (h1); read it only if it matters\n"
        "# removed.txt: deleted, -2 lines omitted (h1); read it only if it matters\n": "duplicate deletion note",
        "# removed.txt: deleted, -2 lines omitted (h1)\n": "unknown or malformed file <malformed>",
        "# removed.txt: deleted, -1 lines omitted (h1); read it only if it matters\n": "mismatched deletion note",
        "# removed.txt: deleted, -2 lines omitted (h1); read it only if it matters\n": None,
    }
    for note, expected in cases.items():
        (review_dir / "attack.in.md").write_text(CONTRACT_READS + "diff --git a/removed.txt b/removed.txt\n" + note)
        errors = package_problems(review_dir, ["attack"], "self")
        if expected is None:
            assert not errors, errors
        else:
            assert any(expected in error for error in errors), (note, errors)
    # Prose resembling a note is not one, and a sliced package needs notes only for deleted files it carries.
    note = "# removed.txt: deleted, -2 lines omitted (h1); read it only if it matters\n"
    (review_dir / "attack.in.md").write_text(CONTRACT_READS + "# status: deleted records are purged\ndiff --git a/removed.txt b/removed.txt\n" + note)
    assert package_problems(review_dir, ["attack"], "self") == []
    (review_dir / "attack.in.md").write_text(CONTRACT_READS + "diff --git a/src/code.py b/src/code.py\n")
    assert package_problems(review_dir, ["attack"], "self") == []


def test_check_packages_refuses_a_run_with_no_package(tmp: Path) -> None:
    review_dir = write_packages(tmp, {"attack": "clean"})
    assert check_packages(review_dir, "attack", "core").returncode == 0
    empty = check_packages(review_dir, "impact")
    assert empty.returncode == 1 and "no <persona>.in.md found" in empty.stderr


def test_kind_is_required_at_normalize_validated_and_normalized(tmp: Path) -> None:
    """The `kind` field's rules, and the requirement the 2026-11-22 measurement added.

    Absence was legal because every recorded review predates the field; measured, that exemption
    cost the whole axis — 713 of 719 findings carried no `kind`. It is now required, padding and
    case are normalized rather than rejected, a
    typo is refused with the vocabulary named, and `kind` stays out of the fingerprint so
    re-classifying a finding cannot create a second one.
    """
    source = tmp / "c.json"
    base = {"title": "t", "label": "nit", "file": "a.ts", "disposition": "patch", "confidence": 5}

    def write(payload: list[dict]) -> Path:
        source.write_text(json.dumps(payload))
        return source

    missing = normalize_refused(write([base]))
    assert "has no kind" in missing, "an absent kind is no longer legal"
    from core.review.review_vocabulary import KINDS

    for value in sorted(KINDS):
        assert value in missing, f"the rejection must name {value}: {missing}"
    assert normalized(write([{**base, "kind": "  Security "}]))["findings"][0]["kind"] == "security"
    assert "invalid kind" in normalize_refused(write([{**base, "kind": "securty"}]))
    # Identity is the defect, not its classification: same file, label and title means one finding.
    plain = normalized(write([{**base, "kind": "other"}]))["findings"][0]["fingerprint"]
    classified = normalized(write([{**base, "kind": "security"}]))["findings"][0]["fingerprint"]
    rescored = normalized(write([{**base, "kind": "other", "confidence": 3}]))["findings"][0]["fingerprint"]
    assert plain == classified == rescored


RAW_REPLY = NONE


def provenance_review(tmp: Path, personas: tuple[str, ...]) -> tuple[Path, Path]:
    """A review directory with a package per persona and a clean report, ready for saved replies."""
    review_dir = tmp / ".agent" / "reviews" / "task" / "20261126000000"
    review_dir.mkdir(parents=True)
    for persona in personas:
        (review_dir / f"{persona}.in.md").write_text("package")
    report = tmp / "report.md"
    report.write_text("## Review: changes\n")
    return review_dir, report


def save_out(review_dir: Path, persona: str, text: str, agent: str | None = None, model: str | None = None, resume: bool = False) -> dict:
    """The reply stored with its provenance, as the capture hook stores it."""
    return store_reply(Saver(review_dir, persona, "cursor", agent, model, resume), text.encode())


def persist_args(review_dir: Path, report: Path, personas: tuple[str, ...], **fields: object) -> tuple[tuple, dict]:
    findings = review_dir.parent.parent / "findings.json"
    findings.write_text("[]") if not findings.exists() else None
    return (review_dir, report, findings), {"mode": "changes", "personas": list(personas), **fields}


def persist_dir(review_dir: Path, report: Path, personas: tuple[str, ...], **fields: object) -> Persisted:
    args, given = persist_args(review_dir, report, personas, **fields)
    return persist(*args, **given)


def test_a_saved_reply_keeps_its_raw_bytes_with_provenance(tmp: Path) -> None:
    """The reply passes through byte for byte; the record carries who, when and a content hash."""
    review_dir, report = provenance_review(tmp, ("attack", "core"))
    raw = RAW_REPLY.replace("\n", "\r\n")
    assert save_out(review_dir, "attack", raw, "agent-1", "m-1")["saved"] == str(review_dir / "attack.out.md")
    assert (review_dir / "attack.out.md").read_bytes() == raw.encode(), "raw bytes, not a rewrite"
    record = json.loads((review_dir / "attack.provenance.json").read_text())
    assert record["schema_version"] == 1 and record["harness"] == "cursor"
    assert record["agent_id"] == "agent-1" and record["model"] == "m-1" and record["time"]
    assert len(record["sha256"]) == 64
    save_out(review_dir, "core", RAW_REPLY)
    nulls = json.loads((review_dir / "core.provenance.json").read_text())
    assert nulls["agent_id"] is None and nulls["model"] is None, "unknown ids are null, not guessed"
    persist_dir(review_dir, report, ("attack", "core"))
    assert "provenance: verified" in (review_dir / "REVIEW.md").read_text()


def test_persist_rejects_a_reply_edited_after_its_save(tmp: Path) -> None:
    review_dir, report = provenance_review(tmp, ("attack",))
    save_out(review_dir, "attack", RAW_REPLY)
    (review_dir / "attack.out.md").write_text("Added later.\n" + RAW_REPLY)
    args, given = persist_args(review_dir, report, ("attack",))
    reason = refused(*args, **given)
    assert "sha256" in reason and "attack" in reason
    assert not (review_dir / "REVIEW.md").exists()


RESUMED = answer(clause="re-emitted in full after the resume")


def capture_hook(tmp: Path, prompt: str, agent: str, reply: str) -> subprocess.CompletedProcess:
    """Run Claude Code's SubagentStop through `elcap hook` on a fixture transcript: the dispatch prompt, then one assistant turn that hands back
    `reply`, while the payload's `last_assistant_message` only says `Handed back.`"""
    home = tmp / "home"
    if not (home / ".agent" / "bin" / "elcap").exists():
        (home / ".agent" / "bin").mkdir(parents=True, exist_ok=True)
        (home / ".agent" / "bin" / "elcap").symlink_to(launcher("elcap"))
    content = [{"type": "text", "text": "Reviewing."}, {"type": "tool_use", "name": "SubagentHandback", "input": {"message": reply}}]
    usage = {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    lines = [
        {"type": "user", "message": {"role": "user", "content": prompt}},
        {"type": "assistant", "message": {"role": "assistant", "model": "m-1", "content": content, "usage": usage}},
    ]
    path = tmp / f"{agent}-{len(list(tmp.glob('*.jsonl')))}.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    payload = {
        "hook_event_name": "SubagentStop",
        "agent_id": agent,
        "agent_type": "general-purpose",
        "agent_transcript_path": str(path),
        "last_assistant_message": "Handed back.",
    }
    return hook(home, payload)


def marker(review_dir: Path, persona: str) -> str:
    return write_expect(review_dir, saved_persona(persona))


def test_capture_hook_saves_the_reply_its_marker_names(tmp: Path) -> None:
    """The handback message is saved with the hook's harness, agent id and model; the `.expect` file stays and the
    record keeps its nonce as consumed."""
    persona, reply = "attack", RAW_REPLY
    review_dir, _ = provenance_review(tmp, (persona,))
    line = marker(review_dir, persona)
    done = capture_hook(tmp, f"{line}\n\nReview this package.", "a1", reply)
    assert done.returncode == 0 and "capture-reply: saved" in done.stdout, (done.stdout, done.stderr)
    assert (review_dir / f"{persona}.out.md").read_text() == reply
    record = json.loads((review_dir / f"{persona}.provenance.json").read_text())
    assert (record["harness"], record["agent_id"], record["model"], record["resumed"]) == ("claude-code", "a1", "m-1", False)
    assert record["nonce"] == line.split()[-1] and (review_dir / f"{persona}.expect").exists()
    assert not (review_dir / f"{persona}.unanswered").exists()
    assert json.loads((review_dir / f"{persona}.a1.usage.json").read_text())["models"]["m-1"]["input"] == 100


def test_a_captured_run_is_measured_and_priced_once_per_message(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One message spread over two lines counts its usage once, and a call repeated in a stored copy counts once; a
    failed call counts; an unpriced model gives no
    dollars rather than a cheap-looking partial sum."""
    usage = {"input_tokens": 1000, "output_tokens": 1000, "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 0}

    def line(role: str, *content: dict, **extra: object) -> dict:
        return {"type": role, "message": {"role": role, "content": list(content), **extra}}

    spent = {"id": "m1", "model": "claude-opus-5-5", "usage": usage}
    found = [
        line("assistant", {"type": "text", "text": "reading"}, **spent),
        line("assistant", {"type": "tool_use", "id": "t1", "name": "Grep", "input": {}}, **spent),
        line("user", {"type": "tool_result", "tool_use_id": "t1", "content": "boom", "is_error": True}),
        line("assistant", {"type": "tool_use", "id": "t1", "name": "Grep", "input": {}}),  # a stored copy of the request
        line("user", {"type": "tool_result", "tool_use_id": "t1", "content": "boom", "is_error": True}),
    ]
    used = measure(found)
    assert used["tools"] == {"Grep": {"calls": 1, "errors": 1, "bytes": 4}}
    assert used["turns"] == 1, "a model response counts once, however many lines or stored copies hold it"
    assert dollars(used["models"]) == pytest.approx(5.024)
    assert dollars({**used["models"], "unknown": {"input": 1}}) is None
    folder = tmp / "home" / ".agent" / "reviews" / "repo" / "r1"
    folder.mkdir(parents=True)
    for persona in ("attack", "probe"):
        (folder / f"{persona}.a1.usage.json").write_text(json.dumps({"persona": persona, **used}))
    monkeypatch.setenv("HOME", str(tmp / "home"))
    assert review_metrics().usd_per_review is None, "a review is not counted without its orchestrator"

    def said(text: str, at: str, kind: str = "", **message: object) -> dict:
        role = "user" if kind else "assistant"
        return {"type": role, "timestamp": at, "origin": {"kind": kind}, "message": {"role": role, "content": [{"type": "text", "text": text}], **message}}

    def turn(text: str, message_id: str, at: str) -> dict:
        return said(text, at, id=message_id, model="claude-opus-5-5", usage={"output_tokens": 50_000})

    session = tmp / "session.jsonl"
    lines = [
        turn("earlier work", "o0", "2000-01-01T00:00:00Z"),
        said("review it", "2000-01-01T00:00:01Z", "human"),
        turn("prepared r1", "o1", "2000-01-01T00:00:02Z"),
        said("a lens finished", "2000-01-01T00:00:03Z", "task-notification"),
        turn("the report", "o2", "2999-01-01T00:00:00Z"),
        said("thanks", "2999-01-01T00:00:01Z", "human"),
        turn("later work", "o3", "2999-01-01T00:00:02Z"),
    ]
    session.write_text("".join(json.dumps(item) + "\n" for item in lines))
    (folder / "session-transcript").write_text(f"{session}\n")
    (folder / "REVIEW.md").write_text("done\n")
    metrics = review_metrics()
    assert metrics.usd_per_review == 7.02, "the lens, plus the two turns of this review alone; the probe is outside it"
    assert [row["name"] for row in metrics.costs] == ["attack", "orchestrator", "probe"]

    def called(name: str, at: str, message_id: str, **arguments: object) -> dict:
        block = {"type": "tool_use", "id": message_id, "name": name, "input": arguments}
        spent = {"id": message_id, "model": "claude-opus-5-5", "usage": {"output_tokens": 50_000}}
        return {"type": "assistant", "timestamp": at, "message": {"role": "assistant", "content": [block], **spent}}

    lines += [
        called("Read", "2999-01-01T00:00:02.5Z", "d1", file_path="skills/address-review/SKILL.md"),
        called("mcp__elcap__review_outcomes", "2999-01-01T00:00:02.6Z", "d2", review_dir="/reviews/another-review"),
        called("mcp__elcap__review_outcomes", "2999-01-01T00:00:03Z", "a1", review_dir=str(folder)),
        turn("the fixes and the report", "a2", "2999-01-01T00:00:04Z"),
        said("thanks", "2999-01-01T00:00:05Z", "human"),
        turn("other work", "a3", "2999-01-01T00:00:06Z"),
    ]
    session.write_text("".join(json.dumps(item) + "\n" for item in lines))
    metrics = review_metrics()
    assert metrics.usd_per_review == 7.02, "the address step is not part of the review's price"
    assert {row["name"]: row["usd_per_run"] for row in metrics.costs}["address"] == 5.0, "the fixes are in it, the work after the owner's next prompt is not"


def test_a_persona_run_at_its_turn_cap_is_counted(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run with as many turns as its persona's `maxTurns` shows in `at_cap`; the cap comes from the agent file beside
    the shared contract `contract_path` finds, and without one the count is unknown, not zero."""
    from core.review import assemble_inputs

    agents = tmp / "checkout" / "agents"
    (agents / "references").mkdir(parents=True)
    monkeypatch.setattr(assemble_inputs, "contract_path", lambda: agents / "references" / "reviewer-contract.md")
    home = tmp / "home"
    reviews = home / ".agent" / "reviews"
    folder = reviews / "repo" / "r1"
    folder.mkdir(parents=True)
    spent = {"models": {"claude-opus-5-5": {"output": 1}}, "tools": {}}
    for run, turns in (("a1", 12), ("a2", 5)):
        (folder / f"attack.{run}.usage.json").write_text(json.dumps({"persona": "attack", **spent, "turns": turns}))
    (folder / "attack.a0.usage.json").write_text(json.dumps({"persona": "attack", **spent}))  # saved before turns were counted
    (folder / "explorer.a3.usage.json").write_text(json.dumps({"persona": "explorer", **spent, "turns": 2}))
    monkeypatch.setenv("HOME", str(home))
    rows = {row["name"]: row for row in review_metrics().costs}
    assert rows["explorer"]["runs"] == 1, "a recorded run of an agent the registry does not name still counts"
    row = rows["attack"]
    assert (row["runs"], row["turns_max"], row["at_cap"]) == (3, 12, None)
    (agents / "reviewer-attack.md").write_text("---\nname: reviewer-attack\nmaxTurns: 12\ntool_budget: 10\n---\nBody.\n")
    row = {row["name"]: row for row in review_metrics().costs}["attack"]
    assert row["at_cap"] == 1


def test_a_split_lens_costs_what_its_reviewers_of_one_review_cost_together(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp / "home" / ".agent" / "reviews" / "repo" / "r1"
    folder.mkdir(parents=True)
    spent = {"models": {"claude-opus-5-5": {"output": 50_000}}, "tools": {}}
    for persona, turns in (("conventions", 4), ("conventions-2", 9)):
        (folder / f"{persona}.a.usage.json").write_text(json.dumps({"persona": persona, **spent, "turns": turns}))
    monkeypatch.setenv("HOME", str(tmp / "home"))
    [row] = review_metrics().costs
    assert (row["name"], row["runs"], row["usd_per_run"], row["turns_max"]) == ("conventions", 1, 2.0, 9), row


def test_the_address_window_ends_at_the_owners_next_prompt() -> None:
    from datetime import UTC, datetime

    def item(role: str, *blocks: dict, **extra: object) -> dict:
        return {"type": role, "timestamp": "2999-01-01T00:00:00Z", **extra, "message": {"role": role, "content": list(blocks)}}

    def use(name: str, **arguments: str) -> dict:
        return item("assistant", {"type": "tool_use", "id": "t", "name": name, "input": arguments})

    def outcomes(path: str) -> dict:
        return use("review_outcomes", review_dir=path)

    def typed_prompt() -> dict:
        return item("user", {"type": "text", "text": "x"}, origin={"kind": "human"})

    done = datetime(2000, 1, 1, tzinfo=UTC)
    mine = Path("/reviews/r1")
    running = [typed_prompt(), outcomes(str(mine)), item("assistant", {"type": "text", "text": "the report"})]
    assert address_window(running, mine, done) == (0, 3), "a session may end with the report: the step runs to its last line"
    ended = [*running, typed_prompt(), item("assistant", {"type": "text", "text": "an answered question's edits"})]
    assert address_window(ended, mine, done) == (0, 3)
    assert address_window(ended, Path("/reviews/r2"), done) is None, "another review's step is not this one's"
    late = [typed_prompt(), use("Skill", skill="address-review"), item("assistant", {"type": "text", "text": "what I would do"}), typed_prompt()]
    late += [outcomes(str(mine)), item("assistant", {"type": "text", "text": "edits"}), typed_prompt()]
    assert address_window(late, mine, done) == (0, 3), "outcomes logged after a further prompt: the skill's start anchors the window"


@pytest.mark.parametrize(
    "case,says",
    [
        ("quoted marker", "attack: no attack.expect for this marker; nothing saved"),
        ("wrong nonce", "the marker's nonce does not match attack.expect; nothing saved"),
        ("a name collision", "answers another dispatch (a name collision); kept"),
    ],
)
def test_capture_hook_saves_nothing_it_cannot_trust(tmp: Path, case: str, says: str) -> None:
    """A marker with no `.expect`, a nonce that does not match, or a second dispatch under a name whose `.out.md`
    answers an earlier marker: nothing is written, each for its own stated reason."""
    review_dir, _ = provenance_review(tmp, ("attack",))
    line = f"elcap-review-out: {review_dir} attack {'0' * 32}"
    if case != "quoted marker":
        real = marker(review_dir, "attack")
        line = real if case == "a name collision" else line
    if case == "a name collision":
        assert "saved" in capture_hook(tmp, marker(review_dir, "attack"), "a2", RAW_REPLY).stdout
        (review_dir / "attack.expect").write_text(line.split()[-1] + "\n")
    done = capture_hook(tmp, f"Quoting a dispatch:\n{line}\n", "a1", RESUMED)
    assert done.returncode == 0 and says in done.stdout, done.stdout
    out = review_dir / "attack.out.md"
    assert (out.read_text() == RAW_REPLY) if case == "a name collision" else not out.exists()
    assert (review_dir / "attack.expect").exists() is (case != "quoted marker")


def test_capture_hook_resumes_its_own_reply_and_persist_accepts_the_folder(tmp: Path) -> None:
    """A second reply to the same marker is the reply, the first kept as `.prev.md` and the pending mark cleared;
    persist verifies the folder."""
    review_dir, report = provenance_review(tmp, ("attack", "core"))
    first = marker(review_dir, "attack")
    blocked = json.loads(capture_hook(tmp, first, "a1", "- see above\n").stdout)
    assert blocked["decision"] == "block" and blocked["reason"].startswith("deliver now:"), blocked
    assert (review_dir / "attack.unanswered").exists()
    assert "resumed" in capture_hook(tmp, first, "a1", RESUMED).stdout
    assert (review_dir / "attack.out.md").read_text() == RESUMED
    assert (review_dir / "attack.prev.md").read_text() == "- see above\n"
    assert not (review_dir / "attack.unanswered").exists()
    assert json.loads((review_dir / "attack.provenance.json").read_text())["resumed"] is True
    assert "saved" in capture_hook(tmp, marker(review_dir, "core"), "a2", RAW_REPLY).stdout
    persist_dir(review_dir, report, ("attack", "core"))
    assert "provenance: verified" in (review_dir / "REVIEW.md").read_text()


def test_a_refused_reply_is_resumed_with_its_violations_and_every_writer_and_reader_shows_one_text(tmp: Path) -> None:
    """The capture hook's one-line resume is the base text plus the reason; `.unanswered` holds the reason only; finish's
    writer and the no-reply hint read the same text; a valid resume clears the mark."""
    review_dir, _ = provenance_review(tmp, ("attack",))
    sound = {
        "label": "attention",
        "title": "t",
        "kind": "correctness",
        "confidence": 4,
        "file": "a.py",
        "line": 2,
        "evidence": "a.py:2",
        "validation": "read it",
        "verified": True,
    }
    bad = answer(findings=[{**sound, "file": ""}, {**sound, "title": ""}])
    why = problem(bad, "attack")
    assert why == "invalid: Review.findings[0].file is empty; Review.findings[1].title is empty"
    line = marker(review_dir, "attack")
    resume = json.loads(capture_hook(tmp, line, "a1", bad).stdout)["reason"]
    base = fill("core.review.review_capture", "deliver-now.md", reason="")
    pending = review_dir / "attack.unanswered"
    assert resume.startswith(base) and "`elcap-reply`" in resume
    assert f"previous reply was refused: {why}" in resume and "\n" not in resume, resume
    assert pending.read_text() == why + "\n", "the reason only, no suffix"
    assert candidates(review_dir, ["attack"])[1] == {"attack": why} and pending.read_text() == why + "\n", "finish writes the same text"
    assert no_reply(review_dir, ["attack"]) == (f"an empty reply from attack: {why}", "resume each once with those violations")
    capture_hook(tmp, line, "a1", RESUMED)
    assert not pending.exists() and candidates(review_dir, ["attack"])[1] == {}


def degraded_findings(tmp: Path, label: str | None) -> None:
    rows = (
        []
        if label is None
        else [
            {
                "title": "Missing null guard",
                "label": label,
                "file": "a.ts",
                "line": 3,
                "kind": "correctness",
                "disposition": "patch",
                "verified": True,
                "confidence": 4,
                "evidence": "a.ts:3@abc1234",
                "validation": "read the call site and confirmed the guard is absent",
                "excerpt": "const value = row.data;\nvalue.length;",
            }
        ]
    )
    (tmp / ".agent" / "reviews" / "findings.json").write_text(json.dumps(rows))


def test_a_shared_agent_id_is_a_degraded_review_capped_at_warn(tmp: Path) -> None:
    """One agent playing two lenses is persisted, not refused: banner, report line, PASS becomes WARN. A resumed
    persona, a null id and distinct ids are not shared."""
    review_dir, report = provenance_review(tmp, ("attack", "core"))
    for second in (None, "agent-2"):
        save_out(review_dir, "attack", RAW_REPLY, "agent-1")
        save_out(review_dir, "attack", RAW_REPLY, "agent-1", resume=True)
        save_out(review_dir, "core", RAW_REPLY, second)
        clean = persist_dir(review_dir, report, ("attack", "core"))
        written = (review_dir / "REVIEW.md").read_text()
        assert not written.startswith("Degraded:") and not clean.degraded and "Verdict: PASS" in written, second
    save_out(review_dir, "attack", RAW_REPLY, "agent-1")
    save_out(review_dir, "core", RAW_REPLY, "agent-1")
    degraded_findings(tmp, None)
    done = persist_dir(review_dir, report, ("attack", "core"))
    text = (review_dir / "REVIEW.md").read_text()
    assert text.startswith("Degraded: 1 agent, 2 lenses"), text[:80]
    assert "\nVerdict: WARN\n" in text and "Verdict: PASS" not in text
    assert text.split("\n\n")[1].startswith("**WARN**:"), "the headline follows the degraded banner"
    assert (done.degraded, done.verdict) == ("Degraded: 1 agent, 2 lenses", "WARN")


def candidate(title: str, line: int, label: str = "attention", persona: str = "attack", **extra) -> dict:
    return {
        "title": title,
        "label": label,
        "kind": "correctness",
        "file": "a.ts",
        "line": line,
        "persona": persona,
        "disposition": "patch",
        "verified": True,
        "confidence": 4,
        "evidence": f"a.ts:{line}",
        "validation": "read the call site",
        **extra,
    }


def consolidate_raw(directory: Path, rows: list) -> tuple[Path, subprocess.CompletedProcess]:
    """The consolidation step of `review-finish`: raw candidates grouped into the draft `candidates.json`."""
    from core.review.review_consolidate import draft

    directory.mkdir(parents=True, exist_ok=True)
    (directory / "raw-candidates.json").write_text(json.dumps(rows))
    (directory / "hunks.json").write_text(
        json.dumps(
            {
                "files": [],
                "hunks": [
                    {"id": "h1", "file": "a.ts", "lines": [{"t": "+", "s": "x", "n": n} for n in range(1, 8)]},
                    {"id": "h2", "file": "a.ts", "lines": [{"t": "+", "s": "x", "n": n} for n in range(20, 30)]},
                ],
            }
        )
    )
    draft(directory)
    return directory, subprocess.CompletedProcess([], 0, "", "")


def render(review_dir: Path) -> int:
    """The render step of `review-finish`: `report.md` from `consolidation.json`."""
    from core.review.review_entries import render_report

    render_report(review_dir, "changes")
    return 0


def test_consolidate_groups_overlap_only_and_never_rewrites_a_label(tmp: Path) -> None:
    """Same file and overlapping lines group; a second defect ten lines away stays its own finding."""
    rows = [
        candidate("Missing null guard", 3, "blocking", "attack", line_end=5),
        candidate("Guard absent on empty row", 4, "attention", "core"),
        candidate("Off by one in the loop", 25, "attention", "impact"),
    ]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    draft = json.loads((review_dir / "candidates.json").read_text())
    assert draft["schema_version"] == 1 and len(draft["groups"]) == 1, draft["groups"]
    first, second, third = draft["findings"]
    assert (first["label"], second["label"], third["label"]) == ("blocking", "attention", "attention")
    assert first["group_severity"] == "blocking" and second["disposition"] == "merged"
    assert second["merged_into"] == first["group"] == "g1" and "group" not in third, "merged_into is the group id, not a title"
    assert third["disposition"] == "patch" and (first["hunks"], third["hunks"]) == (["h1"], ["h2"])
    apart, done = consolidate_raw(tmp / "apart", [candidate("One", 3), candidate("Two", 13)])
    assert done.returncode == 0 and json.loads((apart / "candidates.json").read_text())["groups"] == [], "two distinct defects 10 lines apart stay two findings"
    # Different kinds filing one defect merge; a `security` finding sharing the claim word stays its own finding.
    kinds_rows = [
        candidate("Wrong result promised", 3, "attention", kind="other"),
        candidate("Wrong input escaping", 3, "attention", kind="security"),
        candidate("Docstring still promised wrong", 3, "nit", kind="documentation"),
    ]
    kinds_dir, _ = consolidate_raw(tmp / "kinds", kinds_rows)
    mixed = json.loads((kinds_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in mixed["findings"]}
    assert kinds["Wrong input escaping"] == "patch" and "group" not in mixed["findings"][1], mixed
    assert kinds["Docstring still promised wrong"] == "merged" and len(mixed["groups"]) == 1, mixed["groups"]
    consolidate_to(review_dir / "candidates.json", review_dir / "consolidation.json", review_dir / "hunks.json")


def test_consolidation_renders_a_report_persist_accepts(tmp: Path) -> None:
    """`report.md` carries each finding's body (its comment's first paragraph) and a blocking finding's excerpt, so
    it is the reply verbatim; persist accepts it and adds no `### Reviewers` section for a hook-saved reply."""
    body = "Could `row` be null here? The caller passes `None` on an empty page.\n\nSecond paragraph stays out."
    rows = [
        candidate("Missing null guard", 3, "blocking", "attack", comment=body, excerpt="const value = row.data;"),
        candidate("Guard absent on empty row", 3, "attention", "attack"),
    ]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    consolidation = review_dir / "consolidation.json"
    consolidate_to(review_dir / "candidates.json", consolidation)
    render(review_dir)
    text = (review_dir / "report.md").read_text()
    backing = (review_dir / "details.md").read_text()
    assert "merged 1 duplicates" in text and "originals:" not in text and "Guard absent on empty row" not in text, text
    assert "originals:" in backing and "Guard absent on empty row" in backing, backing
    assert text.count("\n1. [blocking") == 1 and "\n2. " not in text, text
    assert "   Could `row` be null here? The caller passes `None` on an empty page.\n" in text and "Why:" not in text, text
    assert "Second paragraph" not in text and "```" not in text and "```\nconst value = row.data;\n```" in backing, (text, backing)
    assert "details.md" in text, "the report says where the evidence went"
    out_dir = tmp / ".agent" / "reviews" / "task" / "20261126000000"
    out_dir.mkdir(parents=True)
    (out_dir / "attack.in.md").write_text("package")
    save_out(out_dir, "attack", RAW_REPLY)
    persist(out_dir, review_dir / "report.md", consolidation, mode="changes", personas=["attack"], files=["a.ts"])
    review = (out_dir / "REVIEW.md").read_text()
    assert "Verdict: BLOCK" in review and "### Reviewers" not in review, review


def test_a_lens_says_what_it_read_and_hands_off_in_its_block_and_the_report_shows_both(tmp: Path) -> None:
    """`read_beyond`, `code_search_note` and `handoffs` are optional block fields: a handoff names a known lens, and the
    report lists each lens's reads under `### Reviewers` (the lenses that read nothing on one line) and each handoff
    under `### Handoffs`, saying whether its lens answered, gave no reply or is not in this run. Every rendered text
    is one line, so a newline in a reply cannot open a heading. A reply without the fields stays valid and adds no
    line."""
    from core.review.review_report import reply_notes

    block = json.loads(NONE.split("```elcap-reply\n")[1].split("\n```")[0])
    handoffs = [
        {"lens": "impact", "file": "a.ts", "line": 3, "clause": "a consumer\nparses the old shape"},
        {"lens": "core", "file": "b.ts\n### Verdict", "line": 4, "clause": "covered by core"},
        {"lens": "acceptance", "file": "c`d.ts", "line": 5, "clause": "the message reads wrong"},
    ]
    noted = block | {"read_beyond": ["src/caller.py\n# x"], "code_search_note": "code search unreachable: used text search", "handoffs": handoffs}
    reply = f"Prose.\n\n```elcap-reply\n{json.dumps(noted)}\n```\n"
    assert problem(reply, "reviewer-attack") == ""
    stranger = reply.replace('"lens": "impact"', '"lens": "explorer"')
    assert "Review.handoffs[0].lens is 'explorer', not one of" in problem(stranger, "reviewer-attack")
    named = reply.replace('"lens": "impact"', '"lens": " Reviewer-Impact"')
    assert problem(named, "reviewer-attack") == "", "an agent's name or a capitalised lens names the lens"
    assert "Review.handoffs[0].clause is empty" in problem(reply.replace('"a consumer\\nparses the old shape"', '""'), "reviewer-attack")
    review_dir, report = provenance_review(tmp, ("attack", "core", "prompts"))
    save_out(review_dir, "attack", reply, "agent-1")
    save_out(review_dir, "core", NONE.replace('"findings": []', '"findings": [], "read_beyond": []'), "agent-2")
    save_out(review_dir, "prompts", NONE.replace('"findings": []', '"findings": [], "read_beyond": []'), "agent-3")
    notes, handed = reply_notes(review_dir, ["attack", "core", "prompts"], ["attack", "core", "prompts", "impact"])
    assert notes == (
        "- attack read beyond the package: src/caller.py # x",
        "- attack code search: code search unreachable: used text search",
        "- read nothing beyond the package: core, prompts",
    )
    assert handed == (
        "- attack → impact (no reply): `a.ts:3` a consumer parses the old shape",
        "- attack → core (in this run): `b.ts ### Verdict:4` covered by core",
        "- attack → acceptance (not in this run; a finding above): `c'd.ts:5` the message reads wrong",
    )
    found, _ = candidates(review_dir, ["attack", "core", "prompts", "impact"])
    raised = [f for f in found if f["title"].startswith("Handoff to ")]
    assert [(f["persona"], f["label"], f["file"], f["line"], f["title"], f.get("uncapped")) for f in raised] == [
        ("attack", "needs more info", "c`d.ts", 5, "Handoff to acceptance: the message reads wrong", True)
    ], "only the handoff to a lens never dispatched becomes a finding, which no cap cuts"
    persist_dir(review_dir, report, ("attack", "core", "prompts"), reviewers=notes, handoffs=handed)
    review = (review_dir.parent / "REVIEW.md").read_text()
    assert "### Handoffs\n\n" + "\n".join(handed) + "\n" in review, review
    assert "- attack read beyond the package: src/caller.py # x" in review.split("### Reviewers", 1)[1], review
    assert "\n### Verdict" not in review and "\n# x" not in review, review


def test_consolidation_links_pr_anchors_and_keeps_invalid_anchors_plain(tmp: Path) -> None:
    from core.review.review_entries import render_report
    from core.review.review_models import to_finding

    source =ReviewedSource("owner/repo", "0123456789abcdef0123456789abcdef01234567")
    review_dir, _ = consolidate_raw(
        tmp / "review",
        [
            candidate(
                "Escaped anchor",
                3,
                file="dir with space/a_[b].py",
                evidence="src/helper.ts:7@0123456789abcdef0123456789abcdef01234567",
                fix="guard the caller before invoking the helper",
            )
        ],
    )
    consolidate_to(review_dir / "candidates.json", review_dir / "consolidation.json")
    render_report(review_dir, "pr", source=source)
    text = (review_dir / "report.md").read_text()
    assert (
        "Anchor: [dir with space/a\\_\\[b\\]\\.py:3]"
        "(https://github.com/owner/repo/blob/0123456789abcdef0123456789abcdef01234567/dir%20with%20space/a_%5Bb%5D.py#L3)"
    ) in text
    backing = (review_dir / "details.md").read_text()
    assert ("Evidence: [src/helper\\.ts:7](https://github.com/owner/repo/blob/0123456789abcdef0123456789abcdef01234567/src/helper.ts#L7)") in backing
    assert "Fix: guard the caller before invoking the helper" in text
    invalid = to_finding({**candidate("No link", 0), "line": 0}, 1)
    assert entry(1, invalid, [], source) == ["1. [attention · 4] — No link", "   Anchor: a.ts:0", "   read the call site"]
    suggested = to_finding({**candidate("Use the guard", 3), "suggestion": "if (row == null) return;", "fix": "return early on a null row"}, 1)
    block = ["   ```suggestion", "   if (row == null) return;", "   ```"]
    assert entry(1, suggested, [], source)[-3:] == block, "a suggestion shows as a GitHub block, with no prose Fix beside it"
    assert not any(line.strip().startswith("Fix:") for line in entry(1, suggested, [], source))


@pytest.mark.parametrize(
    ("verdict", "word", "held_at", "said"),
    [
        ("PASS", "request-changes", "BLOCK", True),
        ("BLOCK", "approve", "BLOCK", False),
        ("BLOCK", "request-changes", "BLOCK", False),
        ("BLOCK", "", "BLOCK", False),
    ],
)
def test_a_lens_requesting_changes_holds_the_verdict_at_block(verdict: str, word: str, held_at: str, said: bool) -> None:
    """Any `request-changes` holds the verdict at BLOCK, whatever relabelling left of the findings, and says so (naming
    no verdict when none was derived); a BLOCK the findings gave needs no line; `word` "" is no assessment."""
    assessed = {"attack": (word, "why")} if word else {}
    found, lines = assessed_verdict({"assessed": assessed}, Verdict(verdict) if verdict else "")
    assert (found, bool(lines)) == (Verdict(held_at), said), lines
    assert verdict or "not " not in "".join(lines), lines


def test_two_groups_with_one_title_keep_their_own_originals(tmp: Path) -> None:
    rows = [
        candidate("Same title", 3, "blocking"),
        candidate("Same title, restated: Duplicate of the first group", 3, "attention"),
        candidate("Same title", 25, "attention"),
        candidate("Same title, restated: Duplicate of the second group", 25, "nit"),
    ]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    assert len(json.loads((review_dir / "candidates.json").read_text())["groups"]) == 2
    consolidate_to(review_dir / "candidates.json", review_dir / "consolidation.json")
    assert render(review_dir) == 0
    text = (review_dir / "details.md").read_text()
    first, second = text.split("\n### 2. ")
    assert "Duplicate of the first group" in first and "Duplicate of the second group" not in first, text
    assert "Duplicate of the second group" in second and "Duplicate of the first group" not in second, text


def test_the_report_lists_the_worst_finding_first(tmp: Path) -> None:
    """Findings print by severity, not by the order the lenses answered: a nit raised first never leads the report."""
    rows = [candidate("Rename the helper", 3, "nit"), candidate("Retry loop never ends", 40, "blocking"), candidate("Missing null guard", 80, "attention")]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    consolidate_to(review_dir / "candidates.json", review_dir / "consolidation.json")
    assert render(review_dir) == 0
    text = (review_dir / "report.md").read_text()
    assert text.index("Retry loop never ends") < text.index("Missing null guard") < text.index("Rename the helper"), text


@pytest.mark.parametrize(
    ("file", "rows", "members"),
    [
        ("a.ts", [("Missing null guard", "attack"), ("Unbounded retry loop", "attack")], []),
        (
            "a.ts",
            [("Null guard missing", "attack"), ("Guard skips empty row", "core"), ("Empty row crashes render", "impact")],
            [["Null guard missing", "Guard skips empty row"]],  # "Empty row crashes render" links only the second: its own finding
        ),
    ],
)
def test_distinct_claims_stay_separate(tmp: Path, file: str, rows: list, members: list) -> None:
    """Overlapping findings group only when their titles share a claim word outside the file's path, and every pair
    of a group links: a finding that links only one member of a group is a different defect and keeps its own fix."""
    rows = [candidate(title, 6, "attention", persona, file=file) for title, persona in rows]
    review_dir, _ = consolidate_raw(tmp / "review", rows)
    draft = json.loads((review_dir / "candidates.json").read_text())
    assert [group["members"] for group in draft["groups"]] == members, draft["groups"]
    grouped = {title for group in members for title in group}
    assert all(f["disposition"] == "patch" for f in draft["findings"] if f["title"] not in grouped), draft["findings"]


def test_a_deferred_finding_never_absorbs_an_emitted_one(tmp: Path) -> None:
    """Only patch and decide findings group; a defer or dropped member keeps its own disposition."""
    rows = [
        candidate("Pre-existing crash", 3, "blocking", disposition="defer"),
        candidate("New guard missing", 3, "attention"),
        candidate("Dropped duplicate", 3, "attention", disposition="dropped"),
    ]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    draft = json.loads((review_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in draft["findings"]}
    assert kinds == {"Pre-existing crash": "defer", "New guard missing": "patch", "Dropped duplicate": "dropped"}, kinds
    assert draft["groups"] == [] and all("group" not in f for f in draft["findings"]), draft
    rows = [
        candidate("Decide the guard", 3, "blocking", disposition="decide", line_end=5),
        candidate("Patch the guard", 4, "attention"),
        candidate("Deferred", 4, "blocking", disposition="defer"),
    ]
    review_dir, done = consolidate_raw(tmp / "mixed", rows)
    draft = json.loads((review_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in draft["findings"]}
    assert kinds == {"Decide the guard": "decide", "Patch the guard": "merged", "Deferred": "defer"}, kinds
    assert draft["groups"][0]["members"] == ["Decide the guard", "Patch the guard"], draft["groups"]


def test_a_finding_outside_the_diff_is_kept_never_refused(tmp: Path) -> None:
    """A caller outside the reviewed files is kept as `outside_diff`; a blocking one with no read line, and any in PR
    mode (read locally, not at the head), is capped at needs more info; a hand-set marker inside the set is cleared."""
    source = tmp / "c.json"

    def one(finding: dict, pr: bool = False) -> dict:
        source.write_text(json.dumps([finding]))
        return normalized(source, files=["a.ts"], pr=pr)["findings"][0]

    doc = {**candidate("Stale caller", 1, "attention"), "file": "caller.ts", "evidence": "caller.ts:1"}
    kept = one(doc)
    assert kept["outside_diff"] is True and kept["label"] == "attention", kept
    assert one({**doc, "label": "blocking"})["label"] == "needs more info"
    assert one({**doc, "label": "blocking", "line_read": True})["label"] == "blocking"
    capped = one(doc, pr=True)
    assert capped["label"] == "needs more info" and "not the PR head" in capped["reason"], capped
    assert not one({**candidate("Inside", 1, "attention"), "outside_diff": True}).get("outside_diff")
    assert one({**doc, "label": "nit", "verified": False, "evidence": "caller.ts"})["outside_diff"] is True, "line-less evidence keeps its path"
    assert not one({**candidate("Changed caller", 4, "attention"), "file": "a.ts", "evidence": "helper.ts:9"}).get("outside_diff"), (
        "the changed comment anchor is in the reviewed files even when its evidence is in a helper"
    )


def outcome_dir(tmp: Path) -> Path:
    directory = tmp / ".agent" / "reviews" / "task" / "20261122120000"
    directory.mkdir(parents=True)
    (directory / "consolidation.json").write_text(
        json.dumps(
            {
                "findings": [
                    {
                        "title": "Guard missing",
                        "label": "attention",
                        "disposition": "patch",
                        "fingerprint": "aaa111",
                        "persona": ["attack"],
                        "kind": "correctness",
                    },
                    {"title": "Rename helper", "label": "nit", "disposition": "patch", "fingerprint": "bbb222", "persona": ["core"], "kind": "other"},
                ]
            }
        )
    )
    return directory


def log_outcome(directory: Path, fingerprint: str, outcome: str, review_dir: str = "", *extra: str) -> subprocess.CompletedProcess:
    decision = {"fingerprint": fingerprint, "persona": "attack", "label": "attention", "outcome": outcome, "reason": "applied in the pass"}
    return verb("review-record-outcome", "--review-dir", review_dir or str(directory), "--decisions", json.dumps(decision), *extra)


def outcomes(directory: Path, *acted: str) -> tuple[int, dict]:
    """`review-outcomes`: its exit, and its recorded outcomes (`missing` the refusal's message)."""
    result = verb("review-outcomes", "--review-dir", str(directory), "--json", *(("--acted", *acted) if acted else ()))
    envelope = json.loads(result.stdout)
    return result.returncode, {**envelope["data"]["outcomes"], "missing": []} if envelope["ok"] else {"missing": envelope["error"]["message"]}


def test_one_outcome_per_decision_the_latest_wins_and_a_gap_fails(tmp: Path) -> None:
    """Two decisions write two lines; an untouched finding stays unrecorded; a later decision supersedes."""
    directory = outcome_dir(tmp)
    code, payload = outcomes(directory)
    assert code == 0 and payload["recorded"] == 0, "an absent journal is an answer, not a failure"
    log_outcome(directory, "aaa111", "fixed")
    code, payload = outcomes(directory, "aaa111", "bbb222")
    assert code == 1 and payload["missing"].endswith("bbb222"), payload
    log_outcome(directory, "bbb222", "deferred")
    log_outcome(directory, "bbb222", "rejected")
    journal = tmp / ".agent" / "reviews" / "task" / "outcomes.jsonl"
    assert len(journal.read_text().splitlines()) == 3
    code, payload = outcomes(directory, "aaa111", "bbb222")
    assert code == 0 and payload["recorded"] == 2 and payload["missing"] == [] and payload["outcomes"] == {"fixed": 1, "rejected": 1}, payload


def test_a_rejected_finding_is_due_a_memory_candidate_until_one_cites_it(tmp: Path) -> None:
    directory = outcome_dir(tmp)
    log_outcome(directory, "aaa111", "fixed")
    log_outcome(directory, "bbb222", "rejected")
    assert "candidates_due" not in outcomes(directory, "aaa111")[1], "a fixed finding needs no candidate"
    assert outcomes(directory, "aaa111", "bbb222")[1]["candidates_due"] == ["bbb222"]
    inbox = tmp / ".agent" / "memory" / ".inbox"
    inbox.mkdir(parents=True)
    (inbox / "feedback_reviewer-false-positive.md").write_text("evidence: run finding bbb222: not a defect\n")
    assert "candidates_due" not in outcomes(directory, "aaa111", "bbb222")[1], "a draft citing the fingerprint is the candidate"


def test_the_pr_summary_never_credits_the_commit_with_a_finding_that_needed_no_edit(tmp: Path) -> None:
    directory = outcome_dir(tmp)
    loaded = review_findings([directory])
    guard, rename = (to_finding(item, 1).fingerprint for item in loaded[0][1])  # the summary derives them from the finding
    log_outcome(directory, guard, "fixed")
    assert log_outcome(directory, rename, "unchanged").returncode == 0
    body, still_open, reported = summary_comment(loaded, set())
    fixed, unchanged = body.split("**No change needed**")
    assert "Guard missing" in fixed and "Rename helper" not in fixed
    assert "Rename helper" in unchanged and "applied in the pass" in unchanged, "its reason is the answer"
    assert (still_open, set(reported)) == ([], {guard, rename})
    assert "Rename helper" not in summary_comment(loaded, set(reported))[0], "a later close repeats no settled finding"


def test_a_relative_review_dir_attributes_to_its_own_review(tmp: Path) -> None:
    directory = outcome_dir(tmp)
    saved = os.getcwd()
    try:
        os.chdir(directory)
        assert log_outcome(directory, "aaa111", "fixed", ".").returncode == 0
    finally:
        os.chdir(saved)
    payload = outcomes(directory)[1]
    assert payload["recorded"] == 1 and payload["fingerprints"] == ["aaa111"], payload
