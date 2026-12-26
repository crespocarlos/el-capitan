#!/usr/bin/env python3
"""The shell guard's Python rules fail the way the contract says: `launchers` denies when it crashes, its off switch allows,
and a crash of the whole rule follows the rule's `fail` mode. Verdicts of the rules themselves: `hook_cases.py`."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from harness.runtime import elcap_hook
from harness.runtime.guard import shell

COMMAND = {"input": {"command": "echo hi"}, "harness": "claude-code", "cwd": "/"}
PATH = f"{Path(sys.executable).parent}:/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin"  # the venv's bin holds the shfmt-py wheel CI relies on


def crash(*_: object) -> str:
    raise RuntimeError("boom")


def test_a_launchers_crash_denies_and_its_switch_allows(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`launchers` fails closed: a command it could not check is denied, and `EL_CAPITAN_GUARD_LAUNCHERS=off` allows it."""
    monkeypatch.setattr(shell, "launchers", crash)
    env = {"HOME": str(tmp), "PATH": PATH}
    denied = shell.run(COMMAND, env, tmp, [])
    assert "the launchers check failed" in denied["deny"] and "EL_CAPITAN_GUARD_LAUNCHERS=off" in denied["deny"]
    assert shell.run(COMMAND, {**env, "EL_CAPITAN_GUARD_LAUNCHERS": "off"}, tmp, []) == {}


@pytest.mark.parametrize("command", ["gh pr create", "gh pr ready"])
def test_a_pr_command_with_no_further_word_is_denied(command: str, tmp: Path) -> None:
    """The bash `pr-draft` crashed on these two in bash 3.2 (an empty array under `set -u`) and the command passed."""
    env = {"HOME": str(tmp), "PATH": PATH}
    assert "PR blocked" in shell.run({"input": {"command": command}, "harness": "claude-code", "cwd": "/"}, env, tmp, []).get("deny", "")


@pytest.mark.parametrize("fail, denied", [("closed", True), ("open", False)])
def test_a_rule_module_that_crashes_follows_its_fail_mode(fail: str, denied: bool, tmp: Path) -> None:
    """A module rule that raises denies when closed and is skipped with one stderr line when open, as a script does."""
    rule = {"name": "probe", "event": "pre_shell", "python": "harness.runtime.guard.shell", "fail": fail, "timeout": 5}
    errors: list[str] = []
    answer = elcap_hook.run_rule(rule, tmp, {"cwd": "", "input": "not a mapping"}, errors, env={"HOME": str(tmp)})
    assert bool(answer.get("deny")) is denied and (denied or errors == ["elcap hook: rule probe skipped (did not finish: AttributeError)"])
