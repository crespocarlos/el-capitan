"""The Cursor CLI ("unverified live"): it reads the cursor adapter's ~/.cursor/hooks.json and sends the same payloads,
so it reuses that adapter's normalize and encode. Its own file is the deny tokens added to ~/.cursor/cli-config.json.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from crew.harness.targets import adapters, cursor

ID = "cursor-cli"


def normalize(native: str, payload: dict, harness: str = ID) -> dict | None:
    return cursor.normalize(native, payload, harness)


def encode(native: str, result: dict) -> tuple[str, str, int]:
    return cursor.encode(native, result)


def registered_servers(home: Path, environ: dict[str, str], repo: Path | None, names: frozenset[str]) -> set[str]:
    return cursor.registered_servers(home, environ, repo, names)


def render(checkout: Path, home: Path, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """`deny`: tokens added to the CLI's config when it has one; the rest is the cursor adapter's plugin."""
    return {".cursor/cli-config.json": ("deny", json.dumps(adapters.manifest(ID)["deny_tokens"]))}
