"""The version files release-please bumps agree, so a release PR cannot leave `uv.lock` stale.

0.2.1 shipped with `uv.lock` still at 0.2.0: `elcap doctor` reported the lock stale and every PR's tests went red.
release-please cannot select a lock entry by name, so its config points at the entry's index in `uv.lock`; this test
fails when a new dependency shifts that index.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN_MANIFESTS = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".cursor-plugin/plugin.json")
LOCK_PATH = re.compile(r"^\$\.package\[(\d+)\]\.version$")


def test_every_version_file_names_the_released_version() -> None:
    released = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
    lock_entries = [e for e in config["packages"]["."]["extra-files"] if e["path"] == "uv.lock"]
    assert len(lock_entries) == 1, "release-please-config.json must bump uv.lock's own version"
    match = LOCK_PATH.match(lock_entries[0]["jsonpath"])
    assert match, "the uv.lock jsonpath must be `$.package[<index>].version`: release-please takes no filter"

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"][int(match.group(1))]
    versions = {
        "pyproject.toml": tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"],
        "uv.lock": lock["version"],
    }
    for manifest in PLUGIN_MANIFESTS:
        versions[manifest] = json.loads((ROOT / manifest).read_text(encoding="utf-8"))["version"]
    assert lock["name"] == "el-capitan", f"uv.lock package[{match.group(1)}] is {lock['name']}: update the index in release-please-config.json"
    assert versions == dict.fromkeys(versions, released), f"VERSION says {released}"
    bumped = {e["path"] for e in config["packages"]["."]["extra-files"]}
    assert set(PLUGIN_MANIFESTS) <= bumped, "release-please-config.json must bump every plugin manifest"


@pytest.mark.parametrize("manifest", PLUGIN_MANIFESTS)
def test_plugin_manifest_paths_exist(manifest: str) -> None:
    """A manifest naming a directory that is gone installs nothing in its app."""
    data = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
    for key in ("skills", "agents", "commands", "rules"):
        for path in [data[key]] if isinstance(data.get(key), str) else data.get(key, []):
            assert (ROOT / path).exists(), f"{manifest}: {key} names {path}, which does not exist"
