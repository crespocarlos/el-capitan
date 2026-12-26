"""Registering el-capitan's servers removes the pre-rename `crew` and `crew-ops` entries and keeps the user's own."""

from __future__ import annotations

import json
from pathlib import Path

from harness.install.harness_install import set_servers

NEW = {"elcap": {"command": "/py", "args": ["elcap"]}, "elcap-ops": {"command": "/py", "args": ["elcap-ops"]}}


def test_install_replaces_the_old_server_names_and_uninstall_removes_both(tmp_path: Path) -> None:
    config = tmp_path / ".claude.json"
    old = {"crew": {"command": "/py", "args": ["crew"]}, "crew-ops": {"command": "/py", "args": ["crew-ops"]}, "mine": {"command": "m"}}
    config.write_text(json.dumps({"mcpServers": old}), encoding="utf-8")
    assert set_servers(config, NEW)
    assert sorted(json.loads(config.read_text(encoding="utf-8"))["mcpServers"]) == ["elcap", "elcap-ops", "mine"]
    assert not set_servers(config, NEW), "a second install changes nothing"
    config.write_text(json.dumps({"mcpServers": {**old, **NEW}}), encoding="utf-8")
    assert set_servers(config, NEW, remove=True)
    assert sorted(json.loads(config.read_text(encoding="utf-8"))["mcpServers"]) == ["mine"]
