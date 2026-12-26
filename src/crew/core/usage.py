"""What an agent's run used: tokens per model and calls, errors and result bytes per tool, read from its
transcript (`measure`), and what those tokens cost at `prices.json` (`dollars`).

A harness writes one line per content block, each repeating its message's usage, so usage counts once per message id.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

PRICES = Path(__file__).with_name("prices.json")  # dollars per million tokens, per model id, in `KINDS` order
KINDS = ("input", "write_5m", "write_1h", "cache_read", "output")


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


def dollars(models: dict[str, dict]) -> float | None:
    """The cost of `measure`'s `models`, or None when one of them has no price: a partial sum would read as cheap."""
    prices = json.loads(PRICES.read_text(encoding="utf-8"))
    if any(model not in prices for model in models):
        return None
    return sum(tokens.get(kind, 0) * price for model, tokens in models.items() for kind, price in zip(KINDS, prices[model], strict=True)) / 1_000_000
