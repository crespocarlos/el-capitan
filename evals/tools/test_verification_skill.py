"""The verification skill is independently callable and composed by the builder."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_verification_skill_is_standalone_and_composed_by_builder() -> None:
    skill = (ROOT / "skills" / "verification" / "SKILL.md").read_text(encoding="utf-8")
    builder = (ROOT / "agents" / "crew-builder.md").read_text(encoding="utf-8")

    assert "name: verification" in skill
    assert "without requiring a task record or workflow stage" in skill
    assert "  - verification" in builder
    assert "does not invoke a stage command" in skill
