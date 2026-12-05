"""The #138 eval's offline parts: the findings sheet's labels and score, and the two-arm run's blind sheet and report.
No test here starts a session or reads `~/.agent`."""

from __future__ import annotations

import json
import time
from pathlib import Path

import arms
import findings_sample
import pytest


def labelled_sheet(tmp: Path, verdicts: list[str], outcomes: list[str]) -> Path:
    finding = {"file": "a.ts", "persona": ["adversarial"], "label": "nit", "comment": "c"}
    rows = [{"finding": {**finding, "title": f"t{n}", "line": n}} for n in range(len(verdicts))]
    parts = findings_sample.sheet(rows, 10, 1).split("verdict:\n")
    text = parts[0] + "".join(f"verdict: {verdict}\n" + part for verdict, part in zip(verdicts, parts[1:], strict=True))
    path = tmp / "s.md"
    path.write_text(text, encoding="utf-8")
    key = [{"number": n + 1, "review": "r", "fingerprint": f"f{n}", "outcome": outcome, "persona": ["adversarial"]} for n, outcome in enumerate(outcomes)]
    path.with_suffix(".key.json").write_text(json.dumps(key), encoding="utf-8")
    return path


def test_the_sheet_hides_the_recorded_outcome(tmp: Path) -> None:
    """Would catch the labeller seeing `fixed` beside the finding, which biases the label toward it."""
    text = labelled_sheet(tmp, ["real"], ["fixed"]).read_text(encoding="utf-8")
    assert "fixed" not in text and "verdict: real" in text


def test_precision_counts_only_labelled_findings_and_flags_fixed_but_not_real(tmp: Path) -> None:
    """Would catch an unlabelled finding counted as not real, or a fixed-but-wrong finding going unreported."""
    path = labelled_sheet(tmp, ["real", "wrong", "real", "trivial", ""], ["fixed", "fixed", "rejected", "fixed", "fixed"])
    out = findings_sample.score(path)
    assert "labelled: 4 of 5" in out and "precision (real): 0.50 (2/4)" in out
    assert "marked fixed but not real: 2 of 3" in out


def test_an_unknown_verdict_is_refused(tmp: Path) -> None:
    with pytest.raises(ValueError, match="maybe"):
        findings_sample.score(labelled_sheet(tmp, ["maybe"], ["fixed"]))


def recorded(root: Path, case: str, arm: str, passed: bool, cost: float) -> None:
    out = root / case / arm
    out.mkdir(parents=True)
    (out / "change.diff").write_text(f"diff of {arm}\n", encoding="utf-8")
    outcome = {"tests_pass": passed, "cost_usd": cost, "usage": {"output_tokens": 10}, "wall_seconds": 60}
    (out / "outcome.json").write_text(json.dumps(outcome), encoding="utf-8")


def test_blind_review_maps_counts_back_to_the_arms(tmp: Path) -> None:
    """Would catch the A/B order leaking into the sheet, or the counts landing on the wrong arm in the report."""
    recorded(tmp, "kibana-1", "plain", True, 1.0)
    recorded(tmp, "kibana-1", "crew", False, 3.0)
    sheet = arms.blind(tmp)
    order = json.loads((tmp / "blind.key.json").read_text(encoding="utf-8"))["kibana-1"]
    assert "plain" not in sheet.read_text(encoding="utf-8") and "crew" not in sheet.read_text(encoding="utf-8")
    assert (tmp / "kibana-1" / "A.diff").read_text(encoding="utf-8") == f"diff of {order['A']}\n"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace("A defects:", "A defects: 2").replace("B defects:", "B defects: 0"), encoding="utf-8")
    assert arms.defects(tmp) == {"kibana-1": {order["A"]: 2, order["B"]: 0}}
    report = arms.report(tmp)
    found = {"plain": 2 if order["A"] == "plain" else 0, "crew": 2 if order["A"] == "crew" else 0}
    assert f"| plain | 1/1 | 1.00 | 10 | 1 | {found['plain']} over 1 cases |" in report
    assert f"| crew | 0/1 | 3.00 | 10 | 1 | {found['crew']} over 1 cases |" in report
    assert "no crew review ran (not the pipeline): kibana-1." in report  # the fixture records no review


def test_a_review_counts_only_for_the_worktree_it_ran_in(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Would catch a crew arm credited with a review of another checkout, or with an older review of its own."""
    monkeypatch.setenv("HOME", str(tmp))
    worktree = tmp / "wt"
    for name, root in (("a", worktree), ("b", tmp / "other")):
        folder = tmp / ".agent" / "reviews" / "kibana" / name
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({"root": str(root)}), encoding="utf-8")
    assert arms.reviews_of(worktree, 0) == 1
    assert arms.reviews_of(worktree, time.time() + 60) == 0


def test_the_total_budget_stops_before_the_next_session(tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Would catch a run that keeps starting sessions after its recorded cost passed `--total-budget`."""
    monkeypatch.setenv("HOME", str(tmp))
    recorded(tmp / ".agent" / "evals" / "arms" / "cases", "kibana-1", "plain", True, 4.0)
    recorded(tmp / ".agent" / "evals" / "arms" / "cases", "kibana-1", "crew", True, 2.0)
    cases = tmp / "cases.json"
    cases.write_text(json.dumps([{"id": "kibana-1", "base": "x"}, {"id": "kibana-2", "base": "y"}]), encoding="utf-8")
    monkeypatch.setattr(arms, "reset", lambda *_: pytest.fail("a session started past the budget"))
    arms.run(cases, tmp / "worktree", list(arms.ARMS), [], budget=5, total=6)
    assert "stopped: $6.00 spent reaches the --total-budget $6.00; kibana-2 plain" in capsys.readouterr().out


def test_the_plain_arm_loads_nothing_of_el_capitan() -> None:
    """Would catch the plain arm keeping user settings (the hooks), skills or the crew MCP servers."""
    assert {"--disable-slash-commands", "--strict-mcp-config"} <= set(arms.PLAIN_FLAGS)
    assert arms.PLAIN_FLAGS[arms.PLAIN_FLAGS.index("--setting-sources") + 1] == "project,local"
