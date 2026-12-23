"""Unit writes: add a unit, cite units, supersede, archive, list and show.

An add (`mem_write`) creates a file: it picks the target, refuses a duplicate candidate, and
restores on a failed commit. Citing bumps `used`, and `helped`/`misled` with it; an observation is
evidence, so citing one is skipped with a note. The rest rewrite a stored unit or print units.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.core.memory.memory_frontmatter import TYPES, parse_unit, render_unit, update_frontmatter
from crew.core.memory.memory_paths import MemoryStoreError, canonical_scope, memory_root, observation_directory, scope_directory, scope_problem, slug, today
from crew.core.memory.memory_store import (
    commit_change,
    commit_external_changes,
    duplicate_candidates,
    ensure_store,
    git_commit,
    mutate,
    refresh,
    run_git,
    store_lock,
    stored,
    unit_path,
    unit_row,
    write_indexes_for_scopes,
)
from crew.lib.cli import Ran, ToolError, checkout_root
from crew.lib.files import atomic_write
from crew.lib.output import json_payload, print_lines, rows_limit

EXIT_DUPLICATE = 3  # duplicate candidates found; nothing written


def new_unit(kind: str, title: str, scope: str, body: str, paths: list[str], keywords: list[str], evidence: list[str]) -> dict:
    """The unit `mem_write` writes, with the review date its type implies."""
    return {
        "id": f"{kind}-{slug(title)}",
        "type": kind,
        "scope": scope,
        "title": title,
        "paths": paths,
        "keywords": keywords,
        "status": "active",
        "superseded_by": None,
        "created": today(),
        "modified": today(),
        "review_by": (dt.date.today() + dt.timedelta(days={"feedback": 90, "project": 30, "reference": 180}.get(kind, 120))).isoformat(),
        "evidence": evidence,
        "uses": 0,
        "last_used": None,
        "helped": 0,
        "misled": 0,
        "body": body if body.endswith("\n") else body + "\n",
    }


def free_path(scope: str, kind: str, title: str) -> Path:
    """The target path for a new unit, suffixed until it is free."""
    directory = observation_directory(scope) if kind == "observation" else scope_directory(scope)
    path = directory / f"{kind}_{slug(title)}.md"
    suffix = 2
    while path.exists():
        path = directory / f"{kind}_{slug(title)}-{suffix}.md"
        suffix += 1
    return path


def write_new_unit(unit: dict, path: Path, previous: str | None) -> None:
    """Write the unit and commit it; on a failure, restore the file it replaced and raise ToolError."""
    try:
        commit_external_changes()
        atomic_write(path, render_unit(unit))
        backups = [(path, previous)]
        refreshed = refresh(write_indexes=False)
        backups.extend(write_indexes_for_scopes(refreshed))
        refreshed.close()
        run_git(["add", "-A"])
        git_commit(f"mem: add {unit['id']}")
    except (OSError, sqlite3.Error, subprocess.SubprocessError, MemoryStoreError) as error:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, previous)
        raise ToolError("memory", str(error), "commit", hint="nothing was stored; run crew doctor, then write the unit again", exit=2) from error


@dataclass
class Written:
    """The unit written: its id and file."""

    id: str
    path: str


def mem_write(
    type: str,
    scope: str,
    title: str,
    body: str,
    keywords: list[str] | None = None,
    paths: list[str] | None = None,
    evidence: list[str] | None = None,
    draft: bool = True,
    root: str = "",
) -> Written:
    """Write an inbox draft, or with `draft=False` (an add the owner approved) a durable unit.

    A durable unit that duplicates a candidate is refused (exit 3), naming the units it repeats.

    Args:
        type: feedback, project, procedure, reference, failure-shield or observation
        scope: global, or the repository the unit is about (a placeholder such as `repo` is refused)
        title: one line naming the claim
        body: the unit's claim and its context
        keywords: words a later recall query would use
        paths: repository paths or globs the claim applies to
        evidence: what supports it: observation ids, `path:line` or URLs
        draft: write it to the inbox, where it waits for the owner's approval; false only for an add the owner approved
        root: the checkout whose repository is a valid scope even before the store holds it
    """
    if draft and type == "failure-shield":
        raise ToolError(
            "usage", "failure-shield drafts are not captured; record a durable procedure or feedback claim", "type", "choose procedure or feedback", 2
        )
    if type not in TYPES:
        raise ToolError("usage", f"invalid type: {type}", "type", f"choose from {', '.join(sorted(TYPES))}", 2)
    if not body.strip():
        raise ToolError("usage", "the body is empty", "body", "pass the unit's claim and context", 2)
    try:
        ensure_store()
        problem = scope_problem(scope, checkout_root(root) if root else None)
        if problem:
            raise ToolError("usage", problem, "scope", "pass root= the unit's checkout, or scope=global", 2)
        unit = new_unit(type, title, canonical_scope(scope), body, paths or [], keywords or [], evidence or [])
        if draft:
            path = memory_root() / ".inbox" / f"{type}_{slug(title)}.md"
            atomic_write(path, render_unit(unit))
            return Written(unit["id"], str(path))
        with store_lock():
            duplicates = duplicate_candidates(refresh(write_indexes=False), unit)
            if duplicates:
                raise ToolError("refused", "duplicate of: " + "; ".join(duplicates), "duplicate", "cite or supersede the existing unit instead", EXIT_DUPLICATE)
            path = free_path(unit["scope"], type, title)
            write_new_unit(unit, path, None)
    except (MemoryStoreError, OSError, sqlite3.Error) as error:
        raise ToolError("memory", f"memory unavailable: {error}", "store", "set CREW_MEMORY_DIR to a writable store, or run install.sh", 2) from error
    return Written(unit["id"], str(path))


def cite(args: argparse.Namespace) -> int:
    """Increment the usage counters of each named unit, skipping immutable observations."""
    ensure_store()

    def change() -> list[tuple[Path, str | None]]:
        conn = refresh()
        paths = []
        for ident in args.ids:
            path, row = unit_path(conn, ident, args.root), unit_row(conn, ident, args.root)
            if not path or row is None:
                raise ValueError(f"unknown id: {ident}")
            if row["type"] == "observation":
                print(f"skipped observation (immutable, cite in evidence): {ident}", file=sys.stderr)
                continue
            paths.append(path)
        backups = []
        for path in paths:
            unit = parse_unit(path)
            # `used` is the generic signal: it increments the usage counter. `helped`
            # and `misled` are counters the unit actually stores.
            if args.outcome == "used":
                updates = {"uses": unit["uses"] + 1, "last_used": today()}
            else:
                updates = {"uses": unit["uses"] + 1, "last_used": today(), args.outcome: unit[args.outcome] + 1}
            backups.append(update_frontmatter(path, updates))
        return backups

    try:
        return mutate(f"mem: cite {','.join(args.ids)}", change)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1


def mem_cite(root: str, ids: list[str], outcome: Literal["used", "helped", "misled"]) -> Ran:
    """Count one use of each memory unit a step relied on, with its outcome; an observation is skipped.

    Args:
        root: the checkout whose repository scope an id is looked up in before global
        ids: the `[mem:id]` values cited
        outcome: used, helped, or misled
    """
    top = checkout_root(root)
    return stored(lambda: cite(argparse.Namespace(ids=ids, outcome=outcome, root=top)), "cite")


def mem_read(root: str, id: str = "", scope: str = "", status: Literal["", "active", "superseded", "archived"] = "active", limit: int = 50) -> Ran:
    """One stored memory unit in full by `id`, or the list of units. To find units for a task, use `mem-recall`.

    Args:
        root: the checkout whose repository scope an id is looked up in before global
        id: the unit to print; without it, units are listed (id, type, scope, status, title)
        scope: only this scope: global or a repository's name
        status: list: only units in this status ("" for every one)
        limit: list: at most this many units, by id
    """
    top = checkout_root(root)
    if limit < 1:
        raise ToolError("usage", f"limit must be at least 1, not {limit}", "limit", hint="pass a limit of 1 or more", exit=2)
    if id:
        return stored(lambda: show(argparse.Namespace(id=id, scope=scope or None, root=top)), "show")
    options = argparse.Namespace(scope=scope, status=status, json=False, limit=limit, max_chars=30_000, root=top)
    return stored(lambda: listing(options), "list")


def mem_retire(root: str, id: str, reason: str, replaced_by: str = "") -> Ran:
    """Retire one memory unit the owner approved retiring: archived, or superseded by `replaced_by`. History keeps it.

    Args:
        root: the checkout whose repository scope the id is looked up in before global
        id: the unit to retire
        reason: why, in one line
        replaced_by: the unit that supersedes it, in the same scope
    """
    top = checkout_root(root)
    if replaced_by:
        return stored(lambda: supersede(argparse.Namespace(old=id, new=replaced_by, reason=reason, root=top)), "supersede")
    return stored(lambda: archive(argparse.Namespace(id=id, reason=reason, root=top, scope=None)), "archive")


def supersede(args: argparse.Namespace) -> int:
    """Mark one unit superseded by another, which must share its scope."""
    ensure_store()

    def change() -> list[tuple[Path, str | None]]:
        conn = refresh()
        old = unit_row(conn, args.old, args.root)
        new = unit_row(conn, args.new, args.root, old["scope"] if old else None)
        if not old or not new:
            raise ValueError("unknown id")
        if old["type"] == "observation" or new["type"] == "observation":
            raise ValueError("observations are immutable")
        if old["scope"] != new["scope"]:
            raise ValueError("superseded memories must share a scope")
        if args.old == args.new or new["status"] != "active":
            raise ValueError("the replacement must be another, active unit")
        path = unit_path(conn, args.old, args.root)
        return [update_frontmatter(path, {"status": "superseded", "superseded_by": args.new})]

    why = " ".join(getattr(args, "reason", "").split())
    try:
        return mutate(f"mem: supersede {args.old}" + (f": {why}" if why else ""), change)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1


def archive(args: argparse.Namespace) -> int:
    """`archive ID`, the CLI adapter over `archive_reason`: 0 when done; 1 for a refusal, 2 for a store failure, the
    reason on stderr."""
    try:
        reason = archive_reason(args.id, args.root, getattr(args, "scope", None), why=getattr(args, "reason", ""))
    except MemoryStoreError as error:
        print(str(error), file=sys.stderr)
        return 2
    if reason:
        print(reason, file=sys.stderr)
    return 1 if reason else 0


def archive_reason(ident: str, root: Path, scope: str | None = None, why: str = "") -> str:
    """Archive one unit (looked up in `scope`, else the scope of `root`, then global), `why` in the store's commit
    message; "" when done, else why it was refused (an unknown id, an immutable observation). A store failure raises
    MemoryStoreError."""

    def change() -> list[tuple[Path, str | None]]:
        conn = refresh()
        path, row = unit_path(conn, ident, root, scope), unit_row(conn, ident, root, scope)
        if not path or row is None:
            raise ValueError("unknown id")
        if row["type"] == "observation":
            raise ValueError("observations are immutable")
        return [update_frontmatter(path, {"status": "archived"})]

    try:
        commit_change(f"mem: archive {ident}" + (f": {' '.join(why.split())}" if why else ""), change)
    except ValueError as error:
        return str(error)
    return ""


def mem_rescope(id: str, scope: str, root: str = "", from_scope: str = "") -> Written:
    """Move one unit to another scope: its file into that scope's directory, its `scope:` rewritten; after the owner's go.

    Args:
        id: the unit's id, looked up in every scope
        scope: the scope it moves to: global or a repository's name (a placeholder such as `repo` is refused)
        root: the checkout whose repository is a valid scope even before the store holds it
        from_scope: the unit's current scope, needed only when the id is in more than one
    """
    target = canonical_scope(scope)
    problem = scope_problem(target, checkout_root(root) if root else None)
    if problem:
        raise ToolError("usage", problem, "scope", "pass root= the target repository's checkout, or scope=global", 2)
    written: list[tuple[Path, str | None]] = []

    def change() -> list[tuple[Path, str | None]]:
        conn = refresh()
        found = conn.execute("SELECT * FROM units WHERE id = ?", (id,)).fetchall()
        rows = [row for row in found if not from_scope or row["scope"] == canonical_scope(from_scope)]
        if not rows:
            raise ValueError(f"{id} is not in scope {from_scope}" if found else f"unknown id {id}")
        if len(rows) > 1:
            raise ValueError(f"{id} is in scopes {', '.join(row['scope'] for row in rows)}: pass from_scope")
        row = rows[0]
        if row["type"] == "observation":
            raise ValueError("observations are immutable")
        if conn.execute("SELECT 1 FROM units WHERE id = ? AND scope = ?", (id, target)).fetchone():
            raise ValueError(f"{target} already holds {id}")
        source, unit = memory_root() / row["source_path"], parse_unit(memory_root() / row["source_path"])
        path = free_path(target, row["type"], row["title"])
        written.extend([(path, None), (source, source.read_text(encoding="utf-8"))])
        atomic_write(path, render_unit({**unit, "scope": target, "modified": today()}))
        source.unlink()
        return written

    try:
        commit_change(f"mem: rescope {id} to {target}", change, written)
    except ValueError as error:
        raise ToolError("refused", str(error), "id", hint="pass an id crew_mem_read lists, with from_scope when two scopes hold it", exit=2) from error
    except MemoryStoreError as error:
        raise ToolError(
            "memory", f"could not rescope {id}: {error}", "store", hint="the unit was left where it was; run crew doctor, then retry", exit=2
        ) from error
    return Written(id, str(written[0][0]))


def listing(args: argparse.Namespace) -> int:
    """Every unit, optionally narrowed by scope and status; `--json` for machines."""
    ensure_store()
    conn = refresh()
    clauses, values = [], []
    if args.scope:
        clauses.append("scope = ?")
        values.append(canonical_scope(args.scope))
    if args.status:
        clauses.append("status = ?")
        values.append(args.status)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute("SELECT id, type, scope, status, title FROM units" + where + " ORDER BY id", values)
    entries = [dict(row) for row in rows]
    if args.json:
        print(json_payload(entries, args.limit, args.max_chars, what="memory units"))
        return 0
    printed, marker = rows_limit(entries, args.limit)
    lines = ["\t".join(str(entry[key]) for key in ("id", "type", "scope", "status", "title")) for entry in printed]
    if marker:
        lines.append(marker)
    print_lines(lines, args.max_chars, what="memory units", flag="--limit")
    return 0


def show(args: argparse.Namespace) -> int:
    """Print one stored unit exactly as it is on disk.

    The search covers the current repository's scope and global, which is where a unit named in a
    prompt usually lives. `--scope` reaches a unit filed under another repository, so an id printed
    by `import-inbox` is always reachable even when the draft named a different scope than this
    checkout resolves to.
    """
    ensure_store()
    conn = refresh()
    path = unit_path(conn, args.id, args.root, args.scope)
    if not path:
        print("unknown id", file=sys.stderr)
        return 1
    print(path.read_text(encoding="utf-8"), end="")
    return 0
