"""The top-level modules of `src/` (`core`, `harness`, `lib`, `scripts`, `tools`) are generic names, so no installed dependency may ship one."""

from __future__ import annotations

import importlib.metadata as metadata
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_dependency_ships_a_top_level_module_named_like_ours() -> None:
    ours = set(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["uv"]["build-backend"]["module-name"])
    shadowed = {
        (dist.metadata["Name"], str(file).split("/")[0])
        for dist in metadata.distributions()
        for file in dist.files or []
        if str(file).split("/")[0] in ours and dist.metadata["Name"] != "el-capitan"
    }
    assert not shadowed, shadowed
