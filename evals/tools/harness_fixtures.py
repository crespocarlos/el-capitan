"""Harness fixture payloads: the native event and fixture file each adapter's manifest maps a canonical event to, and
the `{placeholder}` filling the hook and render suites share (`evals/fixtures/harness/README.md`)."""

from __future__ import annotations

import json
from pathlib import Path

from crew.harness.targets import adapters

FIXTURES = Path(__file__).resolve().parents[2] / "evals" / "fixtures" / "harness"


def fixture_for(harness: str, event: str) -> tuple[str, dict]:
    """(native event, fixture payload) of the harness for a canonical event, from its manifest and fixture files."""
    mapped = adapters.manifest(harness)["events"][event]
    native = adapters.natives(mapped)[0]
    matcher = mapped.get("matcher", "")
    names = [f"{native}-{tool}.json" for tool in matcher.split("|") if tool] + [f"{native}.json"]
    path = next(FIXTURES / harness / name for name in names if (FIXTURES / harness / name).is_file())
    return native, json.loads(path.read_text(encoding="utf-8"))


def fill(payload: object, values: dict) -> object:
    """The payload with each `"{name}"` value replaced by `values[name]`, whatever its type, and `{name}` in a string."""
    if isinstance(payload, dict):
        return {key: fill(value, values) for key, value in payload.items()}
    if isinstance(payload, list):
        return [fill(value, values) for value in payload]
    if isinstance(payload, str) and payload.startswith("{") and payload.endswith("}") and payload[1:-1] in values:
        return values[payload[1:-1]]
    return payload
