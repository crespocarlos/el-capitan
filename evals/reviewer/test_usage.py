"""`live.py --no-turn-cap` and `usage.py`: an uncapped persona runs with neither cap, and caps are suggested only from
uncapped replies. Offline: no session starts."""

from __future__ import annotations

import json
from pathlib import Path

import live
import pytest
import usage


@pytest.mark.parametrize("lens", live.PERSONAS)
def test_an_uncapped_persona_has_neither_cap_and_a_capped_one_keeps_both(lens: str) -> None:
    """Would catch an uncapped run still bounded by `maxTurns` or by the prompt's tool budget, which would make the
    measured usage echo the cap."""
    uncapped = live.agent_definition(lens, uncapped=True)[live.AGENTS[lens]]
    capped = live.agent_definition(lens)[live.AGENTS[lens]]
    assert "maxTurns" not in uncapped and "Stop calling tools" not in uncapped["prompt"]
    assert capped["maxTurns"] and "Stop calling tools" in capped["prompt"]
    shared = live.contract("reviewer-contract.md", "reviewer-reads.md")
    assert "Tool-call budget" in shared and "Tool-call budget" not in live.uncap(shared)


def meta(root: Path, arm: str, n: int, turns: int, calls: int, uncapped: bool) -> None:
    path = root / arm / f"case-{n}" / "run-1.meta.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"num_turns": turns, "calls": [{}] * calls, **({"uncapped": True} if uncapped else {})}), encoding="utf-8")


def test_caps_are_suggested_only_from_enough_uncapped_replies(tmp: Path) -> None:
    """Would catch a suggestion made from capped replies (it only echoes the cap) or one `persona-turn-budget` rejects."""
    for n, calls in enumerate([3, 4, 5, 6, 14]):
        meta(tmp, "adversarial", n, turns=calls + 1, calls=calls, uncapped=True)
    for n in range(5):
        meta(tmp, "architecture", n, turns=12, calls=10, uncapped=False)
    found = usage.usage(tmp)
    assert found["adversarial"]["suggested"] == {"tool_budget": 16, "maxTurns": 18}
    assert found["architecture"]["suggested"] is None
    assert "suggested: none (needs 5 uncapped replies)" in usage.render(found)
