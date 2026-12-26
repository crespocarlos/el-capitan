"""Explicit runtime locations shared by review, memory and harness APIs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    """The filesystem locations an el-capitan process may use.

    The installed layout is deliberately constructed in one boundary object. Core
    code receives this object instead of deriving locations from the process home.
    """

    home: Path
    agent: Path
    reviews: Path
    memory: Path
    journal: Path
    state: Path
    references: Path
    config: Path
    archive: Path

    @classmethod
    def default(cls, home: Path | None = None) -> RuntimePaths:
        """Build the installed default configuration at the process home."""
        base = (home or Path.home()).expanduser()
        agent = base / ".agent"
        return cls(
            base, agent, agent / "reviews", agent / "memory", agent / "journal", agent / "state", agent / "references", agent / "config.json", agent / "archive"
        )

    @classmethod
    def from_agent(cls, agent: Path) -> RuntimePaths:
        """Build locations from an already selected agent directory."""
        return cls.default(agent.expanduser().parent)


DEFAULT_PATHS = RuntimePaths.default()
