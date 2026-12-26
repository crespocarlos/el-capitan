#!/usr/bin/env python3
"""Memory maintenance: init and consolidate.

Store lifecycle and the bulk report over the whole store. Inbox drafting and importing are
`memory_inbox`, and moving units between machines is `memory_transfer`, because each has its own
failure modes.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from crew.core.memory.memory_add import archive_reason
from crew.core.memory.memory_inbox import REVIEW_QUEUE, inbox_report
from crew.core.memory.memory_paths import MemoryStoreError, memory_root, normalized, repo_key, tokens
from crew.core.memory.memory_search import is_stale
from crew.core.memory.memory_store import DUPLICATE_OVERLAP, ensure_store, initialize_database, refresh, run_git, store_errors
from crew.lib.cli import checkout_root
from crew.lib.files import atomic_write

SESSION_KEEP_DAYS = 30  # telemetry older than this is deleted at install; nothing reads it past a month
PROMOTE_USES = 5  # the uses, none misleading, at which consolidation proposes promoting a unit


def prune_sessions(root: Path, now: float | None = None) -> int:
    """Delete session telemetry untouched for `SESSION_KEEP_DAYS`; the review queue stays. Returns how many went."""
    cutoff = (time.time() if now is None else now) - SESSION_KEEP_DAYS * 86400
    removed = 0
    for path in (root / ".sessions").glob("*.jsonl"):
        if path.name != REVIEW_QUEUE and path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
            path.unlink()
            removed += 1
    return removed


def init_store() -> int:
    """Create every store directory, the ignore file, and the index; prune old session telemetry."""
    root = memory_root()
    root.mkdir(parents=True, exist_ok=True)
    prune_sessions(root)
    for directory in (root / "global", root / "repos", root / "observations", root / ".inbox"):
        directory.mkdir(exist_ok=True)
    ignore = root / ".gitignore"
    existing = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    # `.sessions` holds raw tool telemetry; never commit it alongside approved units.
    additions = [line for line in (".index.sqlite", ".lock", ".sessions/") if line not in existing.splitlines()]
    if additions:
        atomic_write(ignore, existing + ("" if not existing or existing.endswith("\n") else "\n") + "\n".join(additions) + "\n")
    if not (root / ".git").exists():
        run_git(["init", "-q"])
    initialize_database()
    return 0


def duplicate_report(rows: list) -> list[str]:
    """The near-duplicate pairs in one scope and type, reported once per pair in row order."""
    report = []
    for index, row in enumerate(rows):
        unit = {"scope": row["scope"], "type": row["type"], "title": row["title"], "body": row["body"]}
        for other in rows[index + 1 :]:
            candidate = {"scope": other["scope"], "type": other["type"], "title": other["title"], "body": other["body"]}
            left, right = set(tokens(unit["body"])), set(tokens(candidate["body"]))
            overlap = len(left & right) / len(left | right) if left or right else 0
            if (
                unit["scope"] == candidate["scope"]
                and unit["type"] == candidate["type"]
                and (normalized(unit["title"]) == normalized(candidate["title"]) or overlap >= DUPLICATE_OVERLAP)
            ):
                report.append(f"near-duplicate: {row['id']} {other['id']}")
    return report


def proposals(root: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """What consolidation would do from the checkout `root`, one line each, and the `(id, scope)` of each unit it would
    archive, from any scope."""
    ensure_store()
    conn = refresh()
    report, archives = [], []
    scope = repo_key(root)
    rows = conn.execute("SELECT * FROM units WHERE status = 'active' AND type != 'observation'").fetchall()
    for row in rows:
        paths = json.loads(row["paths"] or "[]")
        # Paths are relative to the unit's own repository, so they can only be checked
        # in a checkout of that repository. Checking another repo's paths reports
        # every one of them as missing.
        if row["scope"] == scope:
            missing = [p for p in paths if not any(token in p for token in "*?[") and not (root / p).exists()]
            if missing:
                report.append(f"missing path: {row['id']} ({', '.join(missing[:2])})")
        if is_stale(row["review_by"]) and row["uses"] == 0:
            report.append(f"archive: {row['id']}")
            archives.append((row["id"], row["scope"]))
        if row["uses"] >= PROMOTE_USES and row["misled"] == 0:
            report.append(f"promote: {row['id']}")
    report.extend(duplicate_report(rows))
    for source in sorted((memory_root() / ".inbox").glob("*.md")):
        report.append(inbox_report(conn, source, root))
    return report, archives


def consolidate(args: argparse.Namespace) -> int:
    """Report what consolidation would do, then archive the confirmed units."""
    report, archives = proposals(args.root)
    print("\n".join(report) if report else "no proposals")
    if args.dry_run or not archives or input("Archive proposed units? [y/N] ").strip().lower() != "y":
        return 0
    _, failed = archive_all(archives, args.root)
    for line in failed:
        print(f"could not archive {line}", file=sys.stderr)
    print(run_git(["diff", "--stat"], check=False).stdout, end="")
    return 1 if failed else 0


def archive_all(archives: list[tuple[str, str]], root: Path) -> tuple[list[str], list[str]]:
    """Archive each `(id, scope)` in its own scope, past any failure: the ids archived, and `id: reason` per failure."""
    archived, failed = [], []
    for ident, scope in archives:
        try:
            reason = archive_reason(ident, root, scope)
        except MemoryStoreError as error:
            reason = str(error)
        if reason:
            failed.append(f"{ident}: {reason}")
        else:
            archived.append(ident)
    return archived, failed


@dataclass
class Consolidation:
    """Consolidation's proposals, the units archived when applied, and each unit that could not be, with why."""

    proposals: list[str]
    archived: list[str]
    failed: list[str]


def mem_consolidate(root: str, apply: bool = False) -> Consolidation:
    """Consolidation's proposals: archive, promote, missing paths, duplicates, and each inbox draft's verdict.

    Args:
        root: the checkout whose units' paths are checked
        apply: archive the units proposed for archiving, each in its own scope, after the owner's go
    """
    top = checkout_root(root)
    with store_errors("consolidate"):
        report, archives = proposals(top)
        archived, failed = archive_all(archives, top) if apply else ([], [])
    return Consolidation(report, archived, failed)
