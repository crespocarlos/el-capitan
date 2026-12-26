"""Explicit runtime locations shared by review, memory and harness APIs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lib import env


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
        """The installed layout: `ELCAP_AGENT_HOME` when set, else `.agent` under `home` (the process home by default)."""
        base = (home or Path.home()).expanduser()
        chosen = env.read("AGENT_HOME")
        agent = Path(chosen).expanduser() if chosen else base / ".agent"
        return cls(
            base, agent, agent / "reviews", agent / "memory", agent / "journal", agent / "state", agent / "references", agent / "config.json", agent / "archive"
        )

    @classmethod
    def from_agent(cls, agent: Path) -> RuntimePaths:
        """Build locations from an already selected agent directory."""
        return cls.default(agent.expanduser().parent)

    @property
    def install_manifest(self) -> Path:
        return self.agent / "install-manifest.json"

    @property
    def bin(self) -> Path:
        return self.agent / "bin"

    @property
    def hooks(self) -> Path:
        return self.agent / "hooks"

    @property
    def venv(self) -> Path:
        return self.agent / "venv"

    @property
    def hook_record(self) -> Path:
        return self.state / "hook-record"

    @property
    def hooks_seen(self) -> Path:
        return self.state / "hooks-seen.json"


DEFAULT_PATHS = RuntimePaths.default()
