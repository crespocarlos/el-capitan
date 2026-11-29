"""The context a dispatched agent starts from: repository guidance per path, and ranked memory.

`collect` is the `guidance` verb's record: per directory from the root to a target, `AGENTS.md`, else
`CLAUDE.md`, each file's content once. `memory_context` is the ranked recall's text, or `(None, reason)` when the
store is unavailable, so a caller records the gap instead of an empty file.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def guidance_paths(root: Path, target: Path) -> list[Path]:
    """The guidance files that apply to `target`, from the repository root to its directory.

    An `AGENTS.md` wins over a `CLAUDE.md` in the same directory: it is the harness-neutral file,
    and loading both would duplicate every rule for a path that has each.
    """
    resolved = root / target  # a relative target is read from the checkout, never the process's cwd
    directory = resolved if resolved.is_dir() else resolved.parent
    try:
        directory = directory.resolve()
        relative = directory.relative_to(root)
    except ValueError as error:
        raise ValueError(f"target is outside repository: {target}") from error

    ancestors = [root]
    current = root
    for part in relative.parts:
        current = current / part
        ancestors.append(current)

    result = []
    for ancestor in ancestors:
        agents = ancestor / "AGENTS.md"
        claude = ancestor / "CLAUDE.md"
        if agents.is_file():
            result.append(agents)
        elif claude.is_file():
            result.append(claude)
    return result


def collect(root: Path, paths: list[Path]) -> dict:
    """`{"root", "files", "targets"}`: each guidance file's content once, and each target's chain or error."""
    files: dict[str, str] = {}
    targets = []
    for path in paths:
        try:
            guidance = guidance_paths(root, path)
            for item in guidance:
                files.setdefault(str(item), item.read_text(encoding="utf-8", errors="replace"))
            targets.append({"path": str(path), "guidance": [str(item) for item in guidance]})
        except (OSError, ValueError) as error:
            targets.append({"path": str(path), "guidance": [], "error": str(error)})
    return {"root": str(root), "files": files, "targets": targets}


def memory_context(mode: str, query: str, paths: list[str], repo: str | None = None, root: Path | None = None) -> tuple[str | None, str]:
    """`(text, "")` from the ranked recall `crew-mem.py context` prints, or `(None, reason)` when it fails.

    The scope is `repo` (`owner/repo` or a bare name), else the checkout at `root`; with neither, no recall."""
    from crew.core.memory.memory_paths import MemoryStoreError, canonical_scope
    from crew.core.memory.memory_search import ensure_store, ranked_lines, ranked_units, refresh, selected_scopes

    if root is None and not repo:
        return None, "no repository scope: pass repo or root"
    scopes = selected_scopes(repo, root) if root is not None else ["global", canonical_scope(repo or "")]
    try:
        ensure_store()
        chosen = ranked_units(refresh(), query, paths, mode, scopes)
    except (MemoryStoreError, OSError, sqlite3.Error) as error:
        return None, str(error).splitlines()[0] if str(error) else type(error).__name__
    return ("\n".join(ranked_lines(chosen)) if chosen else "memory: no relevant entries") + "\n", ""
