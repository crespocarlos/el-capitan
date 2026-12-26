"""The reviewer lenses are data: `personas.json` and one agent file per lens are the only places a lens is named."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review import review_personas

ROOT = Path(__file__).resolve().parents[1]
NOT_LENSES = {"explorer", "layers", "probe", "verifier"}  # reviewer-*.md agents that are not judging lenses


def test_every_reviewer_agent_is_a_lens_in_the_registry_and_back() -> None:
    agents = {path.stem.removeprefix("reviewer-") for path in (ROOT / "agents").glob("reviewer-*.md")} - NOT_LENSES
    assert set(review_personas.NAMES) == agents


def test_workers_are_in_the_registry() -> None:
    assert [w.name for w in review_personas.WORKERS] == ["explorer", "probe", "verifier", "resolver"]
    assert {w.agent for w in review_personas.WORKERS} <= {path.stem for path in (ROOT / "agents").glob("*.md")}
    assert not {w.name for w in review_personas.WORKERS} & set(review_personas.NAMES)


@pytest.mark.skip(reason="sketch for #158 PR 3: needs the engine switched to registry lookup")
def test_renamed_worker_is_followed_by_the_engine(tmp_path: Path) -> None:
    """Rename probe's agent and name in a copy of personas.json: dispatch, reply parsing and saving follow with no engine edit."""
    raise NotImplementedError
