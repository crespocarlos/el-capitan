"""Versioned pack metadata supplied at the engine boundary."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class PackError(ValueError):
    """A pack is absent, malformed, or incompatible."""


@dataclass(frozen=True)
class Pack:
    """The neutral metadata needed to select and render agents."""

    version: int
    personas: dict[str, dict[str, Any]]
    prompts: dict[str, str]
    optional: frozenset[str] = frozenset()

    @classmethod
    def from_mapping(cls, value: object) -> Pack:
        if not isinstance(value, dict):
            raise PackError("pack must be a JSON object")
        version = value.get("version")
        if version != 1:
            raise PackError("unsupported pack version")
        personas = value.get("personas")
        prompts = value.get("prompts")
        if not isinstance(personas, dict) or not all(isinstance(key, str) and isinstance(item, dict) for key, item in personas.items()):
            raise PackError("pack personas must be an object of objects")
        if not isinstance(prompts, dict) or not all(isinstance(key, str) and isinstance(item, str) for key, item in prompts.items()):
            raise PackError("pack prompts must be an object of strings")
        unknown = set(value) - {"version", "personas", "prompts", "optional"}
        if unknown:
            raise PackError(f"unknown pack fields: {', '.join(sorted(unknown))}")
        optional = value.get("optional", [])
        if not isinstance(optional, list) or not all(isinstance(item, str) for item in optional):
            raise PackError("pack optional must be a list of strings")
        return cls(version, personas, prompts, frozenset(optional))

    @classmethod
    def load(cls, path: Path) -> Pack:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise PackError(f"cannot load pack {path}: {error}") from error
        return cls.from_mapping(value)

    def role(self, name: str, *, required: bool = True) -> dict[str, Any] | None:
        role = self.personas.get(name)
        if role is None and required and name not in self.optional:
            raise PackError(f"required pack role is missing: {name}")
        return role

    def prompt(self, name: str, *, required: bool = True) -> str | None:
        prompt = self.prompts.get(name)
        if prompt is None and required and name not in self.optional:
            raise PackError(f"required pack prompt is missing: {name}")
        return prompt
