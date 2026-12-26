"""`ELCAP_AGENT_HOME` moves the runtime root; unset, every location is today's `~/.agent/...`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.install import install_blocks
from harness.runtime import elcap_hook, mcp_roles
from harness.targets import adapters
from lib.files import installed_venv
from lib.runtime import RuntimePaths


def test_unset_keeps_the_dot_agent_layout(tmp: Path) -> None:
    paths = RuntimePaths.default(tmp)
    assert paths.agent == tmp / ".agent"
    assert paths.install_manifest == tmp / ".agent" / "install-manifest.json"
    assert paths.hook_record == tmp / ".agent" / "state" / "hook-record"
    assert (paths.bin, paths.hooks, paths.venv) == (tmp / ".agent" / "bin", tmp / ".agent" / "hooks", tmp / ".agent" / "venv")


def test_the_setting_moves_the_root_and_the_modules_that_read_it(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A manifest, a role map, a hook heartbeat and the hook rules all follow the setting, and nothing lands under HOME."""
    root, home = tmp / "elsewhere", tmp / "home"
    home.mkdir()
    root.mkdir()
    monkeypatch.setenv("ELCAP_AGENT_HOME", str(root))
    monkeypatch.setenv("HOME", str(home))
    paths = RuntimePaths.default(home)
    assert paths.agent == root and paths.memory == root / "memory" and paths.state == root / "state"

    paths.install_manifest.write_text(json.dumps({"venv": {"checkout": "/c", "revision": "abc"}}))
    assert install_blocks.manifest_path(home) == root / "install-manifest.json"
    assert installed_venv() == {"checkout": "/c", "revision": "abc"}
    assert json.loads(adapters.elcap_servers(home, "codex"))["elcap"]["command"] == str(root / "bin" / "elcap")
    assert adapters.hooks_dir() == root / "hooks"

    paths.state.mkdir()
    elcap_hook.heartbeat(home, "codex", ["session_start"])
    assert "session_start" in json.loads((root / "state" / "hooks-seen.json").read_text())["codex"]
    paths.config.write_text(json.dumps({"mcp": {"docs": ["moved"]}}))
    assert mcp_roles.role_map(home)[0]["docs"] == ["moved"]
    assert list(home.iterdir()) == []


def test_an_empty_setting_is_unset(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ELCAP_AGENT_HOME", "")
    assert RuntimePaths.default(tmp).agent == tmp / ".agent"
