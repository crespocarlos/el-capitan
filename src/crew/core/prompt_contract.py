"""Fail-closed loading of versioned prompt packs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from crew.core.pack import Pack, PackError

CONTRACT_VERSION = 1


@dataclass(frozen=True)
class PromptContract:
    """A validated prompt pack and its required entrypoints."""

    pack: Pack
    required: frozenset[str]

    @classmethod
    def load(cls, path: Path, required: frozenset[str] = frozenset()) -> PromptContract:
        pack = Pack.load(path)
        if pack.version != CONTRACT_VERSION:
            raise PackError(f"prompt contract version {pack.version} is incompatible with {CONTRACT_VERSION}")
        missing = sorted(name for name in required if pack.prompt(name, required=False) is None)
        if missing:
            raise PackError(f"prompt pack is missing required prompts: {', '.join(missing)}")
        return cls(pack, required)

    def render(self, name: str, values: dict[str, str] | None = None) -> str:
        prompt = self.pack.prompt(name, required=False)
        if prompt is None:
            raise PackError(f"prompt is unavailable: {name}")
        try:
            return prompt.format(**(values or {}))
        except (KeyError, ValueError) as error:
            raise PackError(f"prompt {name!r} has invalid fields: {error}") from error
