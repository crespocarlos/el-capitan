"""The read verbs as typed functions: repository facts and guidance.

Each takes typed parameters with defaults, returns a dataclass and raises `ToolError` with an enumerated code;
`crew-tool.py` builds its command line from these signatures, and an MCP server can register them unchanged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from crew.lib.cli import ToolError, checkout_root


@dataclass
class Collection:
    """Items, cut at a limit with a hint naming how to get the rest: never a silent cut."""

    items: list
    returned: int
    total: int
    truncated: bool
    hint: str = ""


@dataclass
class RepoFacts:
    """The checkout's facts; each is None unless asked (`--field`), and the diff fields only when asked by name."""

    root: str | None = None
    branch: str | None = None
    head: str | None = None
    upstream: str | None = None
    staged: list[str] | None = None
    changed: list[str] | None = None
    staged_dirty: list[str] | None = None
    untracked: list[str] | None = None
    dirty: bool | None = None
    head_short: str | None = None
    remote: str | None = None
    remote_url: str | None = None
    remotes: dict[str, str] | None = None
    repo: str | None = None
    repo_name: str | None = None
    origin_repo: str | None = None
    default_branch: str | None = None
    diff_base: str | None = None
    fork_point: str | None = None
    diff_source: str | None = None
    changed_files: list[str] | None = None
    diff_stat: str | None = None
    diff: str | None = None
    mcp: dict[str, list[str]] | None = None


def repo_facts(root: str, field: str = "", remote: str = "", network: bool = False, files: list[str] | None = None) -> RepoFacts:
    """Root, branch, files, remotes, default branch, the review diff and the MCP servers per role, each read only when asked.

    Args:
        root: the checkout to read
        field: one fact (default: all but the diff fields and mcp): root, branch, head, upstream, staged,
            changed, staged_dirty, untracked, dirty, head_short, remote, remote_url, remotes, repo, repo_name,
            origin_repo, default_branch, diff_base, fork_point, diff_source, changed_files, diff_stat, diff or mcp
        remote: the remote to report (default: upstream, else origin)
        network: resolve default_branch over the network (gh, then git)
        files: narrow the diff fields to these paths
    """
    from crew.core.repo.repo_facts import DEFAULT, FIELDS, Facts, NothingToReview
    from crew.lib.git import GitError

    if field and field not in FIELDS:
        raise ToolError("usage", f"no field {field}", "arguments", f"choose from {', '.join(FIELDS)}", 2)
    try:
        return RepoFacts(**Facts(checkout_root(root), remote, network, files).record((field,) if field else DEFAULT))
    except NothingToReview as error:
        raise ToolError("nothing_to_review", str(error), "diff", "review an open PR (crew review PR #N) or a spec (crew review spec)") from error
    except GitError as error:
        raise ToolError("not_a_repo", str(error), "repo", "run inside a git checkout, or pass --root", 2) from error


@dataclass
class Guidance:
    """The guidance files from the root to each path, ranked and capped for `kind` unless `full`."""

    files: dict[str, str]
    note: str = ""


def guidance(root: str, paths: list[str], kind: str = "builder", full: bool = False) -> Guidance:
    """The AGENTS.md (else CLAUDE.md) files from the checkout root to each path, ranked and capped for `kind`.

    Args:
        root: the checkout the paths belong to; a relative path is read from it
        paths: the files or folders the work touches
        kind: whose cap and ranking apply (builder: whoever edits; reviewer-<lens>, explorer, ...)
        full: every guidance file whole, uncapped
    """
    from crew.core.repo.guidance import collect, kinds, narrow

    if kind not in kinds():
        raise ToolError("usage", f"unknown kind {kind}", "arguments", f"choose from {', '.join(kinds())}", 2)
    checkout = checkout_root(root)
    record = collect(checkout, [Path(path) for path in paths])
    if all("error" in target for target in record["targets"]):
        raise ToolError("unresolved", "no target resolved", "paths", "pass paths inside the checkout")
    relative = [os.path.relpath((checkout / path).resolve(), checkout) for path in paths]
    if full:
        return Guidance(record["files"])
    return Guidance(*narrow(kind, record["files"], relative))
