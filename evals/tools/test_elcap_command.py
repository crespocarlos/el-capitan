"""`elcap <command>` reaches every `elcap-*.py` command that `pyproject.toml` installs, and runs it under its own name."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from scripts import elcap

ROOT = Path(__file__).resolve().parents[2]


def test_every_installed_elcap_command_has_an_elcap_command() -> None:
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    installed = {name: target.removesuffix(":main") for name, target in declared.items() if name.startswith("elcap-")}
    assert {alias: module for module, alias in elcap.COMMANDS.values()} == installed


def test_a_command_runs_under_its_script_name(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr("scripts.elcap_doctor.main", lambda: seen.append(__import__("sys").argv[:]) or 0)
    assert elcap.main(["doctor", "--json"]) == 0
    assert seen == [["elcap-doctor.py", "--json"]]
    assert elcap.main(["nope"]) == 2 and "commands:" in capsys.readouterr().err
