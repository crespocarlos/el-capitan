#!/usr/bin/env python3
"""`crew-review-findings.py` normalize and `persist_review`: their evidence gates, coverage, outcomes, probes, review dirs.

Every subcommand runs in this process through `evals/tools/cli_runner.py`; the reply-capture hook runs under bash.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from cli_runner import launcher
from cli_runner import run as cli
from harness_hook import run as hook

from crew.core.review.review_findings import read_findings
from crew.core.review.review_layers import check_coverage
from crew.core.review.review_report import Persist, Persisted, persist_review

TOOL = Path(__file__).resolve().parents[2] / "src" / "crew" / "tools" / "crew_review_findings.py"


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


def verb(*args: str) -> subprocess.CompletedProcess:
    """One `crew-tool.py` verb: `review-finish`, `review-record-outcome`."""
    return cli(TOOL.with_name("crew_tool.py"), *args)


def answer(word: str = "approve", clause: str = "the change reads as intended and is covered", findings: list | None = None) -> str:
    """A persona's reply: a line of prose, then its crew-reply block."""
    block = {"assessment": {"word": word, "clause": clause}, "findings": findings or []}
    return f"Nothing in my lane.\n\n```crew-reply\n{json.dumps(block)}\n```\n"


NONE = answer()


def no_findings(tmp: Path) -> str:
    """An empty findings file: `persist` in self and changes mode requires `--findings`."""
    path = tmp / "no-findings.json"
    path.write_text("[]")
    return str(path)


def write_map(tmp: Path, known: list[str], mapping: list) -> tuple[Path, Path]:
    """Write a hunk index and a layer map, so coverage can be exercised without a real diff."""
    hunks = tmp / "hunks.json"
    hunks.write_text(json.dumps({"files": [], "hunks": [{"id": hunk_id} for hunk_id in known]}))
    layers = tmp / "layers.json"
    layers.write_text(json.dumps({"layers": [
        {"id": f"L{index}", "explainer": "why", "reviewFocus": "- verify", "hunks": assigned}
        for index, assigned in enumerate(mapping, 1)
    ]}))
    return hunks, layers


def test_normalize_canonicalizes_and_merges_duplicate_personas(tmp: Path) -> None:
    source = tmp / "candidates.json"
    source.write_text(json.dumps([
        {"title": "Missing null guard", "label": "Blocking", "file": "a.ts", "persona": "Reviewer-Adversarial"},
        {"title": "  missing NULL   guard ", "label": "blocking", "file": "a.ts", "persona": "Code Quality"},
    ]))
    result = run("normalize", str(source))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["persona"] == ["adversarial", "code-quality"]
    assert len(payload["duplicates"]) == 1


def test_normalize_keeps_the_excerpt_and_comment_a_second_lens_supplied(tmp: Path) -> None:
    """Two lenses flagging one defect must not lose the excerpt or comment either supplied."""
    source = tmp / "candidates.json"
    source.write_text(json.dumps([
        {"title": "Missing null guard", "label": "blocking", "kind": "correctness", "file": "a.ts",
         "line": 3, "persona": "adversarial", "disposition": "patch", "verified": True,
         "confidence": 4, "evidence": "a.ts:3@abc1234",
         "validation": "read the caller and confirmed the guard is absent"},
        {"title": "  missing NULL   guard ", "label": "blocking", "kind": "correctness",
         "file": "a.ts", "line": 3, "persona": "code-quality", "disposition": "patch",
         "verified": True, "confidence": 3, "evidence": "a.ts:3@abc1234",
         "excerpt": "const value = row.data;\nvalue.length;",
         "validation": "read the same call site",
         "comment": "Could this read hit a row with no data?"},
    ]))
    result = run("normalize", str(source))
    assert result.returncode == 0, result.stderr
    merged = json.loads(result.stdout)["findings"][0]
    assert merged["excerpt"].startswith("const value"), merged
    assert merged["comment"] == "Could this read hit a row with no data?", merged
    assert merged["persona"] == ["adversarial", "code-quality"], merged


def test_normalize_rejects_unknown_persona(tmp: Path) -> None:
    source = tmp / "bad.json"
    source.write_text(json.dumps([{"title": "x", "label": "nit", "persona": "nobody"}]))
    result = run("normalize", str(source))
    assert result.returncode == 2
    assert "unknown persona" in result.stderr


def test_normalize_rejects_an_empty_persona_list(tmp: Path) -> None:
    """An empty list is a caller that meant to attribute the finding and did not.

    Absence stays legal, because a record written before personas were recorded has to remain
    re-readable; an explicit `[]` is not legacy data, and letting it through creates the
    unattributed bucket that no precision figure can account for.
    """
    source = tmp / "empty.json"
    source.write_text(json.dumps([
        {"title": "x", "label": "nit", "persona": [], "kind": "other", "confidence": 3,
         "disposition": "patch"}]))
    result = run("normalize", str(source))
    assert result.returncode == 2 and "names no persona" in result.stderr, result.stderr
    source.write_text(json.dumps([
        {"title": "x", "label": "nit", "kind": "other", "confidence": 3, "disposition": "patch"}]))
    assert run("normalize", str(source)).returncode == 0, "an absent key is still readable"


def test_persist_writes_both_reports_and_appends_deferred(tmp: Path) -> None:
    task = tmp / "task"
    review_dir = task / "review" / "2026-10-30T12-00"
    report = tmp / "report.md"
    # The report lists its one emitted finding; the deferred one is appended from JSON and is not
    # part of the numbered list a reader acts on. The gate compares the two in order.
    report.write_text("## Verdict: PASS\n\n1. [nit · 5] — Rename var\n")
    findings = tmp / "findings.json"
    findings.write_text(json.dumps([
        {"title": "Old flaky helper", "label": "attention", "file": "b.ts", "line": 4,
         "disposition": "defer", "kind": "reliability", "confidence": 4},
        {"title": "Rename var", "label": "nit", "disposition": "patch", "kind": "other",
         "confidence": 5},
    ]))
    # Persistence always names its personas and proves each one ran; a report with no
    # persona evidence is indistinguishable from a full review that skipped a lens.
    for persona in ("adversarial", "code-quality"):
        (review_dir / f"{persona}.in.md").parent.mkdir(parents=True, exist_ok=True)
        (review_dir / f"{persona}.in.md").write_text("in")
        (review_dir / f"{persona}.out.md").write_text(NONE)
    for _ in range(2):
        result = persist(review_dir, report, findings, files=["b.ts"], personas=["adversarial", "code-quality"])
    for path in (review_dir / "REVIEW.md", task / "REVIEW.md"):
        text = path.read_text()
        assert text.startswith("## Verdict: PASS")
        assert "### Files reviewed\n\n- `b.ts`" in text
    deferred = (task / "DEFERRED.md").read_text().splitlines()
    assert len(deferred) == 1 and all("Old flaky helper — `b.ts:4`" in line for line in deferred)
    assert result.deferred == 1 and result.verdict == "PASS"


def test_persist_rejects_unexpected_review_dir(tmp: Path) -> None:
    report = tmp / "report.md"
    report.write_text("x\n")
    assert "review-dir must be" in refused(tmp / "task" / "other" / "ts", report)
    assert not (tmp / "task" / "REVIEW.md").exists()


def test_normalize_requires_verified_evidence_by_default(tmp: Path) -> None:
    """The gates are the default; `--lenient` is the documented escape."""
    source = tmp / "c.json"
    base = {"title": "t", "label": "attention", "file": "a.ts", "disposition": "patch",
            "kind": "correctness", "confidence": 3}
    source.write_text(json.dumps([base]))
    assert run("normalize", str(source)).returncode == 2
    assert run("normalize", str(source), "--lenient").returncode == 0
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3",
                                   "validation": "read a.ts:1-9; the guard is absent"}]))
    assert run("normalize", str(source)).returncode == 0
    # `verified: true` claims a second read; the gate requires its conclusion too, so a bare
    # boolean cannot pass as evidence of one.
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3"}]))
    gated = run("normalize", str(source))
    assert gated.returncode == 2 and "validation sentence" in gated.stderr
    # `--lenient` still normalizes, because older artifacts have no such field.
    assert run("normalize", str(source), "--lenient").returncode == 0
    for evidence in (True, {}, "verified elsewhere", "a.ts"):
        source.write_text(json.dumps([{**base, "verified": True, "evidence": evidence,
                                       "validation": "read it"}]))
        assert run("normalize", str(source)).returncode == 2
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3@abc1234",
                                   "validation": "read it at the PR head"}]))
    # A PR-head finding cannot be re-read from the checkout, so the record must carry the lines it
    # verified: `path:line@sha` alone needs the network and a session that still has access.
    head_gated = run("normalize", str(source))
    assert head_gated.returncode == 2 and "records no excerpt" in head_gated.stderr, head_gated.stderr
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3@abc1234",
                                   "validation": "read it at the PR head",
                                   "excerpt": "const guard = false;"}]))
    assert run("normalize", str(source)).returncode == 0
    # A working-tree finding is re-readable from the checkout, so it needs no stored copy.
    source.write_text(json.dumps([{**base, "verified": True, "evidence": "a.ts:3",
                                   "validation": "read a.ts:1-9"}]))
    assert run("normalize", str(source)).returncode == 0
    many = [{**base, "title": f"t{i}", "label": "nit"} for i in range(8)]
    source.write_text(json.dumps(many))
    result = run("normalize", str(source))
    assert result.returncode == 2 and "cap" in result.stderr


def test_normalize_caps_nits_separately_from_total(tmp: Path) -> None:
    source = tmp / "c.json"
    ok = {"verified": True, "evidence": "a.ts:3", "file": "a.ts", "disposition": "patch",
          "validation": "read a.ts:1-9", "kind": "correctness", "confidence": 3}

    def write(items: list[dict]) -> subprocess.CompletedProcess:
        source.write_text(json.dumps(items))
        return run("normalize", str(source))

    # Nits are capped on their own: even one nit over budget fails while the severity findings are
    # far under their cap. This is the regression the tiering exists to prevent, so polish cannot
    # evict severity.
    result = write([{**ok, "title": "only", "label": "blocking"}]
                   + [{**ok, "title": f"nit {i}", "label": "nit"} for i in range(5)])
    assert result.returncode == 2 and "cap of 4" in result.stderr

    # The budgets are independent, so both maxima can be reached at once: 12 severity findings plus
    # the 4-nits allowance, which is also the largest nit count any recorded review emitted.
    full = [{**ok, "title": f"a {i}", "label": "attention"} for i in range(12)]
    full += [{**ok, "title": f"nit {i}", "label": "nit"} for i in range(4)]
    assert write(full).returncode == 0

    # One more severity finding exceeds the non-nit cap, and the message names the constant so the
    # cap and this test cannot drift apart silently.
    result = write(full + [{**ok, "title": "a 12", "label": "attention"}])
    assert result.returncode == 2 and "cap of 12" in result.stderr

    # Dropping a nit to make room for a severity finding is accepted: the nit budget bounds polish,
    # never severity.
    assert write(full[:12] + full[13:]).returncode == 0


def test_persist_strict_allows_a_nit_with_no_evidence(tmp: Path) -> None:
    """Step 2 requires `verified` + `evidence` of emitted blocking/attention only, so a nit may carry
    none — and the `--files` gate must not dereference a missing location.

    2026-11-18: every emitted finding went through that gate, which called `evidence.split("@")`
    unconditionally. A nit with no evidence raised AttributeError instead of persisting, and the
    traceback made it look as though strict mode *required* evidence on nits.
    """
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True)
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n\n1. [nit · 5] — An unanchored nit\n")
    findings = tmp / "findings.json"
    findings.write_text(json.dumps([
        {"title": "An unanchored nit", "label": "nit", "disposition": "patch", "kind": "other",
         "confidence": 5},
    ]))
    # `persist` prints no per-finding output and writes no findings file, so retention is proved at
    # `normalize`, which is the stage that hands `persist` its list.
    consolidated = tmp / "consolidation.json"
    normalized = run("normalize", str(findings), "--output", str(consolidated))
    assert normalized.returncode == 0, normalized.stderr
    assert [f["title"] for f in json.loads(consolidated.read_text())["findings"]] == ["An unanchored nit"]
    persist(review_dir, report, consolidated, mode="changes", files=["a.ts"], personas=["adversarial"])
    assert (review_dir / "REVIEW.md").is_file()

    def refused_with(extra: dict) -> str:
        findings.write_text(json.dumps([{"title": "probe", "label": "nit", "disposition": "patch",
                                         "kind": "other", "confidence": 5, **extra}]))
        return refused(review_dir, report, findings, mode="changes", files=["a.ts"], personas=["adversarial"])

    # A nit that does cite a location still has to cite one under review.
    assert "not in the reviewed file set" in refused_with({"evidence": "other.ts:4"})
    # A malformed evidence value is a caller bug, not an absent location — reject it, do not skip it.
    for malformed in (True, {}, 7):
        assert "evidence must be a string" in refused_with({"evidence": malformed}), malformed
    # The severity rule still binds at this call site: an unverified attention finding fails here.
    findings.write_text(json.dumps([
        {"title": "An unverified attention finding", "label": "attention", "disposition": "patch",
         "kind": "correctness", "confidence": 4},
    ]))
    assert "unverified attention finding" in refused(review_dir, report, findings, mode="changes", files=["a.ts"], personas=["adversarial"])


def test_persist_strict_requires_persona_artifacts(tmp: Path) -> None:
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("x\n")
    assert "adversarial.in.md" in refused(review_dir, report, no_findings(tmp), personas=["adversarial"])
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    persist(review_dir, report, no_findings(tmp), personas=["adversarial"])
    assert "comma-separated personas" in refused(review_dir, report, no_findings(tmp), personas=["adversarial,code-quality"])


def test_persist_names_an_unanswered_lens_and_refuses_when_none_answered(tmp: Path) -> None:
    """A reply without a valid block is named as unanswered in the report; with no lens answering there is no review."""
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("x\n")
    for persona, body in {"adversarial": NONE, "code-quality": "Assessment: approve — prose, no block.\n"}.items():
        (review_dir / f"{persona}.in.md").write_text("in")
        (review_dir / f"{persona}.out.md").write_text(body)
    assert persist(review_dir, report, no_findings(tmp), personas=["adversarial", "code-quality"]).verdict == "INCOMPLETE"
    assert "code-quality (unanswered)" in (tmp / "task" / "REVIEW.md").read_text()
    assert "no dispatched persona answered" in refused(review_dir, report, no_findings(tmp), personas=["code-quality"])


def test_persist_pr_mode_accepts_head_absent_from_local_repo(tmp: Path) -> None:
    """A PR review records the GitHub head SHA, which the local checkout never fetches."""
    task = tmp / "task"
    review_dir = task / "review" / "ts"
    review_dir.mkdir(parents=True)
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Review: PR\n")
    absent = "0123456789abcdef0123456789abcdef01234567"
    persist(review_dir, report, mode="pr", head=absent, personas=["adversarial"])
    assert f"Reviewed at: {absent}" in (task / "REVIEW.md").read_text()
    # Non-PR modes still reject a SHA the local repository cannot resolve.
    assert "is not a commit" in refused(review_dir, report, no_findings(tmp), mode="self", head=absent, personas=["adversarial"])


def test_persist_pr_mode_requires_a_head_sha(tmp: Path) -> None:
    review_dir = tmp / "review-root" / "review" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("## Review: PR\n")
    assert "requires --head" in refused(review_dir, report, mode="pr", personas=["adversarial"])
    assert not (review_dir / "REVIEW.md").exists()


def test_persist_pr_mode_rejects_task_dir(tmp: Path) -> None:
    """A PR review must never overwrite a task's authoritative REVIEW.md."""
    task = tmp / "task"
    (task / "review" / "ts").mkdir(parents=True)
    (task / "SPEC.md").write_text("# T\n\n## Status\nIMPLEMENTING\n")
    report = tmp / "report.md"
    report.write_text("## Review: PR\n")
    sha = "0123456789abcdef0123456789abcdef01234567"
    assert "outside task state" in refused(task / "review" / "ts", report, mode="pr", head=sha, personas=["adversarial"])
    assert not (task / "REVIEW.md").exists()


def test_canonical_personas_rejects_comma_string_without_split(tmp: Path) -> None:
    from crew.core.review.review_vocabulary import canonical_personas

    with pytest.raises(ValueError, match="comma-separated personas"):
        canonical_personas("adversarial,code-quality", split_commas=False)
    assert canonical_personas(["adversarial", "code-quality"], split_commas=False) == ["adversarial", "code-quality"]


def test_select_returns_required_personas(tmp: Path) -> None:
    from crew.core.review.review_vocabulary import selected

    paths = [".cursor/skills/x/SKILL.md", "rules/crew-router.mdc", "evals/a.json"]
    assert sorted(selected("changes", paths, True, False)) == ["adversarial", "architecture", "code-quality", "product-flow", "prompt-quality"]
    assert sorted(selected("pr", ["x.ts"], False, False)) == ["adversarial", "code-quality"]
    assert "prompt-quality" in selected("changes", ["evals/reviewer/helpers.py"], False, False)
    # Specs and ideas have no diff to derive lenses from; an empty selection would mean
    # a review could pass with no persona dispatched.
    for mode in ("spec", "idea"):
        assert sorted(selected(mode, [], False, False)) == ["adversarial", "architecture", "product-flow"], mode


def test_persist_spec_mode_keeps_code_review(tmp: Path) -> None:
    task = tmp / "task"
    review_dir = task / "review" / "20261102"
    review_dir.mkdir(parents=True)
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    (task / "REVIEW.md").write_text("## Verdict: PASS\n")
    report = tmp / "report.md"
    report.write_text("## Review: Spec\n")
    persist(review_dir, report, mode="spec", personas=["adversarial"])
    assert (task / "REVIEW.md").read_text() == "## Verdict: PASS\n"
    # A spec review persists beside the code review rather than over it, and the body it writes keeps
    # its own heading. No `--findings` was supplied, so the footer carries the next step and no derived
    # verdict: `persist` compared nothing, and a `PASS` here would sit under a body that never said so.
    spec_text = (task / "REVIEW.spec.md").read_text()
    assert spec_text.startswith("## Review: Spec\n"), spec_text
    assert spec_text.rstrip().endswith(
        "> Next: approve the revised SPEC.md (Gate 1), then run `crew implement`."), spec_text
    assert "Verdict: PASS" not in spec_text, spec_text


def test_coverage_accepts_a_fully_mapped_diff(tmp: Path) -> None:
    assert check_coverage(*write_map(tmp, ["h1", "h2", "h3"], [["h1", "h2"], ["h3"]])) == {"hunks": 3, "layers": 2}


def test_coverage_rejects_missing_duplicated_and_unknown_hunks(tmp: Path) -> None:
    """Each failure is a hunk nobody was asked to read, or one claimed twice.

    A layer map that passes validation but skips a hunk is the failure mode this gate exists
    for: the review looks complete and one part of the diff was never reviewed.
    """
    known = ["h1", "h2", "h3"]
    cases = {
        "unassigned": [[["h1", "h2"]], "h3"],
        "duplicated": [[["h1", "h2"], ["h2", "h3"]], "both"],
        "unknown": [[["h1", "h2", "h3", "h9"]], "unknown hunk"],
        "empty layer": [[["h1", "h2", "h3"], []], "non-empty"],
        "no layers": [[], "non-empty"],
        "non-string id": [[["h1", ["h2"], "h3"]], "non-string id"],
    }
    for mapping, needle in cases.values():
        with pytest.raises(ValueError, match=needle):
            check_coverage(*write_map(tmp, known, mapping))


def test_coverage_rejects_non_object_hunk_entries_and_malformed_notes(tmp: Path) -> None:
    hunks = tmp / "hunks.json"
    layers = tmp / "layers.json"
    hunks.write_text(json.dumps({"files": [], "hunks": [None]}))
    layers.write_text(json.dumps({"layers": []}))
    with pytest.raises(ValueError, match="every hunk must be an object"):
        check_coverage(hunks, layers)
    hunks.write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}]}))
    layers.write_text(json.dumps({"layers": [{
        "id": "L1", "explainer": "why", "reviewFocus": "- verify", "hunks": ["h1"], "hunkNotes": []
    }]}))
    with pytest.raises(ValueError, match="hunkNotes must be an object"):
        check_coverage(hunks, layers)


def test_persist_strict_runs_coverage_only_when_layers_exist(tmp: Path) -> None:
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n")
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    args = (review_dir, report, no_findings(tmp))
    # No hunk index and no layer map: nothing to cover, so the gate stays out of the way.
    persist(*args, personas=["adversarial"])
    (review_dir / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}]}))
    (review_dir / "layers.json").write_text(
        json.dumps({"layers": [{"id": "L1", "explainer": "why", "reviewFocus": "- verify", "hunks": ["h1"]}]}))
    persist(*args, personas=["adversarial"])
    # An unmapped hunk must block persistence, not warn.
    (review_dir / "hunks.json").write_text(
        json.dumps({"files": [], "hunks": [{"id": "h1"}, {"id": "h2"}]}))
    assert "h2" in refused(*args, personas=["adversarial"])
    # A layer map without an index cannot be checked at all.
    (review_dir / "hunks.json").unlink()
    assert "hunk index" in refused(*args, personas=["adversarial"])
    # A stray map is ignored when the caller opts out.
    persist(*args, personas=["adversarial"], lenient=True)
    # A hunk index with no map means the pre-pass failed: persist, but say coverage was skipped.
    (review_dir / "layers.json").unlink()
    (review_dir / "hunks.json").write_text(json.dumps({"files": [], "hunks": [{"id": "h1"}]}))
    persist(*args, personas=["adversarial"])
    assert "not enforced" in (tmp / "task" / "REVIEW.md").read_text()
    # The gap must reach the persisted artifact, not only stderr: a reader never sees stderr.
    assert "hunk coverage was not enforced" in (review_dir / "REVIEW.md").read_text()


def test_normalize_strict_requires_real_hunk_ids_on_emitted_findings(tmp: Path) -> None:
    hunks, _ = write_map(tmp, ["h1", "h2"], [["h1", "h2"]])
    source = tmp / "c.json"
    base = {"title": "t", "label": "attention", "file": "a.ts", "disposition": "patch",
            "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9",
            "kind": "correctness", "confidence": 4}
    cases = [
        ({**base, "hunks": ["h2"]}, 0, ""),
        (base, 2, "cites no hunk"),
        ({**base, "hunks": ["h9"]}, 2, "unknown hunk"),
        ({**base, "hunks": "h1"}, 2, "list of hunk ids"),
        ({**base, "label": "nit"}, 0, ""),
        ({**base, "disposition": "defer"}, 0, ""),
    ]
    for finding, code, message in cases:
        source.write_text(json.dumps([finding]))
        result = run("normalize", str(source), "--hunks", str(hunks))
        assert result.returncode == code and message in result.stderr, (finding, result.stderr)
    # Without an index there is nothing to check against, so unanchored findings still pass.
    source.write_text(json.dumps([base]))
    assert run("normalize", str(source)).returncode == 0


def test_normalize_strict_merges_duplicate_hunks_and_validates_each_candidate(tmp: Path) -> None:
    hunks, _ = write_map(tmp, ["h1", "h2"], [["h1", "h2"]])
    source = tmp / "c.json"
    base = {"title": "t", "label": "attention", "file": "a.ts", "disposition": "patch",
            "verified": True, "evidence": "a.ts:3", "persona": ["adversarial"],
            "validation": "read a.ts:1-9", "kind": "correctness", "confidence": 4}
    source.write_text(json.dumps([
        {**base, "hunks": ["h1"]},
        {**base, "persona": ["code-quality"], "hunks": ["h2", "h1"]},
    ]))
    result = run("normalize", str(source), "--hunks", str(hunks))
    assert result.returncode == 0, result.stderr
    normalized = json.loads(result.stdout)
    assert normalized["findings"][0]["hunks"] == ["h1", "h2"]
    assert normalized["findings"][0]["persona"] == ["adversarial", "code-quality"]

    # Validation happens before deduplication, so a malformed duplicate cannot disappear.
    source.write_text(json.dumps([{**base, "hunks": ["h1"]}, {**base, "hunks": "h2"}]))
    malformed = run("normalize", str(source), "--hunks", str(hunks))
    assert malformed.returncode == 2 and "list of hunk ids" in malformed.stderr, malformed.stderr


def test_persist_strict_appends_coverage_by_layer(tmp: Path) -> None:
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True)
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    (review_dir / "hunks.json").write_text(
        json.dumps({"files": [], "hunks": [{"id": "h1"}, {"id": "h2"}]}))
    (review_dir / "layers.json").write_text(json.dumps({"layers": [
        {"id": "L1", "title": "Contract", "explainer": "why", "reviewFocus": "- verify", "hunks": ["h1"]},
        {"id": "L2", "explainer": "why", "reviewFocus": "- verify", "hunks": ["h2"]},
    ]}))
    report = tmp / "report.md"
    report.write_text("## Review: changes\n\n1. [attention · 4] **`a.ts:3`** — Guard missing\n"
                      "2. [nit · 5] — Rename\n")
    findings = tmp / "findings.json"
    findings.write_text(json.dumps([
        {"title": "Guard missing", "label": "attention", "disposition": "patch", "hunks": ["h1"],
         "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9",
         "kind": "correctness", "confidence": 4},
        {"title": "Rename", "label": "nit", "disposition": "patch", "kind": "other",
         "confidence": 5},
        {"title": "Old bug", "label": "attention", "disposition": "defer", "kind": "reliability",
         "confidence": 4},
    ]))
    persist(review_dir, report, findings, personas=["adversarial"])
    written = (review_dir / "REVIEW.md").read_text()
    assert "### Coverage by layer" in written
    assert "- Contract (h1): [attention · 4] Guard missing" in written
    assert "- L2 (h2): no findings" in written
    assert "- outside the map: [nit · 5] Rename" in written
    assert "Old bug" not in written.split("### Coverage by layer", 1)[1]
    # The same gate rejects an emitted finding that cites a hunk outside the index.
    findings.write_text(json.dumps([
        {"title": "Ghost", "label": "attention", "disposition": "patch", "hunks": ["h7"],
         "kind": "correctness", "confidence": 4}]))
    assert "unknown hunk" in refused(review_dir, report, findings, personas=["adversarial"])


def test_coverage_checks_each_layer_shape(tmp: Path) -> None:
    """At most eight layers, a reviewFocus on each, and a hunk note only for the layer's own hunk."""
    known = [f"h{index}" for index in range(1, 10)]
    hunks, _ = write_map(tmp, known, [known])
    layer = {"id": "L1", "explainer": "why", "reviewFocus": "- verify", "hunks": known}
    cases = (
        ([{**layer, "id": f"L{i}", "hunks": [hunk]} for i, hunk in enumerate(known, 1)], "exceeds the maximum of 8"),
        ([{key: value for key, value in layer.items() if key != "reviewFocus"}], "reviewFocus is missing"),
        ([{**layer, "hunks": known[:1]}, {**layer, "id": "L2", "hunks": known[1:], "hunkNotes": {"h1": "note"}}], "not in its hunks"),
        ([{**layer, "hunkNotes": {"h2": "note"}}], None),
    )
    layers = tmp / "shaped.json"
    for mapping, needle in cases:
        layers.write_text(json.dumps({"layers": mapping}))
        if needle is None:
            check_coverage(hunks, layers)
            continue
        with pytest.raises(ValueError, match=needle):
            check_coverage(hunks, layers)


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


def test_spec_context_keeps_builder_sections_for_product_flow_only(tmp: Path) -> None:
    spec = tmp / "SPEC.md"
    spec.write_text(SPEC)
    flow = run("spec-context", "--persona", "product-flow", str(spec))
    assert flow.returncode == 0 and flow.stdout == SPEC
    other = run("spec-context", "--persona", "reviewer-adversarial", str(spec))
    assert other.returncode == 0, other.stderr
    assert "## Acceptance criteria" in other.stdout and "parse(\"\") raises" in other.stdout
    assert "Task 1" not in other.stdout and "lexer already strips" not in other.stdout
    assert "Tasks and Hints omitted" in other.stdout


def test_the_contract_lists_exactly_the_label_vocabulary() -> None:
    from crew.core.review.review_vocabulary import LABELS

    contract = (Path(__file__).resolve().parents[2] / ".cursor/agents/references/reviewer-contract.md").read_text()
    assert set(re.findall(r"^\| `\[([a-z ]+)\]` \|", contract, re.M)) == LABELS


@pytest.mark.parametrize("text", [SPEC, "no heading\n", "intro\n```md\n## inside a fence\n```\n## Real\nbody\n", ""])
def test_markdown_sections_round_trip_and_skip_a_fenced_heading(text: str) -> None:
    from crew.lib.markdown import render, sections

    found = sections(text)
    assert render(found, separator=None) == text
    assert "## inside a fence" not in [part.heading for part in found]


# The section every package ends with; the helper appends it so each row tests only its own rule.
QUESTIONS = "\n---\n\n## Questions for this lens\n\n1. Can an empty token reach parseToken?\n2. Who catches EmptyTokenError?\n"


CONTRACT_READS = "## Finding things in the codebase\n\nStop calling tools at your budget.\n\n"


def write_packages(tmp: Path, packages: dict[str, str], stamped: bool = True) -> Path:
    """Packages as the current assembler leaves them: both contract parts, the questions section, and the stamp
    in manifest.json."""
    task = tmp / "task"
    review_dir = task / "review" / "20261118150000"
    review_dir.mkdir(parents=True)
    (task / "SPEC.md").write_text(SPEC)
    for persona, text in packages.items():
        (review_dir / f"{persona}.in.md").write_text(CONTRACT_READS + text + QUESTIONS)
    if stamped:
        (review_dir / "manifest.json").write_text(json.dumps({"personas": {"questions_rule": True}}))
    return review_dir


def check_packages(review_dir: Path, *personas: str, mode: str = "self") -> subprocess.CompletedProcess:
    """The package rules `review-dispatch` applies before any prompt goes out: exit 1 with the problems, else 0."""
    from crew.core.review.review_coverage import package_problems

    found = package_problems(review_dir, list(personas), mode)
    return subprocess.CompletedProcess([], 1 if found else 0, "", "; ".join(found))


@pytest.mark.parametrize("questions, problem", [
    ("", "has no `## Questions for this lens` section"),
    ("\n## Questions for this lens\n\n1. Only one?\n\n## Next\n- not a question\n", "asks 1 question(s)"),
    ("\n## Questions for this lens\n\n" + "".join(f"- q{n}?\n" for n in range(6)), "asks 6 question(s)"),
    # A pasted prompt quoting the heading comes first; the section the assembler appends last is the one counted.
    ("\n## Questions for this lens\n\n1. a?\n2. b?\n\n# Prompt tier\n\n## Questions for this lens\n\n1. only?\n",
     "asks 1 question(s)"),
    # Nested bullets belong to their question, so this is 2 questions, not 6.
    ("\n## Questions for this lens\n\n1. a?\n   - x\n   - y\n2. b?\n   - z\n   - w\n", None),
])
def test_check_packages_requires_two_to_five_lens_questions(tmp: Path, questions: str, problem: str | None) -> None:
    review_dir = write_packages(tmp, {})
    (review_dir / "adversarial.in.md").write_text("## Spec\nshort\n" + questions)
    result = check_packages(review_dir, "adversarial")
    if problem is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode == 1 and problem in result.stderr, result.stderr


@pytest.mark.parametrize("mode", ["spec", "idea", "self"])
def test_check_packages_requires_the_second_contract_part_in_hand_built_packages(tmp: Path, mode: str) -> None:
    """Spec and idea packages are composed by hand; one missing `reviewer-reads.md` loses the tool budget and the
    lookups pointer. Diff-mode packages come from the assembler, which always appends it."""
    review_dir = write_packages(tmp, {"adversarial": "## Spec\nshort\n"})
    path = review_dir / "adversarial.in.md"
    path.write_text(path.read_text().replace(CONTRACT_READS, ""))
    result = check_packages(review_dir, "adversarial", mode=mode)
    refused = "adversarial.in.md has no `## Finding things in the codebase` section" in result.stderr
    assert (result.returncode, refused) == ((1, True) if mode != "self" else (0, False)), result.stderr


def test_check_packages_rejects_copied_tasks_outside_product_flow(tmp: Path) -> None:
    review_dir = write_packages(tmp, {"product-flow": SPEC, "adversarial": SPEC,
                                      "code-quality": "## Spec\n## Summary\nshort\n"})
    result = check_packages(review_dir, "product-flow", "adversarial", "code-quality")
    assert result.returncode == 1
    assert "adversarial.in.md carries the spec's Tasks/Hints" in result.stderr
    assert "product-flow" not in result.stderr and "code-quality" not in result.stderr
    # A spec review sends every persona the whole spec, so the rule does not apply there.
    assert check_packages(review_dir, "adversarial", mode="spec").returncode == 0


def test_check_packages_rejects_generated_hunks_and_persist_strict_agrees(tmp: Path) -> None:
    lock = "diff --git a/yarn.lock b/yarn.lock\n--- a/yarn.lock\n+++ b/yarn.lock\n@@ -1 +1 @@\n-a\n+b\n"
    review_dir = write_packages(tmp, {"adversarial": lock})
    (review_dir / "hunks.json").write_text(json.dumps({
        "files": [{"path": "yarn.lock", "generated": True, "hunkIds": ["h1"]}],
        "hunks": [{"id": "h1", "file": "yarn.lock"}]}))
    result = check_packages(review_dir, "adversarial")
    assert result.returncode == 1 and "generated file yarn.lock" in result.stderr
    (review_dir / "adversarial.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Verdict: PASS\n")
    # A directory packaged before package.diff existed is not held to the package rules.
    persist(review_dir, report, no_findings(tmp), personas=["adversarial"])
    (review_dir / "package.diff").write_text("")
    assert "generated file yarn.lock" in refused(review_dir, report, no_findings(tmp), personas=["adversarial"])
    collapsed = lock.split("@@")[0] + "# yarn.lock: likely generated, +1/-1 lines omitted (h1)\n"
    (review_dir / "adversarial.in.md").write_text(collapsed + QUESTIONS)
    assert check_packages(review_dir, "adversarial").returncode == 0


def test_check_packages_copied_line_threshold_is_two(tmp: Path) -> None:
    one = "- [ ] Task 1: add EmptyTokenError to src/parser/errors.ts and export it"
    two = one + "\n- [ ] Task 2: throw it from parseToken in src/parser/parse.ts before lookup"
    review_dir = write_packages(tmp, {"adversarial": one})
    assert check_packages(review_dir, "adversarial").returncode == 0
    (review_dir / "adversarial.in.md").write_text(two)
    assert check_packages(review_dir, "adversarial").returncode == 1


def test_check_packages_refuses_a_run_with_no_package(tmp: Path) -> None:
    review_dir = write_packages(tmp, {"adversarial": "clean"})
    assert check_packages(review_dir, "adversarial", "code-quality").returncode == 0
    empty = check_packages(review_dir, "architecture")
    assert empty.returncode == 1 and "no <persona>.in.md found" in empty.stderr


def test_check_packages_matches_git_quoted_header_paths(tmp: Path) -> None:
    quoted = 'diff --git "a/lock files/yarn.lock" "b/lock files/yarn.lock"\n@@ -1 +1 @@\n-a\n+b\n'
    review_dir = write_packages(tmp, {"adversarial": quoted})
    (review_dir / "hunks.json").write_text(json.dumps({
        "files": [{"path": "lock files/yarn.lock", "byName": True, "generated": True, "hunkIds": ["h1"]}],
        "hunks": [{"id": "h1", "file": "lock files/yarn.lock"}]}))
    result = check_packages(review_dir, "adversarial")
    assert result.returncode == 1 and "generated file lock files/yarn.lock" in result.stderr


def test_kind_is_required_at_normalize_validated_and_normalized(tmp: Path) -> None:
    """The `kind` field's rules, and the requirement the 2026-11-22 measurement added.

    Absence was legal because every recorded review predates the field; measured, that exemption
    cost the whole axis — 713 of 719 findings carried no `kind`. It is now required, `--lenient`
    is how a legacy artifact is re-read, padding and case are normalized rather than rejected, a
    typo is refused with the vocabulary named, and `kind` stays out of the fingerprint so
    re-classifying a finding cannot create a second one.
    """
    source = tmp / "c.json"
    base = {"title": "t", "label": "nit", "file": "a.ts", "disposition": "patch", "confidence": 5}

    def normalize(payload: list[dict], *flags: str) -> subprocess.CompletedProcess:
        source.write_text(json.dumps(payload))
        return run("normalize", str(source), *flags)

    missing = normalize([base])
    assert missing.returncode == 2, "an absent kind is no longer legal"
    assert "has no kind" in missing.stderr
    from crew.core.review.review_vocabulary import KINDS

    for value in sorted(KINDS):
        assert value in missing.stderr, f"the rejection must name {value}: {missing.stderr}"
    assert normalize([base], "--lenient").returncode == 0, "a legacy artifact stays readable"
    padded = normalize([{**base, "kind": "  Security "}])
    assert padded.returncode == 0
    assert json.loads(padded.stdout)["findings"][0]["kind"] == "security"
    typo = normalize([{**base, "kind": "securty"}])
    assert typo.returncode == 2 and "invalid kind" in typo.stderr
    # Identity is the defect, not its classification: same file, label and title means one finding.
    plain = json.loads(normalize([{**base, "kind": "other"}]).stdout)["findings"][0]["fingerprint"]
    classified = json.loads(normalize([{**base, "kind": "security"}]).stdout)["findings"][0]["fingerprint"]
    assert plain == classified


RAW_REPLY = NONE


def provenance_review(tmp: Path, personas: tuple[str, ...]) -> tuple[Path, Path]:
    """A review directory with a package per persona and a clean report, ready for save-out."""
    review_dir = tmp / "task" / "review" / "20261126000000"
    review_dir.mkdir(parents=True)
    for persona in personas:
        (review_dir / f"{persona}.in.md").write_text("package")
    report = tmp / "report.md"
    report.write_text("## Review: changes\n")
    return review_dir, report


def save_out(review_dir: Path, persona: str, text: str, *flags: str) -> subprocess.CompletedProcess:
    """In process: `save-out` reads `sys.stdin.buffer`, which the runner must provide."""
    return cli(TOOL, "save-out", "--review-dir", str(review_dir), "--persona", persona, "--harness", "cursor", *flags, stdin=text)


def persist_args(review_dir: Path, report: Path, personas: tuple[str, ...], **fields: object) -> tuple[tuple, dict]:
    findings = review_dir.parent.parent / "findings.json"
    findings.write_text("[]") if not findings.exists() else None
    return (review_dir, report, findings), {"mode": "changes", "personas": list(personas), **fields}


def persist_dir(review_dir: Path, report: Path, personas: tuple[str, ...], **fields: object) -> Persisted:
    args, given = persist_args(review_dir, report, personas, **fields)
    return persist(*args, **given)


def test_save_out_stores_the_raw_reply_with_provenance(tmp: Path) -> None:
    """The reply passes through byte for byte; the record carries who, when and a content hash."""
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    raw = RAW_REPLY.replace("\n", "\r\n")
    saved = save_out(review_dir, "adversarial", raw, "--agent-id", "agent-1", "--model", "m-1")
    assert saved.returncode == 0, saved.stderr
    assert json.loads(saved.stdout)["saved"] == str(review_dir / "adversarial.out.md"), saved.stdout
    assert (review_dir / "adversarial.out.md").read_bytes() == raw.encode(), "raw bytes, not a rewrite"
    record = json.loads((review_dir / "adversarial.provenance.json").read_text())
    assert record["schema_version"] == 1 and record["harness"] == "cursor"
    assert record["agent_id"] == "agent-1" and record["model"] == "m-1" and record["time"]
    assert len(record["sha256"]) == 64
    assert save_out(review_dir, "code-quality", RAW_REPLY).returncode == 0
    nulls = json.loads((review_dir / "code-quality.provenance.json").read_text())
    assert nulls["agent_id"] is None and nulls["model"] is None, "unknown ids are null, not guessed"
    persist_dir(review_dir, report, ("adversarial", "code-quality"))
    assert "provenance: verified" in (review_dir / "REVIEW.md").read_text()


def test_persist_rejects_a_reply_edited_after_save_out(tmp: Path) -> None:
    review_dir, report = provenance_review(tmp, ("adversarial",))
    assert save_out(review_dir, "adversarial", RAW_REPLY).returncode == 0
    (review_dir / "adversarial.out.md").write_text("Added later.\n" + RAW_REPLY)
    args, given = persist_args(review_dir, report, ("adversarial",))
    reason = refused(*args, **given)
    assert "sha256" in reason and "adversarial" in reason
    assert not (review_dir / "REVIEW.md").exists()


def test_persist_passes_a_review_directory_without_provenance_as_legacy(tmp: Path) -> None:
    """Tamper evidence applies to new reviews only: an absent record is legacy, not a failure."""
    review_dir, report = provenance_review(tmp, ("adversarial",))
    (review_dir / "adversarial.out.md").write_text(RAW_REPLY)
    persist_dir(review_dir, report, ("adversarial",))
    text = (review_dir / "REVIEW.md").read_text()
    assert "provenance: absent (legacy)" in text
    assert not text.startswith("Degraded:"), "a legacy review is never reported as degraded"


def test_a_resumed_persona_does_not_trip_the_shared_agent_id_check(tmp: Path) -> None:
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    assert save_out(review_dir, "adversarial", RAW_REPLY, "--agent-id", "agent-1").returncode == 0
    # The same persona answers again after a resume, and a null id never counts as shared.
    assert save_out(review_dir, "adversarial", RAW_REPLY, "--agent-id", "agent-1", "--resume").returncode == 0
    assert save_out(review_dir, "code-quality", RAW_REPLY).returncode == 0
    done = persist_dir(review_dir, report, ("adversarial", "code-quality"))
    assert not (review_dir / "REVIEW.md").read_text().startswith("Degraded:") and not done.degraded


def test_distinct_agent_ids_are_not_degraded(tmp: Path) -> None:
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    save_out(review_dir, "adversarial", RAW_REPLY, "--agent-id", "agent-1")
    save_out(review_dir, "code-quality", RAW_REPLY, "--agent-id", "agent-2")
    persist_dir(review_dir, report, ("adversarial", "code-quality"))
    assert "Verdict: PASS" in (review_dir / "REVIEW.md").read_text()


RESUMED = answer(clause="re-emitted in full after the resume")
PROBE_REPLY = '```crew-reply\n{"results": [], "tree": "clean"}\n```\n'


def capture_hook(tmp: Path, prompt: str, agent: str, reply: str, handback: bool = True) -> subprocess.CompletedProcess:
    """Run Claude Code's SubagentStop through crew-hook.py on a fixture transcript: the dispatch prompt, then one assistant turn that hands back
    `reply` after the text `Handed back.` (the payload's `last_assistant_message`), or, without `handback`, says
    `reply` as its final text, which `last_assistant_message` then carries, as Claude Code documents."""
    home = tmp / "home"
    if not (home / ".agent" / "bin" / "crew-review-findings.py").exists():
        (home / ".agent" / "bin").mkdir(parents=True, exist_ok=True)
        (home / ".agent" / "bin" / "crew-review-findings.py").symlink_to(launcher("crew-review-findings.py"))
    content = [{"type": "text", "text": "Reviewing." if handback else reply}]
    if handback:
        content.append({"type": "tool_use", "name": "SubagentHandback", "input": {"message": reply}})
    usage = {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    lines = [{"type": "user", "message": {"role": "user", "content": prompt}},
             {"type": "assistant", "message": {"role": "assistant", "model": "m-1", "content": content, "usage": usage}}]
    path = tmp / f"{agent}-{len(list(tmp.glob('*.jsonl')))}.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    payload = {"hook_event_name": "SubagentStop", "agent_id": agent, "agent_type": "general-purpose",
               "agent_transcript_path": str(path), "last_assistant_message": "Handed back." if handback else reply}
    return hook(home, payload)


def marker(review_dir: Path, persona: str) -> str:
    done = run("expect", "--review-dir", str(review_dir), "--persona", persona)
    assert done.returncode == 0 and (review_dir / f"{persona}.expect").is_file(), done.stderr
    return done.stdout.strip()


@pytest.mark.parametrize("persona,handback", [("adversarial", True), ("adversarial", False), ("probe", True)])
def test_capture_hook_saves_the_reply_its_marker_names(tmp: Path, persona: str, handback: bool) -> None:
    """The handback message (else the last assistant message) is saved with the hook's harness, agent id and model;
    the `.expect` file stays and the record keeps its nonce as consumed."""
    review_dir, _ = provenance_review(tmp, (persona,))
    line = marker(review_dir, persona)
    reply = PROBE_REPLY if persona == "probe" else RAW_REPLY
    done = capture_hook(tmp, f"{line}\n\nReview this package.", "a1", reply, handback)
    assert done.returncode == 0 and "capture-reply: saved" in done.stdout, (done.stdout, done.stderr)
    assert (review_dir / f"{persona}.out.md").read_text() == reply
    record = json.loads((review_dir / f"{persona}.provenance.json").read_text())
    assert (record["harness"], record["agent_id"], record["model"], record["resumed"]) == ("claude-code", "a1", "m-1", False)
    assert record["nonce"] == line.split()[-1] and (review_dir / f"{persona}.expect").exists()
    assert not (review_dir / f"{persona}.unanswered").exists()


@pytest.mark.parametrize("case,says", [("quoted marker", "adversarial: no adversarial.expect for this marker; nothing saved"),
                                       ("wrong nonce", "the marker's nonce does not match adversarial.expect; nothing saved"),
                                       ("a name collision", "answers another dispatch (a name collision); kept")])
def test_capture_hook_saves_nothing_it_cannot_trust(tmp: Path, case: str, says: str) -> None:
    """A marker with no `.expect`, a nonce that does not match, or a second dispatch under a name whose `.out.md`
    answers an earlier marker: nothing is written, each for its own stated reason."""
    review_dir, _ = provenance_review(tmp, ("adversarial",))
    line = f"crew-review-out: {review_dir} adversarial {'0' * 32}"
    if case != "quoted marker":
        real = marker(review_dir, "adversarial")
        line = real if case == "a name collision" else line
    if case == "a name collision":
        assert "saved" in capture_hook(tmp, marker(review_dir, "adversarial"), "a2", RAW_REPLY).stdout
        (review_dir / "adversarial.expect").write_text(line.split()[-1] + "\n")
    done = capture_hook(tmp, f"Quoting a dispatch:\n{line}\n", "a1", RESUMED)
    assert done.returncode == 0 and says in done.stdout, done.stdout
    out = review_dir / "adversarial.out.md"
    assert (out.read_text() == RAW_REPLY) if case == "a name collision" else not out.exists()
    assert (review_dir / "adversarial.expect").exists() is (case != "quoted marker")


@pytest.mark.parametrize("accepted", [True, False])
def test_capture_hook_records_usage_through_an_accepted_marker_only(tmp: Path, accepted: bool) -> None:
    """With no `crew-task:` line, the task above the review directory gets the persona's `agent_end` only when the marker
    was accepted; a quoted marker the nonce check refused records nothing there."""
    task = tmp / "home" / ".agent" / "tasks" / "T"
    review_dir = task / "review" / "20261127000000"
    review_dir.mkdir(parents=True)
    (task / "SPEC.md").write_text("# T\n\n## Status\nIMPLEMENTING\n")
    (review_dir / "adversarial.in.md").write_text("package")
    line = marker(review_dir, "adversarial") if accepted else f"crew-review-out: {review_dir} adversarial {'0' * 32}"
    done = capture_hook(tmp, f"{line}\nReview this package.", "a1", RAW_REPLY)
    progress = (task / "PROGRESS.md").read_text() if (task / "PROGRESS.md").exists() else ""
    recorded = '"event":"agent_end","agent":"general-purpose","persona":"adversarial","agent_id":"a1","tokens":150'
    assert done.returncode == 0 and (recorded in progress) is accepted, (
        done.stdout, progress)


def test_capture_hook_resumes_its_own_reply_and_persist_accepts_the_folder(tmp: Path) -> None:
    """A second reply to the same marker is the reply, the first kept as `.prev.md` and the pending mark cleared;
    persist verifies the folder."""
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    first = marker(review_dir, "adversarial")
    blocked = json.loads(capture_hook(tmp, first, "a1", "- see above\n").stdout)
    assert blocked["decision"] == "block" and blocked["reason"].startswith("deliver now:"), blocked
    assert (review_dir / "adversarial.unanswered").exists()
    assert "resumed" in capture_hook(tmp, first, "a1", RESUMED).stdout
    assert (review_dir / "adversarial.out.md").read_text() == RESUMED
    assert (review_dir / "adversarial.prev.md").read_text() == "- see above\n"
    assert not (review_dir / "adversarial.unanswered").exists()
    assert json.loads((review_dir / "adversarial.provenance.json").read_text())["resumed"] is True
    assert "saved" in capture_hook(tmp, marker(review_dir, "code-quality"), "a2", RAW_REPLY).stdout
    persist_dir(review_dir, report, ("adversarial", "code-quality"))
    assert "provenance: verified" in (review_dir / "REVIEW.md").read_text()


def degraded_findings(tmp: Path, label: str | None) -> None:
    rows = [] if label is None else [{
        "title": "Missing null guard", "label": label, "file": "a.ts", "line": 3, "kind": "correctness",
        "disposition": "patch", "verified": True, "confidence": 4, "evidence": "a.ts:3@abc1234",
        "validation": "read the call site and confirmed the guard is absent",
        "excerpt": "const value = row.data;\nvalue.length;"}]
    (tmp / "task" / "findings.json").write_text(json.dumps(rows))


def test_a_shared_agent_id_is_a_degraded_review_capped_at_warn(tmp: Path) -> None:
    """One agent playing two lenses is persisted, not refused: banner, report line, PASS becomes WARN."""
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    save_out(review_dir, "adversarial", RAW_REPLY, "--agent-id", "agent-1")
    save_out(review_dir, "code-quality", RAW_REPLY, "--agent-id", "agent-1")
    degraded_findings(tmp, None)
    done = persist_dir(review_dir, report, ("adversarial", "code-quality"))
    text = (review_dir / "REVIEW.md").read_text()
    assert text.startswith("Degraded: 1 agent, 2 lenses"), text[:80]
    assert "\nVerdict: WARN\n" in text and "Verdict: PASS" not in text
    assert (done.degraded, done.verdict) == ("Degraded: 1 agent, 2 lenses", "WARN")


def test_a_declared_degraded_review_keeps_block_as_block(tmp: Path) -> None:
    """A fork that plays every lens has no ids to compare, so the orchestrator declares it; BLOCK stays BLOCK."""
    review_dir, report = provenance_review(tmp, ("adversarial", "code-quality"))
    for persona in ("adversarial", "code-quality"):
        save_out(review_dir, persona, RAW_REPLY, "--degraded")
    degraded_findings(tmp, "blocking")
    persist_dir(review_dir, report, ("adversarial", "code-quality"), files=["a.ts"])
    text = (review_dir / "REVIEW.md").read_text()
    assert text.startswith("Degraded: 1 agent, 2 lenses") and "\nVerdict: BLOCK\n" in text


def candidate(title: str, line: int, label: str = "attention", persona: str = "adversarial", **extra) -> dict:
    return {"title": title, "label": label, "kind": "correctness", "file": "a.ts", "line": line,
            "persona": persona, "disposition": "patch", "verified": True, "confidence": 4,
            "evidence": f"a.ts:{line}", "validation": "read the call site", **extra}


def consolidate_raw(directory: Path, rows: list) -> tuple[Path, subprocess.CompletedProcess]:
    """The consolidation step of `review-finish`: raw candidates grouped into the draft `candidates.json`."""
    from crew.core.review.review_consolidate import draft

    directory.mkdir(parents=True, exist_ok=True)
    (directory / "raw-candidates.json").write_text(json.dumps(rows))
    (directory / "hunks.json").write_text(json.dumps({"files": [], "hunks": [
        {"id": "h1", "file": "a.ts", "lines": [{"t": "+", "s": "x", "n": n} for n in range(1, 8)]},
        {"id": "h2", "file": "a.ts", "lines": [{"t": "+", "s": "x", "n": n} for n in range(20, 30)]}]}))
    draft(directory)
    return directory, subprocess.CompletedProcess([], 0, "", "")


def render(review_dir: Path) -> int:
    """The render step of `review-finish`: `report.md` from `consolidation.json`."""
    from crew.core.review.review_consolidate import render_report

    render_report(review_dir, "changes")
    return 0


def test_consolidate_groups_overlap_only_and_never_rewrites_a_label(tmp: Path) -> None:
    """Same file and overlapping lines group; a second defect ten lines away stays its own finding."""
    rows = [candidate("Missing null guard", 3, "blocking", "adversarial", line_end=5),
            candidate("Guard absent on empty row", 4, "attention", "code-quality"),
            candidate("Off by one in the loop", 25, "attention", "architecture")]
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
    assert done.returncode == 0 and json.loads((apart / "candidates.json").read_text())["groups"] == [], \
        "two distinct defects 10 lines apart stay two findings"
    normalized = run("normalize", str(review_dir / "candidates.json"), "--hunks", str(review_dir / "hunks.json"),
                     "--output", str(review_dir / "consolidation.json"))
    assert normalized.returncode == 0, normalized.stderr


def test_consolidation_renders_a_report_persist_accepts(tmp: Path) -> None:
    """`report.md` carries each finding's body (its comment's first paragraph) and a blocking finding's excerpt, so
    it is the reply verbatim; persist accepts it and lists the stdin-saved (`manual`) reply under `### Reviewers`."""
    body = "Could `row` be null here? The caller passes `None` on an empty page.\n\nSecond paragraph stays out."
    rows = [candidate("Missing null guard", 3, "blocking", "adversarial", comment=body,
                      excerpt="const value = row.data;"),
            candidate("Guard absent on empty row", 3, "attention", "adversarial")]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    consolidation = review_dir / "consolidation.json"
    assert run("normalize", str(review_dir / "candidates.json"), "--output", str(consolidation)).returncode == 0
    render(review_dir)
    text = (review_dir / "report.md").read_text()
    assert "merged 1 duplicates" in text and "originals:" in text and "Guard absent on empty row" in text, text
    assert text.count("\n1. [blocking") == 1 and "\n2. " not in text, text
    assert "   Could `row` be null here? The caller passes `None` on an empty page.\n" in text, text
    assert "Second paragraph" not in text and "   ```\n   const value = row.data;\n   ```\n" in text, text
    out_dir = tmp / "task" / "review" / "20261126000000"
    out_dir.mkdir(parents=True)
    (out_dir / "adversarial.in.md").write_text("package")
    assert save_out(out_dir, "adversarial", RAW_REPLY).returncode == 0
    persist(out_dir, review_dir / "report.md", consolidation, mode="changes", personas=["adversarial"], files=["a.ts"])
    review = (out_dir / "REVIEW.md").read_text()
    assert "Verdict: BLOCK" in review and json.loads((out_dir / "adversarial.provenance.json").read_text())["source"] == "manual"
    assert "### Reviewers\n\n- adversarial: reply saved by hand (`save-out` from stdin)" in review, review


def test_save_out_from_transcript_extracts_the_reply_and_checks_its_marker(tmp: Path) -> None:
    """`save-out --from-transcript` saves the transcript's reply as the hook would, `source: transcript`, and persist
    lists nothing under `### Reviewers`; a transcript whose marker names another persona is refused."""
    review_dir, report = provenance_review(tmp, ("adversarial",))
    line = marker(review_dir, "adversarial")
    path = tmp / "t.jsonl"
    path.write_text("".join(json.dumps(item) + "\n" for item in [
        {"role": "user", "message": {"content": [{"type": "text", "text": f"<user_query>\n{line}\n</user_query>"}]}},
        {"role": "assistant", "message": {"content": [{"type": "text", "text": RAW_REPLY}]}}]))
    wrong = run("save-out", "--review-dir", str(review_dir), "--persona", "code-quality", "--harness", "cursor",
                "--from-transcript", str(path))
    assert wrong.returncode == 2 and "not " in wrong.stderr, wrong
    done = run("save-out", "--review-dir", str(review_dir), "--persona", "adversarial", "--harness", "cursor",
               "--from-transcript", str(path))
    assert done.returncode == 0 and "save-out: saved" in done.stdout, (done.stdout, done.stderr)
    assert (review_dir / "adversarial.out.md").read_text() == RAW_REPLY
    record = json.loads((review_dir / "adversarial.provenance.json").read_text())
    assert (record["source"], record["nonce"], record["harness"]) == ("transcript", line.split()[-1], "cursor")
    persist_dir(review_dir, report, ("adversarial",))
    assert "### Reviewers" not in (review_dir / "REVIEW.md").read_text()


def test_two_groups_with_one_title_keep_their_own_originals(tmp: Path) -> None:
    rows = [candidate("Same title", 3, "blocking"), candidate("Duplicate of the first group", 3, "attention"),
            candidate("Same title", 25, "attention"), candidate("Duplicate of the second group", 25, "nit")]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    assert len(json.loads((review_dir / "candidates.json").read_text())["groups"]) == 2
    assert run("normalize", str(review_dir / "candidates.json"), "--output", str(review_dir / "consolidation.json")).returncode == 0
    assert render(review_dir) == 0
    text = (review_dir / "report.md").read_text()
    first, second = text.split("\n2. ")
    assert "Duplicate of the first group" in first and "Duplicate of the second group" not in first, text
    assert "Duplicate of the second group" in second and "Duplicate of the first group" not in second, text


def test_different_kinds_at_one_line_stay_separate_findings(tmp: Path) -> None:
    rows = [candidate("Wrong result", 3, "attention"), candidate("Unescaped input", 3, "attention", kind="security"),
            candidate("Also wrong", 3, "nit")]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    draft = json.loads((review_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in draft["findings"]}
    assert kinds["Unescaped input"] == "patch" and "group" not in draft["findings"][1], draft
    assert kinds["Also wrong"] == "merged" and len(draft["groups"]) == 1, draft["groups"]


def test_a_deferred_finding_never_absorbs_an_emitted_one(tmp: Path) -> None:
    """Only patch and decide findings group; a defer or dropped member keeps its own disposition."""
    rows = [candidate("Pre-existing crash", 3, "blocking", disposition="defer"),
            candidate("New guard missing", 3, "attention"),
            candidate("Dropped duplicate", 3, "attention", disposition="dropped")]
    review_dir, done = consolidate_raw(tmp / "review", rows)
    assert done.returncode == 0, done.stderr
    draft = json.loads((review_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in draft["findings"]}
    assert kinds == {"Pre-existing crash": "defer", "New guard missing": "patch", "Dropped duplicate": "dropped"}, kinds
    assert draft["groups"] == [] and all("group" not in f for f in draft["findings"]), draft
    rows = [candidate("Decide this", 3, "blocking", disposition="decide", line_end=5), candidate("Patch this", 4, "attention"),
            candidate("Deferred", 4, "blocking", disposition="defer")]
    review_dir, done = consolidate_raw(tmp / "mixed", rows)
    draft = json.loads((review_dir / "candidates.json").read_text())
    kinds = {f["title"]: f.get("disposition") for f in draft["findings"]}
    assert kinds == {"Decide this": "decide", "Patch this": "merged", "Deferred": "defer"}, kinds
    assert draft["groups"][0]["members"] == ["Decide this", "Patch this"], draft["groups"]


def test_a_hand_set_anchor_marker_is_not_trusted(tmp: Path) -> None:
    source = tmp / "c.json"
    doc = {**candidate("Stale doc", 1, "attention"), "file": "README.md", "evidence": "README.md:1", "outside_diff": True}
    source.write_text(json.dumps([doc]))
    done = run("normalize", str(source), "--files", "a.ts")
    assert done.returncode == 2, "an incoming anchor marker must not skip the evidence-in-set rule: " + done.stdout


def anchored_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null", "PATH": os.environ["PATH"]}
    (repo / "a.ts").write_text("x\n")
    (repo / "README.md").write_text("docs\n")
    for command in (["init", "-q"], ["add", "a.ts", "README.md"], ["commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(repo), *command], check=True, env=env, capture_output=True)
    (repo / "scratch.md").write_text("untracked\n")
    return repo


def test_an_anchor_outside_the_diff_must_be_tracked_and_blocking_needs_a_read_line(tmp: Path) -> None:
    repo = anchored_repo(tmp)
    source = tmp / "c.json"

    def normalize_with(finding: dict) -> subprocess.CompletedProcess:
        source.write_text(json.dumps([finding]))
        return run("normalize", str(source), "--files", "a.ts", "--repo", str(repo), "--head", "HEAD")

    doc = {**candidate("Stale doc", 1, "attention"), "file": "README.md", "evidence": "README.md:1"}
    ok = normalize_with(doc)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["findings"][0]["outside_diff"] is True, "marked, and no hunk id demanded"
    untracked = normalize_with({**doc, "file": "scratch.md", "evidence": "scratch.md:1"})
    assert untracked.returncode == 2 and "not a tracked file" in untracked.stderr, untracked.stderr
    unread = normalize_with({**doc, "label": "blocking"})
    assert unread.returncode == 2 and "line_read" in unread.stderr, unread.stderr
    assert normalize_with({**doc, "label": "blocking", "line_read": True}).returncode == 0
    source.write_text(json.dumps([doc]))
    assert run("normalize", str(source), "--files", "a.ts").returncode == 2, "without --repo the old rule stands"
    # A PR head the checkout does not hold: the refusal names the PR-mode call.
    absent = run("normalize", str(source), "--files", "a.ts", "--repo", str(repo), "--head", "f" * 40)
    assert absent.returncode == 2 and "leave out --repo and --head" in absent.stderr, absent.stderr


def test_persist_needs_findings_outside_pr_mode(tmp: Path) -> None:
    report = tmp / "bare.md"
    report.write_text("## Review: changes\n")
    assert "requires --findings" in refused(tmp / "task" / "review" / "ts", report, mode="changes")


def candidate_file(tmp: Path, **overrides: object) -> Path:
    """One verified, anchored attention finding at confidence 4; an override replaces a field, None drops it."""
    finding = {"title": "Guard missing", "label": "attention", "file": "a.ts", "line": 3, "disposition": "patch",
               "verified": True, "evidence": "a.ts:3", "kind": "correctness", "confidence": 4,
               "validation": "read a.ts:1-9; the guard is absent"}
    for key, value in overrides.items():
        if value is None:
            finding.pop(key, None)
        else:
            finding[key] = value
    source = tmp / "candidates.json"
    source.write_text(json.dumps([finding]))
    return source


def gated_persist(tmp: Path, mode: str, files: tuple[str, ...] = (), **overrides: object) -> tuple[tuple, dict]:
    review_dir = tmp / "task" / "review" / "ts"
    review_dir.mkdir(parents=True, exist_ok=True)
    (review_dir / "adversarial.in.md").write_text("in")
    (review_dir / "adversarial.out.md").write_text(NONE)
    report = tmp / "report.md"
    report.write_text("## Review: Spec\n" if mode == "spec" else "## Verdict: WARN\n\n1. [attention · 4] **`a.ts:3`** — Guard missing\n")
    return (review_dir, report, candidate_file(tmp, **overrides)), {"mode": mode, "personas": ["adversarial"], "files": list(files)}


def test_persist_applies_the_gates_without_a_flag_and_lenient_is_the_escape(tmp: Path) -> None:
    """The enforced call is the default, in every mode, and a gated run writes nothing."""
    for mode, files in (("changes", ("a.ts",)), ("spec", ())):
        args, given = gated_persist(tmp / mode, mode, files, validation=None)
        assert "records no validation sentence" in refused(*args, **given), mode
        assert not (args[0] / "REVIEW.md").exists() and not (tmp / mode / "task" / "REVIEW.spec.md").exists()
    args, given = gated_persist(tmp / "lenient", "changes", ("a.ts",), validation=None)
    persist(*args, **given, lenient=True)
    assert (args[0] / "REVIEW.md").is_file()


def test_kind_is_required_at_persist_and_names_every_value(tmp: Path) -> None:
    args, given = gated_persist(tmp, "changes", kind=None)
    reason = refused(*args, **given)
    for value in ("has no kind", "security", "correctness", "reliability", "documentation", "testing", "other"):
        assert value in reason, f"the rejection must name {value}: {reason}"
    assert not (args[0] / "REVIEW.md").exists()
    persist(*args, **given, lenient=True)


def outcome_dir(tmp: Path) -> Path:
    directory = tmp / "task" / "review" / "20261122120000"
    directory.mkdir(parents=True)
    (directory / "findings.json").write_text(json.dumps({"findings": [
        {"title": "Guard missing", "label": "attention", "disposition": "patch", "fingerprint": "aaa111",
         "persona": ["adversarial"], "kind": "correctness"},
        {"title": "Rename helper", "label": "nit", "disposition": "patch", "fingerprint": "bbb222",
         "persona": ["code-quality"], "kind": "other"}]}))
    return directory


def log_outcome(directory: Path, fingerprint: str, outcome: str, review_dir: str = "", *extra: str) -> subprocess.CompletedProcess:
    return verb("review-record-outcome", review_dir or str(directory), fingerprint, "adversarial", "attention", outcome, "applied in the pass", *extra)


def outcomes(directory: Path, *acted: str) -> tuple[int, dict]:
    result = run("outcomes", "--review-dir", str(directory), *(("--acted", *acted) if acted else ()))
    return result.returncode, json.loads(result.stdout or "{}")


def test_one_outcome_per_decision_the_latest_wins_and_a_gap_fails(tmp: Path) -> None:
    """Two decisions write two lines; an untouched finding stays unrecorded; a later decision supersedes."""
    directory = outcome_dir(tmp)
    code, payload = outcomes(directory)
    assert code == 0 and payload["recorded"] == 0, "an absent journal is an answer, not a failure"
    log_outcome(directory, "aaa111", "fixed")
    code, payload = outcomes(directory, "aaa111", "bbb222")
    assert code == 1 and payload["missing"] == ["bbb222"], payload
    log_outcome(directory, "bbb222", "deferred")
    log_outcome(directory, "bbb222", "rejected")
    journal = tmp / "task" / "review" / "outcomes.jsonl"
    assert len(journal.read_text().splitlines()) == 3
    code, payload = outcomes(directory, "aaa111", "bbb222")
    assert code == 0 and payload["recorded"] == 2 and payload["missing"] == [] and payload["outcomes"] == {"fixed": 1, "rejected": 1}, payload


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


def probe_normalize(tmp: Path, **overrides: object) -> subprocess.CompletedProcess:
    return run("normalize", str(candidate_file(tmp, **overrides)))


def test_a_probe_moves_a_score_only_with_its_evidence(tmp: Path) -> None:
    """A confirming probe may raise a score; only a refuting probe may lower one, and only off a request."""
    raised = probe_normalize(tmp, confidence_from=2, probe="confirmed", validation="ran `node --test g.js`; it fails without the guard")
    assert raised.returncode == 0 and json.loads(raised.stdout)["findings"][0]["probe"] == "confirmed", raised.stderr
    asking = {"label": "needs more info", "disposition": "decide", "verified": None, "evidence": None}
    lowered = probe_normalize(tmp, **asking, confidence=1, confidence_from=4, probe="refuted", validation="ran `pytest`; the guard fires first")
    assert lowered.returncode == 0 and json.loads(lowered.stdout)["findings"][0]["confidence"] == 1, lowered.stderr
    unmeasured = probe_normalize(tmp, **{**asking, "verified": True, "evidence": "a.ts:3"}, confidence=2, confidence_from=4,
                                 validation="read a.ts:1-9 again; the guard is there")
    assert unmeasured.returncode == 2 and "only ever moves up" in unmeasured.stderr and "refuted" in unmeasured.stderr, unmeasured.stderr
    request = probe_normalize(tmp, confidence=2, confidence_from=3, probe="refuted", validation="ran `pytest`; the loop fires once")
    assert request.returncode == 2 and "refuted request is not a request" in request.stderr and "needs more info" in request.stderr, request.stderr
    for bad in ("refutes", "", 7):
        result = probe_normalize(tmp, probe=bad)
        assert result.returncode == 2 and "invalid probe" in result.stderr and "confirmed, inconclusive, refuted" in result.stderr, (bad, result.stderr)
    bare = {"label": "nit", "probe": "refuted", "verified": None, "evidence": None}
    assert "no validation sentence" in probe_normalize(tmp, **bare, validation=None).stderr
    assert probe_normalize(tmp, **bare, validation="ran the probe; the guard fires once").returncode == 0


def test_a_score_move_recorded_as_an_outcome_needs_its_evidence(tmp: Path) -> None:
    directory = tmp / "review" / "ts"
    directory.mkdir(parents=True)

    def move(*extra: str) -> subprocess.CompletedProcess:
        return log_outcome(directory, "c3", "fixed", "", *extra)

    sentence = ("--validation", "ran the probe; the guard fires first")
    assert "--validation" in move("--confidence", "4", "--confidence-from", "2").stderr
    assert "--probe refuted" in move("--confidence", "1", "--confidence-from", "4", *sentence).stderr
    refuted = move("--confidence", "1", "--confidence-from", "4", *sentence, "--probe", "refuted", "--json")
    assert refuted.returncode == 0 and json.loads(refuted.stdout)["data"]["probe"] == "refuted", refuted.stderr
    assert "--validation" in move("--confidence", "1", "--confidence-from", "4", "--probe", "refuted").stderr
    assert "cannot also raise" in move("--confidence", "4", "--confidence-from", "2", *sentence, "--probe", "refuted").stderr


def test_review_dir_prefers_a_writable_task_and_falls_back_to_a_named_temp_path(tmp: Path) -> None:
    """The task directory when writable (not in PR mode); else a temp path naming the repo."""
    from crew.core.review import review_workspace
    task = tmp / "task"
    task.mkdir()
    (task / ".task-id").write_text(json.dumps({"slug": "probe"}))
    chosen = review_workspace.review_dir(str(task), "probe", "self")
    assert str(chosen).startswith(str(task)) and chosen.is_dir() and not (chosen / ".write-probe").exists(), chosen
    review_workspace.claim(chosen, "self", "probe", str(task))
    record = json.loads((chosen / "run.json").read_text())
    assert (record["mode"], record["repo"], record["task_dir"]) == ("self", "probe", str(task)) and record["created"], record
    assert not (chosen / "paths.txt").exists()
    # The temp fallback is shared by every user of the machine, so its repo name is this run's own.
    temp_repo = f"probe-{os.getpid()}"
    assert str(task) not in str(review_workspace.review_dir(str(task), temp_repo, "pr")), "PR mode never uses the task directory"
    if os.geteuid() != 0:
        sealed = tmp / "sealed"
        sealed.mkdir()
        sealed.chmod(0o500)
        try:
            fallback = review_workspace.review_dir(str(sealed), temp_repo, "self")
        finally:
            sealed.chmod(0o700)
        assert str(sealed) not in str(fallback) and f"crew-review-{temp_repo}" in str(fallback) and fallback.is_dir(), fallback
    base = tmp / "prune"
    keep = base / "99999999999999"
    keep.mkdir(parents=True)
    for index in range(14):
        (base / f"202601010000{index:02d}").mkdir()
        (base / f"202601010000{index:02d}" / "artifact.json").write_text("{}")
    removed = review_workspace.cleanup_stale(base, keep)
    remaining = [p.name for p in base.iterdir()]
    assert len(removed) == 4 and len(remaining) == 11 and keep.name in remaining, remaining
