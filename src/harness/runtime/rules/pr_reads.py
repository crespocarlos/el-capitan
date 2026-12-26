"""The `pr-review-reads` rule (`contract.json`, `pre_read`): one Read, Grep, Glob or code-search MCP call.

A reviewer persona (`agent_type` `reviewer-*`, the probe aside, which works in its own worktree at the PR head) may not
read or search the local checkout an open PR review recorded, nor search a code index; the verifier may search an index,
only to find which path to fetch at the head, and like any persona never reads the checkout: the ledger's `start` line of a `review` run in mode `pr`
names it as `checkout`, and the run is open until its `end` line or a later run's `start` on that tree, for
`OPEN_HOURS` at most. A persona whose own dispatch marker names a review directory (the event's `review_dir`, which
`elcap hook` reads from the persona's transcript) whose `run.json` mode is one of `FREE_MODES` (self, changes, spec,
idea) reads freely; an unknown dispatch, or any other mode, is judged as a PR review's. The target is the tool's
`file_path` or `path`, else a Glob pattern's directory part, else the event's cwd; the review directory (its package
and `head/`) never lies inside a checkout, so it stays readable.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from harness.runtime.guard.denial import deny
from lib.runtime import RuntimePaths

RULE = "pr-review-reads"
OPEN_HOURS = 6  # an open run older than this is taken for a review that died without its end line
EXEMPT = {"reviewer-probe"}
LOCATOR = {"reviewer-verifier"}  # may code-search to find which path to fetch at the head, never to read the checkout
GLOB = set("*?[{")
# The non-PR modes of `review_vocabulary.Mode` (read by `review_flow.run_mode`), the source of truth: harness code does
# not import core, so a mode outside this set, a renamed one included, is judged as a PR review's.
FREE_MODES = {"self", "changes", "spec", "idea"}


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
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
    except ValueError:
        return 0.0


def target(event: dict) -> Path:
    """The resolved path the call reads or searches."""
    given = event.get("input")
    found = given if isinstance(given, dict) else {}
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    path = str(found.get("file_path") or found.get("path") or "")
    pattern = str(found.get("pattern") or "")
    if not path and pattern.startswith("/"):
        parts = pattern.split("/")
        path = "/".join(parts[: next((i for i, part in enumerate(parts) if GLOB & set(part)), len(parts))]) or "/"
    return (cwd / path).resolve()


def inside(path: Path, tree: str) -> bool:
    return path.is_relative_to(Path(tree).resolve())


def mode_of(review: str) -> str:
    """The mode a review directory's `run.json` records, "" when none is named or it is unreadable."""
    if not review:
        return ""
    try:
        record = json.loads((Path(review) / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(record.get("mode") or "") if isinstance(record, dict) else ""


def code_search(event: dict, open_reviews: dict[str, str]) -> str:
    """The deny for a code-search call: its index holds another ref (usually the default branch), not the PR head.

    It binds a persona of a PR review: one whose own dispatch is a `pr` run, or whose dispatch cannot be read and
    whose cwd lies in an open PR review's checkout. A persona of any other review, or in another tree, passes."""
    review_dir = str(event.get("review_dir") or "")
    own = review_dir if mode_of(review_dir) == "pr" else ""
    if not own:
        cwd = Path(str(event.get("cwd") or Path.cwd())).resolve()
        own = next((review for review, tree in open_reviews.items() if inside(cwd, tree)), "")
    if not own:
        return ""
    return (
        f"a PR review reads only its package and {own}/head/, never a code-search index of another ref: "
        "name the missing path@headSHA as a gap ([needs more info])"
    )


def verdict(event: dict, ledger: str) -> str:
    agent = str(event.get("agent_type") or "")
    if not agent.startswith("reviewer-") or agent in EXEMPT:
        return ""
    if mode_of(str(event.get("review_dir") or "")) in FREE_MODES:
        return ""  # the persona's own dispatch is a non-PR review's: a PR review beside it is not its
    open_reviews = checkouts(ledger, time.time())
    if str(event.get("tool") or "").startswith("mcp__"):
        return "" if agent in LOCATOR else code_search(event, open_reviews)
    path = target(event)
    for review, tree in open_reviews.items():
        if inside(path, tree) and not inside(path, review):
            return (
                f"a PR review reads only its package and {review}/head/, never the local checkout {tree}: "
                "name the missing path@headSHA as a gap ([needs more info])"
            )
    return ""


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    """The event's denial, else {}: any agent but a reviewer persona, or no ledger, passes."""
    if not str(event.get("agent_type") or "").startswith("reviewer-"):
        return {}
    ledger = RuntimePaths.default(Path(env.get("HOME") or Path.home())).state / "runs.jsonl"
    if not ledger.is_file():
        return {}
    said = verdict(event, str(ledger))
    return deny(RULE, said, str(event["agent_type"]), str(event.get("harness") or ""), env) if said else {}
