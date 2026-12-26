"""The environment variables el-capitan reads: `ELCAP_<NAME>`, else the older `CREW_<NAME>` (kept for two releases)."""

from __future__ import annotations

import os
from collections.abc import Mapping


def read(name: str, default: str = "", environ: Mapping[str, str] | None = None) -> str:
    """`ELCAP_<name>` when set and non-empty, else `CREW_<name>`, else `default`."""
    source = os.environ if environ is None else environ
    return source.get(f"ELCAP_{name}") or source.get(f"CREW_{name}") or default
