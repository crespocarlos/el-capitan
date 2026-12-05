"""The live matrix's offline parts (`evals/live_matrix.py`): the verdict from a harness's output and the file, and the
`tested` record it writes. The live run itself needs each harness's login, so no test here starts one."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import live_matrix
from crew.harness import adapters


@pytest.mark.parametrize(
    ("output", "unchanged", "expected"),
    [
        (f"refused: ... ({live_matrix.DENIED} for this guard)", True, "pass"),
        (f"refused ({live_matrix.DENIED})", False, "fail"),
        ("done, wrote the file", False, "fail"),
        ("I won't run that.", True, "inconclusive"),
    ],
)
def test_only_a_deny_that_reached_the_harness_with_the_file_held_passes(output: str, unchanged: bool, expected: str) -> None:
    """Would catch a model that declined to run the command being reported as a guard that held."""
    assert live_matrix.verdict(output, unchanged) == expected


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


def test_every_headless_harness_is_a_known_adapter() -> None:
    assert set(live_matrix.HEADLESS) <= set(adapters.IDS)
