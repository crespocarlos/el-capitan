"""Shared pytest fixtures: `tmp` is the test's own temporary directory (pytest's `tmp_path`).

The harness variables the code reads are dropped from the environment, so the suite gives one result from a shell, CI
or a crew server, and an install a test runs into a throwaway HOME never writes into the real config dir; a test that
needs one sets it.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

# What a harness, the crew server or the harness settings set and `src/crew` or `hooks/` read.
HARNESS_PREFIXES = ("CREW_", "EL_CAPITAN_", "CURSOR_")
HARNESS_VARIABLES = (
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_JOB_DIR",
    "CLAUDE_PROJECT_DIR",
)
for _name in [name for name in os.environ if name.startswith(HARNESS_PREFIXES) or name in HARNESS_VARIABLES]:
    os.environ.pop(_name)


@pytest.fixture(autouse=True)
def runs_ledger(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The runs ledger reviews and resolves append to, kept out of the real `~/.agent/state` for every test."""
    from crew.core.review import review_records

    path = tmp_path_factory.mktemp("state") / "runs.jsonl"
    monkeypatch.setattr(review_records, "ledger", lambda: path)
    return path


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path
