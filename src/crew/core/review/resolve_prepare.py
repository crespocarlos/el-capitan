"""`crew-tool.py resolve-prepare`: collect immutable resolver evidence."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from crew.core.memory.memory_search import mem_recall
from crew.core.review.review_pr_reads import current_ids, pr_read
from crew.core.task.api import guidance, repo_facts, task_context
from crew.lib.cli import StepFailed, ToolError
from crew.lib.files import utc_iso
from crew.lib.markdown import Section, fill, render_spaced

PACKAGE = "resolver.in.md"


@dataclass
class ResolvePrepared:
    """The resolver package and the prompt that dispatches it."""

    package: str
    prompt: str
    stale: bool
    repo: str
    pr: int
    worktree: str


def package_text(
    view: dict,
    threads: dict,
    context: object,
    guide: object,
    memory: object,
    head: dict | None,
    stale: bool,
    fetched_at: str,
    repo: str,
    pr: int,
    worktree: Path,
) -> str:
    """The one evidence package the resolver consumes instead of crew tools."""
    parts = [
        Section("# Resolve evidence", ""),
        Section("## Provenance", json.dumps({"fetched_at": fetched_at, "repo": repo, "pr": pr, "worktree": str(worktree)}, indent=2)),
        Section("## PR", json.dumps(view, indent=2, sort_keys=True)),
        Section("## Threads", json.dumps(threads, indent=2, sort_keys=True)),
        Section("## Current thread ids", json.dumps(current_ids(threads.get("threads") or []), indent=2)),
        Section("## Task context", json.dumps(context, default=lambda item: item.__dict__, indent=2, sort_keys=True)),
        Section("## Guidance", json.dumps(guide, default=lambda item: item.__dict__, indent=2, sort_keys=True)),
        Section("## Memory", json.dumps(memory, default=lambda item: item.__dict__, indent=2, sort_keys=True)),
    ]
    if stale:
        parts.append(Section("## PR head", json.dumps(head or {}, indent=2, sort_keys=True)))
    return render_spaced(parts)


def resolve_prepare(root: str, repo: str, pr: int) -> ResolvePrepared:
    """Prepare one evidence package for `crew-pr-resolver`."""
    tree = Path(root).resolve()
    step = "view"
    try:
        view = pr_read("view", repo=repo, pr=pr, fields="branch,title,files,headRefOid").record
        paths = [str(entry["path"]) for entry in view.get("files") or []]  # gh returns each file as an object
        step = "threads"
        threads = pr_read("threads", repo=repo, pr=pr).record
        step = "guidance"
        guide = guidance(str(tree), paths, kind="resolver")
        step = "task"
        context = task_context(str(tree), branch=str(view.get("branch") or ""), artifacts="task_id,handoff", max_chars=2000)
        step = "memory"
        memory = mem_recall(str(tree), mode="review", query=str(view.get("title") or ""), paths=paths)
        step = "worktree"
        facts = repo_facts(str(tree), field="head")
        stale = not (facts.head and view.get("headRefOid") and facts.head == view["headRefOid"])
        step = "head"
        package = Path(tempfile.mkdtemp(prefix="crew-resolver-")) / PACKAGE
        head = pr_read("head", repo=repo, pr=pr, out=str(package.parent / "head")).record if stale else None
        step = "package"
        package.write_text(package_text(view, threads, context, guide, memory, head, stale, utc_iso(), repo, pr, tree), encoding="utf-8")
    except (ToolError, OSError, ValueError) as error:
        raise StepFailed(step, str(error)) from error
    return ResolvePrepared(str(package), fill(__name__, "resolver-dispatch.md", package=package, repo=repo, pr=pr, worktree=tree), stale, repo, pr, str(tree))
