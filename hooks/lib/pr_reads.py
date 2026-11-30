#!/usr/bin/env python3
"""The rule of `pr-review-reads.sh`: one normalised Read, Grep or Glob event on stdin.

Usage: python3 -I pr_reads.py <runs ledger>. Prints `deny <message>` or nothing.

A reviewer persona (`agent_type` `reviewer-*`, the probe aside, which works in its own worktree at the PR head) may not
read or search the local checkout an open PR review recorded: the ledger's `start` line of a `review` run in mode `pr`
names it as `checkout`, and the run is open until its `end` line or a later run's `start` on that tree, for
`OPEN_HOURS` at most. The target is the tool's
`file_path` or `path`, else a Glob pattern's directory part, else the event's cwd; the review directory (its package
and `head/`) never lies inside a checkout, so it stays readable.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

OPEN_HOURS = 6  # an open run older than this is taken for a review that died without its end line
EXEMPT = {"reviewer-probe"}
GLOB = set("*?[{")


def checkouts(ledger: str, now: float) -> dict[str, str]:
    """Each open PR review's checkout, by review directory. A later `start` line naming the same tree (its `checkout`
    or `target`) closes the earlier PR run: that review died without its end line."""
    started: dict[str, tuple[str, float]] = {}
    ended: set[str] = set()
    try:
        lines = Path(ledger).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            continue
        if record.get("event") == "end":
            ended.add(record["id"])
        if record.get("event") != "start":
            continue
        named = {str(record[key]) for key in ("checkout", "target") if record.get(key)}
        ended |= {run for run, (tree, _) in started.items() if tree in named}
        if record.get("kind") == "review" and record.get("mode") == "pr" and record.get("checkout"):
            started[record["id"]] = (str(record["checkout"]), stamp(str(record.get("at", ""))))
    return {run: tree for run, (tree, at) in started.items() if run not in ended and now - at < OPEN_HOURS * 3600}


def stamp(text: str) -> float:
    """Epoch seconds of a ledger `at` stamp (`YYYY-MM-DDTHH:MM:SSZ`), 0 when unreadable."""
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def target(event: dict) -> Path:
    """The resolved path the call reads or searches."""
    found = event.get("input") if isinstance(event.get("input"), dict) else {}
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    path = str(found.get("file_path") or found.get("path") or "")
    pattern = str(found.get("pattern") or "")
    if not path and pattern.startswith("/"):
        parts = pattern.split("/")
        path = "/".join(parts[: next((i for i, part in enumerate(parts) if GLOB & set(part)), len(parts))]) or "/"
    return (cwd / path).resolve()


def inside(path: Path, tree: str) -> bool:
    return path.is_relative_to(Path(tree).resolve())


def verdict(event: dict, ledger: str) -> str:
    agent = str(event.get("agent_type") or "")
    if not agent.startswith("reviewer-") or agent in EXEMPT:
        return ""
    path = target(event)
    for review, tree in checkouts(ledger, time.time()).items():
        if inside(path, tree) and not inside(path, review):
            return (
                f"deny a PR review reads only its package and {review}/head/, never the local checkout {tree}: "
                "name the missing path@headSHA as a gap ([needs more info])"
            )
    return ""


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 1
    said = verdict(event if isinstance(event, dict) else {}, sys.argv[1])
    if said:
        print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
