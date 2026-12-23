"""Intake: the `.inbox` drafts, and the `mem-inbox` verb that lists, imports and discards them.

`inbox_report` states what importing a draft would do (NOOP, UPDATE, SUPERSEDE, ADD) before any write;
`apply_inbox` imports it, removes the draft and restores every file on failure.
"""

from __future__ import annotations

import argparse
import difflib
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from crew.core.memory.memory_frontmatter import TYPES, UNKNOWN_TYPE, parse_unit, render_unit
from crew.core.memory.memory_paths import MemoryStoreError, memory_root, normalized, repo_key, scope_directory, scope_problem, slug
from crew.core.memory.memory_store import (
    commit_external_changes,
    duplicate_candidates,
    ensure_store,
    git_commit,
    refresh,
    restore_units,
    run_git,
    store_lock,
    stored,
    write_indexes_for_scopes,
)
from crew.lib.cli import ToolError, checkout_root
from crew.lib.files import atomic_write

EXIT_DUPLICATE = 3  # every draft was a duplicate; nothing was imported
REVIEW_QUEUE = "review-queue.jsonl"  # under `.sessions`: the stop hook's queued reviews, which `drain` clears


def inbox_remedy(source: Path, error: OSError | ValueError) -> str:
    """How to clear an unparseable draft: re-draft it under the closest valid type when one is close, then discard it."""
    if isinstance(error, OSError):  # discard removes regular files only
        return f"remove {source} by hand"
    discard = f'crew_mem_inbox(action="discard", files=["{source.name}"])'
    message = str(error)
    unknown = message.removeprefix(UNKNOWN_TYPE) if message.startswith(UNKNOWN_TYPE) else ""
    close = difflib.get_close_matches(unknown, sorted(TYPES), n=1, cutoff=0.6) if unknown else []
    if close:
        return f're-draft it with crew_mem_write(draft=true, type="{close[0]}") carrying its scope, title, body and evidence, then discard it: {discard}'
    return f"discard it: {discard}"


def inbox_report(conn: sqlite3.Connection, source: Path, root: Path) -> str:
    """The verdict for one inbox draft (a draft with no scope takes the repository of `root`): NOOP, UPDATE,
    SUPERSEDE, ADD, or an inbox error."""
    try:
        candidate = parse_unit(source, inferred_scope=repo_key(root))
    except (OSError, ValueError) as error:
        return f"inbox error: {source.name}: {error}; {inbox_remedy(source, error)}"
    existing = conn.execute(
        """
        SELECT id, title, body FROM units
        WHERE scope = ? AND type = ? AND status = 'active'
    """,
        (candidate["scope"], candidate["type"]),
    ).fetchall()
    exact = next((row for row in existing if row["body"] == candidate["body"]), None)
    same_title = next((row for row in existing if normalized(row["title"]) == normalized(candidate["title"])), None)
    overlap = duplicate_candidates(conn, candidate)
    if exact:
        return f"NOOP inbox: {source.name} matches {exact['id']}"
    if same_title:
        return f"UPDATE inbox: {source.name} replaces {same_title['id']}"
    if overlap:
        return f"SUPERSEDE inbox: {source.name} overlaps {' '.join(overlap)}"
    return f"ADD inbox: {source.name}"


def imported_path(unit: dict) -> Path:
    """Where an imported unit lands, suffixed with its id when the name is already taken."""
    base = scope_directory(unit["scope"]) / f"{unit['type']}_{slug(unit['title'])}.md"
    if not base.exists():
        return base
    try:
        if parse_unit(base)["id"] == unit["id"]:
            return base
    except ValueError:
        pass
    return scope_directory(unit["scope"]) / f"{unit['type']}_{slug(unit['title'])}-{unit['id'][:8]}.md"


def gather_inbox(conn: sqlite3.Connection, sources: list[Path], root: Path) -> tuple[list[tuple[Path, str]], list[Path], list[str], list[str], list[str]]:
    """Parse the chosen drafts; returns writes, removals, errors, duplicates, and imported ids.

    The ids are captured here because the import removes each draft, so nothing later can read its
    frontmatter. They are what a caller sees: an `id:` is the handle every other command accepts,
    while the filename is only where the draft happened to live.
    """
    writes, removals, errors, duplicates, ids = [], [], [], [], []
    for source in sources:
        if not source.exists():
            errors.append(f"inbox file not found: {source.name}")
            continue
        try:
            unit = parse_unit(source, inferred_scope=repo_key(root))
        except (OSError, ValueError) as error:
            errors.append(f"parse error: {source.name}: {error}; {inbox_remedy(source, error)}")
            continue
        problem = scope_problem(unit["scope"], root)
        if problem:
            errors.append(f"refused: {source.name}: {problem}; fix its `scope:` line, then import it again")
            continue
        candidate_duplicates = duplicate_candidates(conn, unit)
        if candidate_duplicates:
            duplicates.append(f"{source.name}: duplicate {' '.join(candidate_duplicates)}")
            continue
        target = imported_path(unit)
        writes.append((target, render_unit(unit)))
        removals.append(source)
        ids.append(unit["id"])
    return writes, removals, errors, duplicates, ids


def apply_inbox(writes: list[tuple[Path, str]], removals: list[Path]) -> int:
    """Write the imported units, remove the consumed drafts, and commit; 0 or 2 on failure."""
    backups: list[tuple[Path, str | None]] = []
    try:
        commit_external_changes()
        for path, rendered in writes:
            previous = path.read_text(encoding="utf-8") if path.exists() else None
            atomic_write(path, rendered)
            backups.append((path, previous))
        for source in removals:
            backups.append((source, source.read_text(encoding="utf-8")))
            source.unlink()
        refreshed = refresh(write_indexes=False)
        backups.extend(write_indexes_for_scopes(refreshed))
        refreshed.close()
        run_git(["add", "-A"])
        git_commit(f"mem: import-inbox {len(writes)} units")
    except (OSError, sqlite3.Error, subprocess.SubprocessError, MemoryStoreError) as error:
        restore_units(backups)
        print(str(error), file=sys.stderr)
        return 2
    return 0


def import_inbox(args: argparse.Namespace) -> int:
    """Import the whole inbox or the named drafts, reporting each verdict.

    A bare call takes every draft, which is only safe when the inbox holds nothing from an earlier
    session. Naming the drafts is the explicit form and always allowed; a bulk import needs `--all`,
    and says how many it is about to take so a draft someone wrote weeks ago is never promoted by a
    command whose author only knew about their own.
    """
    ensure_store()
    inbox = memory_root() / ".inbox"
    wanted = set(args.files or [])
    sources = sorted(inbox.glob("*.md")) if args.all or not wanted else [inbox / name for name in wanted]
    if not sources:
        print("no changes")
        return 0
    if not wanted and not args.all:
        print(
            f"error: a bare import would take all {len(sources)} draft(s) from {inbox}; name the files you approved, or pass --all to take the whole inbox deliberately",
            file=sys.stderr,
        )
        for path in sources:
            print(f"  {path.name}", file=sys.stderr)
        return 2
    if args.all:
        print(f"importing all {len(sources)} draft(s) from {inbox}", file=sys.stderr)
    with store_lock():
        conn = refresh(write_indexes=False)
        writes, removals, errors, duplicates, ids = gather_inbox(conn, sources, args.root)
        if writes:
            code = apply_inbox(writes, removals)
            if code:
                return code
        for ident in ids:
            print(ident)
        for error in errors:
            print(error, file=sys.stderr)
        for duplicate in duplicates:
            print(f"skipped: {duplicate}", file=sys.stderr)
        if errors:
            return 1
        if duplicates and not writes:
            return EXIT_DUPLICATE
    return 0


def drafts(root: Path) -> list[dict]:
    """Every inbox draft, newest first, with the fields a decision needs."""
    found = []
    for path in sorted((root / ".inbox").glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            unit = parse_unit(path, inferred_scope="global")
        except (OSError, ValueError):
            unit = {"type": "invalid"}
        found.append({"file": path.name, **{key: unit.get(key, "") for key in ("type", "title", "scope")}, "modified": path.stat().st_mtime})
    return found


@dataclass
class Inbox:
    """The drafts awaiting a decision (newest first), the older ones `since` left out, the stop hook's queued reviews,
    and what the action did."""

    drafts: list[dict]
    older: int
    queued_reviews: int
    done: list[str]


def mem_inbox(root: str, action: Literal["list", "import", "discard", "drain"] = "list", files: list[str] | None = None, since: str = "") -> Inbox:
    """The memory inbox: list the drafts awaiting a decision, import or discard named ones, or drain the review queue.

    Args:
        root: the checkout whose repository scope a draft without one takes
        action: list; import or discard the drafts the owner approved or declined; drain once every draft is decided
        files: import and discard: the draft file names, never the whole inbox
        since: only drafts modified at or after this ISO 8601 time (a task's created_at); the rest are counted
    """
    store, names = memory_root(), [Path(name).name for name in files or []]
    if action in ("import", "discard") and not names:
        raise ToolError("usage", f"{action} needs the draft file names", "files", "list the inbox, then name the drafts", 2)
    done: list[str] = []
    if action == "import":
        top = checkout_root(root)
        done = stored(lambda: import_inbox(argparse.Namespace(files=names, all=False, root=top)), "import").lines
    elif action == "discard":
        missing = [name for name in names if not (store / ".inbox" / name).is_file()]
        if missing:
            raise ToolError("unavailable", f"no such draft: {', '.join(missing)}", "files", "list the inbox for the names", 2)
        for name in names:
            (store / ".inbox" / name).unlink()
        done = [f"discarded {name}" for name in names]
    elif action == "drain":
        (store / ".sessions" / REVIEW_QUEUE).unlink(missing_ok=True)
        done = ["review queue cleared; the drafts are unaffected"]
    pending, queue = drafts(store), store / ".sessions" / REVIEW_QUEUE
    shown = pending
    if since:
        try:
            cutoff = datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
        except ValueError as error:
            raise ToolError("usage", f"since is not an ISO 8601 time: {since}", "since", hint="pass a time such as 2026-12-01T00:00:00Z", exit=2) from error
        shown = [item for item in pending if item["modified"] >= cutoff]
    queued = sum(1 for line in queue.read_text(encoding="utf-8").splitlines() if line.strip()) if queue.is_file() else 0
    return Inbox(shown, len(pending) - len(shown), queued, done)
