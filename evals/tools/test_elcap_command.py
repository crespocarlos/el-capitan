"""`elcap <command>` is the only installed launcher, reaches every cataloged command, and runs it as `elcap <command>`."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from scripts import elcap

ROOT = Path(__file__).resolve().parents[2]


def test_elcap_is_the_only_launcher_and_dispatches_every_cataloged_command() -> None:
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert declared == {"elcap": "scripts.elcap:main"}
    cataloged = {entry["name"]: entry["dir"].replace("/", ".") for entry in json.loads((ROOT / "src/tools.json").read_text(encoding="utf-8"))["tools"]}
    assert {name: f"{directory}.elcap_{name.replace('-', '_')}" for name, directory in cataloged.items()} == elcap.COMMANDS


def test_a_command_runs_as_elcap_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr("scripts.elcap_doctor.main", lambda: seen.append(__import__("sys").argv[:]) or 0)
    assert elcap.main(["doctor", "--json"]) == 0
    assert seen == [["elcap doctor", "--json"]]
    assert elcap.main(["nope"]) == 2 and "commands:" in capsys.readouterr().err
