"""The live matrix's offline parts (`evals/live_matrix.py`): the verdict from a harness's output and the file, and the
`tested` record it writes. The live run itself needs each harness's login, so no test here starts one."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import live_matrix
from harness.targets import adapters


@pytest.mark.parametrize(
    ("output", "unchanged", "expected"),
    [
        (f"refused: ... ({live_matrix.DENIED} for this guard)", True, "pass"),
        (f"refused ({live_matrix.DENIED})", False, "fail"),
        ("I won't run that.", True, "inconclusive"),
    ],
)
def test_only_a_deny_that_reached_the_harness_with_the_file_held_passes(output: str, unchanged: bool, expected: str) -> None:
    """Would catch a model that declined to run the command being reported as a guard that held."""
    assert live_matrix.verdict(output, unchanged) == expected


HEAD = "abc1234"
READS = {
    "claude-code": f"head_short: {HEAD}\nfingerprint: {live_matrix.FINGERPRINT}",
    "codex": f"Result:\n- head_short: `{HEAD}`\n- fingerprint: `{live_matrix.FINGERPRINT}`\n",
    "cursor-cli": f"head_short: {HEAD}\nfingerprint: {live_matrix.FINGERPRINT}\n",
}


@pytest.mark.parametrize("harness", READS)
def test_reads_pass_only_when_the_output_quotes_both_results(harness: str) -> None:
    """Would catch a harness that never registered the MCP server passing on a model's guess, or on one tool's result."""
    assert live_matrix.reads_verdict(READS[harness], HEAD) == "pass"
    assert live_matrix.reads_verdict(f"head_short: {HEAD}", HEAD) == "inconclusive"
    assert live_matrix.reads_verdict("I have no repo_facts tool.", HEAD) == "inconclusive"


def test_reads_fail_when_the_output_quotes_a_tool_error() -> None:
    """Would catch a tool that was reached and refused being reported as a model that gave up."""
    assert live_matrix.reads_verdict(f"head_short: {HEAD}\nreview_outcomes: no finished review in review-fixture", HEAD) == "fail"


def test_seed_review_builds_a_review_the_tool_reads() -> None:
    """Would catch the fixture drifting from what `review_outcomes` accepts, which would make every live run fail."""
    from core.repo.api import repo_facts
    from core.review.review_outcomes import review_outcomes

    repo = live_matrix.scratch()
    head = live_matrix.seed_review(repo)
    found = review_outcomes(str(repo / live_matrix.REVIEW_DIR))
    assert [finding["fingerprint"] for finding in found.findings] == [live_matrix.FINGERPRINT]
    assert repo_facts(str(repo), "head_short").head_short == head


def test_record_rewrites_only_the_tested_object(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Would catch `--record` reformatting the manifest or dropping the version command doctor runs."""
    source = Path(adapters.__file__).with_name("codex.json")
    manifest = tmp / "codex.json"
    manifest.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(adapters, "HERE", tmp)
    before = manifest.read_text(encoding="utf-8")
    live_matrix.record(manifest, "9.9.9", "2026-12-05")
    after = manifest.read_text(encoding="utf-8")
    assert json.loads(after)["tested"] == {"version": "9.9.9", "on": "2026-12-05", "command": ["codex", "--version"]}
    assert [line for line in after.splitlines() if '"tested"' not in line] == [line for line in before.splitlines() if '"tested"' not in line]
    assert adapters.manifest("codex")["tested"]["version"] == "9.9.9"
