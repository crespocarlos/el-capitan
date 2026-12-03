#!/usr/bin/env python3
"""Where the memory store lives, and how a scope names a directory inside it.

The base of the memory package (roots, database path, scope, text normalization); it imports no
other memory module. Scope is the upstream repository's bare name, so a fork and its worktrees share
one store; when git cannot answer, `repo_key` falls back to the directory name.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

from crew.lib.git import GitError, remote_url, remotes, repo_name_from_url, toplevel
from crew.lib.runtime import RuntimePaths

PLACEHOLDER_SCOPES = {"repo", "project"}  # template words written as a scope, never a repository's name


class MemoryStoreError(Exception):
    """Expected unavailable/corrupt-store error."""


def memory_root(paths: RuntimePaths | None = None) -> Path:
    runtime = paths or RuntimePaths.default()
    return Path(os.environ.get("CREW_MEMORY_DIR", runtime.memory))


def journal_root(paths: RuntimePaths | None = None) -> Path:
    runtime = paths or RuntimePaths.default()
    return Path(os.environ.get("CREW_JOURNAL_DIR", runtime.journal))


def database_path(paths: RuntimePaths | None = None) -> Path:
    return memory_root(paths) / ".index.sqlite"


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "memory"


def today() -> str:
    return dt.date.today().isoformat()


def tokens(value: str) -> list[str]:
    return re.findall(r"[a-z0-9]{2,}", value.lower())


def repo_key(directory: Path) -> str:
    """The repository scope of the checkout `directory`: the upstream (or origin) repository's bare name.

    A fork's `upstream` wins over `origin`; a local-path or file:// remote gives its last path
    segment (`lib.git.repo_name_from_url`), so existing scopes keep their key. Git failing is not an
    error for a scope (the store must still open): the directory name is the fallback.
    """
    try:
        top = toplevel(directory)
    except GitError:
        return directory.resolve().name
    for remote_name in ["upstream", "origin", *remotes(top)]:
        url = remote_url(top, remote_name)
        if not url:
            continue
        found = repo_name_from_url(url)
        if found:
            return found
    return top.name


def canonical_scope(value: str) -> str:
    if value == "global":
        return "global"
    value = value.removeprefix("repo:")
    owner_repo = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/([A-Za-z0-9._-]+?)(?:\.git)?", value)
    return owner_repo.group(1) if owner_repo else value


def scope_directory(scope: str, paths: RuntimePaths | None = None) -> Path:
    scope = canonical_scope(scope)
    return memory_root(paths) / ("global" if scope == "global" else f"repos/{scope}")


def known_repositories(root: Path | None, paths: RuntimePaths | None = None) -> set[str]:
    """The repository names a scope may take: `root`'s when it is a checkout, each task's recorded remote, and each
    stored repository scope, the placeholders aside."""
    runtime = paths or RuntimePaths.default()
    found: set[str] = set()
    with contextlib.suppress(GitError):  # a directory that is no checkout names no repository
        found |= {repo_key(toplevel(root))} if root else set()
    found |= {name for url in task_remotes(paths=runtime).values() if (name := repo_name_from_url(url))}
    found |= {path.name for path in (memory_root(runtime) / "repos").glob("*") if path.is_dir()}
    return found - PLACEHOLDER_SCOPES


def task_remotes(home: Path | None = None, paths: RuntimePaths | None = None) -> dict[Path, str]:
    """Each task directory under `<home>/.agent/tasks` (default the user's) with the remote URL its `.task-id`
    records; an unreadable or remote-less record is skipped."""
    found: dict[Path, str] = {}
    tasks = home / ".agent" / "tasks" if home else (paths or RuntimePaths.default()).tasks
    for record in sorted(tasks.glob("*/.task-id")):
        try:
            url = str(json.loads(record.read_text(encoding="utf-8")).get("repo_remote_url") or "")
        except (OSError, ValueError, AttributeError):
            continue
        if url:
            found[record.parent] = url
    return found


def scope_problem(scope: str, root: Path | None = None, paths: RuntimePaths | None = None) -> str:
    """Why `scope` is not one a unit may take, naming the fix, or "" for `global` and a known repository."""
    name = canonical_scope(scope)
    known = known_repositories(root, paths)
    if name == "global" or name in known:
        return ""
    return f"scope {scope!r} names no repository: pass global or a repository's name ({', '.join(sorted(known)) or 'none known yet'})"


def observation_directory(scope: str, paths: RuntimePaths | None = None) -> Path:
    scope = canonical_scope(scope)
    if scope in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]+", scope):
        raise ValueError(f"invalid observation scope: {scope!r}")
    return memory_root(paths) / "observations" / scope


def scope_from_path(path: Path, paths: RuntimePaths | None = None) -> str:
    """The scope a stored unit's own path implies, for a file whose frontmatter omits one."""
    relative = path.relative_to(memory_root(paths))
    if relative.parts[0] == "global":
        return "global"
    if len(relative.parts) >= 2 and relative.parts[0] in {"repos", "observations"}:  # noqa: PLR2004 - a directory and its scope
        return relative.parts[1]
    raise ValueError(f"{path} names no scope: it is under neither global/, repos/ nor observations/")


def source_files(paths: RuntimePaths | None = None) -> Iterator[Path]:
    """Every stored unit file, across global, every repository, and every observation scope."""
    root = memory_root(paths)
    for directory in [root / "global", *(root / "repos").glob("*"), *(root / "observations").glob("*")]:
        if directory.is_dir():
            yield from sorted(file for file in directory.glob("*.md") if file.name not in {"INDEX.md", "MEMORY.md"})
