"""Recall ranks a unit by what citing it showed: a unit cited as misleading sinks, one cited as helpful rises a little."""

from __future__ import annotations

import json

from crew.core.memory.memory_search import rank_context


def row(ident: str, *, helped: int = 0, misled: int = 0, rank: float = -1.0) -> dict:
    return {
        "id": ident,
        "type": "project",
        "scope": "acme",
        "title": ident,
        "body": f"cache invalidation {ident}",
        "keywords": json.dumps([]),
        "paths": json.dumps([]),
        "review_by": "",
        "created": "2026-01-01",
        "rank": rank,
        "helped": helped,
        "misled": misled,
    }


def order(rows: list[dict]) -> list[str]:
    return [item["id"] for item in rank_context(rows, "cache invalidation", [], "plan", ["cache", "invalidation"])]  # type: ignore[arg-type]


def test_a_unit_cited_as_misleading_ranks_below_an_equal_one() -> None:
    """Ids break a tie alphabetically, so the misled unit would lead without its record."""
    assert order([row("a-misleading", misled=2), row("b-clean")]) == ["b-clean", "a-misleading"]


def test_a_track_record_never_beats_a_clearly_better_match() -> None:
    """bm25 is normalized per result set: a much better match with two `misled` still outranks a barely matching one that helped."""
    best, weak = row("best", misled=1, rank=-9.0), row("weak", helped=4, rank=-0.5)
    assert order([weak, best])[0] == "best"
