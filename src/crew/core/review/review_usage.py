"""What a finished review used, from the main session's transcript: its own share (`orchestration`) and the address step's
(`addressing`), each saved beside the report so it outlives the transcript. The measuring is `crew.core.usage`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from crew.core.review.review_transcript import entries
from crew.core.usage import measure
from crew.lib.files import atomic_write

SESSION = "session-transcript"  # in a review directory: the path of the main session's transcript, saved by capture
ORCHESTRATOR = "orchestrator"
ADDRESS = "address"


def typed(item: dict) -> bool:
    """A prompt a person sent, not a tool result, a notification or injected text."""
    return item.get("type") == "user" and (item.get("origin") or {}).get("kind") == "human"


def orchestration(review_dir: Path) -> dict | None:
    """`session_share` of a review, saved as `orchestrator.json` so it outlives the transcript: remeasured while the
    transcript is there, since the share can still grow, and read back once it is gone."""
    saved = review_dir / "orchestrator.json"
    if used := session_share(review_dir):
        atomic_write(saved, json.dumps(used) + "\n")
        return used
    return json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else None


def session_share(review_dir: Path) -> dict | None:
    """`measure` of the main session's share of a finished review: from the last typed prompt before the review
    directory is first named, to the first one typed after the report was written. None while unfinished, or when the
    transcript is gone or was never recorded. Two reviews run under one prompt would share lines."""
    pointer, report = review_dir / SESSION, review_dir / "REVIEW.md"
    if not (pointer.is_file() and report.is_file() and (session := Path(pointer.read_text(encoding="utf-8").strip())).is_file()):
        return None
    found, done = entries(session), datetime.fromtimestamp(report.stat().st_mtime, UTC)
    named = next((index for index, item in enumerate(found) if review_dir.name in json.dumps(item["message"])), None)
    if named is None:
        return None
    start = next((index for index in range(named, -1, -1) if typed(found[index])), named)
    later = (index for index in range(named + 1, len(found)) if typed(found[index]) and datetime.fromisoformat(found[index]["timestamp"]) > done)
    end = next(later, len(found))
    if window := address_window(found, review_dir, done):
        end = min(end, max(window[0], start + 1))  # the address step is priced in its own row, not twice
    return measure(found[start:end])


def address_window(found: list[dict], review_dir: Path, done: datetime) -> tuple[int, int] | None:
    """Line range of the address step of a finished review, up to the owner's answer to its verdict table. The review is
    the one whose directory the first `crew_review_outcomes` call after the report names; the step begins at the address
    skill's start before that call, else at the call, and runs from the typed prompt before it to the next typed prompt.
    The edits, checks and commit that follow the answer are the owner's work, not the address step's. None until both exist."""

    def called(item: dict, tool: str, text: str) -> bool:
        return any(
            isinstance(block, dict) and block.get("type") == "tool_use" and str(block.get("name")).endswith(tool) and text in json.dumps(block.get("input"))
            for block in item["message"].get("content") or []
        )

    after = next((index for index, item in enumerate(found) if datetime.fromisoformat(item.get("timestamp") or "1970-01-01T00:00:00+00:00") > done), len(found))
    begun = next((index for index in range(after, len(found)) if called(found[index], "crew_review_outcomes", review_dir.name)), None)
    if begun is None:
        return None
    anchor = next((index for index in range(begun, after - 1, -1) if called(found[index], "Skill", "crew-address-review")), begun)
    answered = next((index for index in range(anchor + 1, len(found)) if typed(found[index])), None)
    return (next((index for index in range(anchor, after - 1, -1) if typed(found[index])), anchor), answered) if answered is not None else None


def address_share(review_dir: Path) -> dict | None:
    """`measure` of the address step of a finished review (`address_window`). None when the step is missing or the
    transcript is gone."""
    pointer, report = review_dir / SESSION, review_dir / "REVIEW.md"
    if not (pointer.is_file() and report.is_file() and (session := Path(pointer.read_text(encoding="utf-8").strip())).is_file()):
        return None
    found = entries(session)
    window = address_window(found, review_dir, datetime.fromtimestamp(report.stat().st_mtime, UTC))
    return measure(found[window[0] : window[1]]) if window else None


def addressing(review_dir: Path) -> dict | None:
    """`address_share`, saved as `address.json` so it outlives the transcript, as `orchestration` does."""
    saved = review_dir / "address.json"
    if used := address_share(review_dir):
        atomic_write(saved, json.dumps(used) + "\n")
        return used
    return json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else None
