"""The reviewer lenses are data: `personas.json` and one agent file per lens are the only places a lens is named."""

from __future__ import annotations

from pathlib import Path

from crew.core.review import review_personas

ROOT = Path(__file__).resolve().parents[2]
NOT_LENSES = {"explorer", "layers", "probe", "verifier"}  # reviewer-*.md agents that are not judging lenses


def test_every_reviewer_agent_is_a_lens_in_the_registry_and_back() -> None:
    agents = {path.stem.removeprefix("reviewer-") for path in (ROOT / "agents").glob("reviewer-*.md")} - NOT_LENSES
    assert set(review_personas.NAMES) == agents
