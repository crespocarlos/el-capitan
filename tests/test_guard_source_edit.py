#!/usr/bin/env python3
"""The Python `source-edit` rule (`harness.runtime.guard.source_edit`): the one behavior `hook_cases.py` cannot reach."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from harness.runtime.guard.parse import parse
from harness.runtime.guard.source_edit import source_edit
from lib.git import GitTimeout

ROOT = Path(__file__).resolve().parents[1]


def test_a_git_read_that_times_out_denies(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A hung `git ls-files` must deny; a timeout must not read as 'not tracked'."""
    (tmp / "file.txt").write_text("one\n", encoding="utf-8")

    def hang(*_args: object, **_kwargs: object) -> None:
        raise GitTimeout("git", "git ls-files did not finish in 30 s", "git", "report it")

    monkeypatch.setattr("harness.runtime.guard.source_edit.run_git", hang)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp)}
    command = "echo x > file.txt"
    message = source_edit(command, parse(command, str(tmp), env), env, ROOT / "hooks")
    assert "could not read the git index (timed out)" in message
