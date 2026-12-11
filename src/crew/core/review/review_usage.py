"""What a dispatched agent's run used: tokens per model and calls, errors and result bytes per tool, read from its
transcript (`measure`), and what those tokens cost at `prices.json` (`dollars`).

A harness writes one line per content block, each repeating its message's usage, so usage counts once per message id.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from crew.core.review.review_transcript import entries
from crew.lib.files import atomic_write

PRICES = Path(__file__).with_name("prices.json")  # dollars per million tokens, per model id, in `KINDS` order
KINDS = ("input", "write_5m", "write_1h", "cache_read", "output")
SESSION = "session-transcript"  # in a review directory: the path of the main session's transcript, saved by capture
ORCHESTRATOR = "orchestrator"
ADDRESS = "address"


def tokens_of(usage: dict) -> Counter[str]:
    writes = usage.get("cache_creation") or {}
    hour = int(writes.get("ephemeral_1h_input_tokens") or 0)
    return Counter(
        input=int(usage.get("input_tokens") or 0),
        write_5m=int(usage.get("cache_creation_input_tokens") or 0) - hour,
        write_1h=hour,
        cache_read=int(usage.get("cache_read_input_tokens") or 0),
        output=int(usage.get("output_tokens") or 0),
    )


def result_bytes(content: object) -> int:
    return len((content if isinstance(content, str) else json.dumps(content)).encode())


def measure(found: list[dict]) -> dict | None:
    """`{"models": {id: tokens}, "tools": {name: {calls, errors, bytes}}, "turns": n}` for a transcript's lines, or None when no
    message carries usage (a harness that records none)."""
    messages: dict[object, tuple[str, dict]] = {}
    names: dict[str, str] = {}
    answered: set[str] = set()  # a harness also stores copies of requests: a call and its result count once per id
    tools: dict[str, Counter[str]] = {}
    for index, item in enumerate(found):
        message = item["message"]
        if isinstance(message.get("usage"), dict):
            messages[message.get("id") or index] = (str(message.get("model") or "unknown"), message["usage"])
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and str(block.get("id")) not in names:
                names[str(block.get("id"))] = name = str(block.get("name") or "unknown")
                tools.setdefault(name, Counter(calls=0, errors=0, bytes=0))["calls"] += 1
            elif block.get("type") == "tool_result" and (name := names.get(str(block.get("tool_use_id")))) and str(block.get("tool_use_id")) not in answered:
                answered.add(str(block.get("tool_use_id")))
                tools[name].update(errors=int(block.get("is_error") is True), bytes=result_bytes(block.get("content") or ""))
    models: dict[str, Counter[str]] = {}
    for model, usage in messages.values():
        if any((counted := tokens_of(usage)).values()):
            models.setdefault(model, Counter()).update(counted)
    if not models:
        return None
    return {
        "models": {model: dict(counted) for model, counted in models.items()},
        "tools": {name: dict(counted) for name, counted in tools.items()},
        "turns": len(messages),  # one per model response, the unit `maxTurns` caps
    }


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


def dollars(models: dict[str, dict]) -> float | None:
    """The cost of `measure`'s `models`, or None when one of them has no price: a partial sum would read as cheap."""
    prices = json.loads(PRICES.read_text(encoding="utf-8"))
    if any(model not in prices for model in models):
        return None
    return sum(tokens.get(kind, 0) * price for model, tokens in models.items() for kind, price in zip(KINDS, prices[model], strict=True)) / 1_000_000
