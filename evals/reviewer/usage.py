#!/usr/bin/env python3
"""How many turns and tool calls each persona used in a recorded run, and the caps that data supports.

    uv run python evals/reviewer/usage.py evals/reviewer/recorded/<label>

Reads each `run-<n>.meta.json`: `num_turns` and `calls`. Per arm it prints the median, 95th percentile and maximum of
both, and how many replies ran `uncapped` (`live.py --no-turn-cap`). For a persona with at least `MIN_REPLIES`
uncapped replies it suggests a `tool_budget` (the 95th percentile of calls, plus `MARGIN`) and a `maxTurns` that
`persona-turn-budget` accepts (`tool_budget + 2` or the turns' 95th percentile, whichever is higher). A suggestion
from capped replies would only echo the cap, so none is made from them.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

MIN_REPLIES = 5
MARGIN = 2


def percentile(values: list[int], share: float) -> int:
    """The nearest-rank percentile: the smallest value with at least `share` of the values at or below it."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def usage(run_dir: Path) -> dict[str, dict]:
    """Arm → its replies' turns and call counts, the uncapped count, and the suggested caps (or None)."""
    found: dict[str, dict] = {}
    for meta_path in sorted(run_dir.glob("*/*/run-*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        arm = found.setdefault(meta_path.parts[-3], {"replies": 0, "turns": [], "calls": [], "uncapped": 0})
        arm["replies"] += 1
        if isinstance(meta.get("num_turns"), int):
            arm["turns"].append(meta["num_turns"])
        if isinstance(meta.get("calls"), list):  # absent in replies recorded before the meta kept calls
            arm["calls"].append(len(meta["calls"]))
        arm["uncapped"] += bool(meta.get("uncapped"))
    for arm in found.values():
        budget = percentile(arm["calls"], 0.95) + MARGIN if arm["uncapped"] >= MIN_REPLIES and arm["calls"] else None
        turns = percentile(arm["turns"], 0.95) if arm["turns"] else 0
        arm["suggested"] = {"tool_budget": budget, "maxTurns": max(budget + 2, turns)} if budget is not None else None
    return found


def spread(values: list[int]) -> str:
    return f"p50 {percentile(values, 0.5)}, p95 {percentile(values, 0.95)}, max {max(values)}" if values else "not recorded"


def render(found: dict[str, dict]) -> str:
    lines = []
    for name, arm in sorted(found.items()):
        lines.append(f"{name}: {arm['replies']} replies ({arm['uncapped']} uncapped)")
        lines.append(f"  turns: {spread(arm['turns'])}")
        lines.append(f"  tool calls: {spread(arm['calls'])}")
        if arm["suggested"]:
            lines.append(f"  suggested: tool_budget {arm['suggested']['tool_budget']}, maxTurns {arm['suggested']['maxTurns']}")
        elif name != "plain":
            lines.append(f"  suggested: none (needs {MIN_REPLIES} uncapped replies)")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print("usage: usage.py <recorded run dir>", file=sys.stderr)
        return 2
    print(render(usage(Path(argv[0]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
