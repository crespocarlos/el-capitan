"""`elcap tool resolve-prepare`: collect immutable resolver evidence."""

from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from core.memory.memory_search import mem_recall
from core.repo.api import guidance, repo_facts
from core.review.review_personas import worker_for
from core.review.review_plan import keep_checks
from core.review.review_pr_reads import current_ids, failing_names, pr_read, waiting_ids
from lib.cli import StepFailed, ToolError
from lib.files import utc_iso
from lib.markdown import Section, fill, render_spaced

PACKAGE = "resolver.in.md"


@dataclass
class ResolvePrepared:
    """The resolver package and the prompt that dispatches it."""

    package: str
    prompt: str
    stale: bool


def package_text(
    view: dict, threads: dict, checks: dict, guide: object, memory: object, head: dict | None, stale: bool, fetched_at: str, repo: str, pr: int, worktree: Path
) -> str:
    """The one evidence package the resolver consumes instead of el-capitan tools."""
    failing = [check for check in checks.get("checks") or [] if check.get("bucket") == "fail"]
    author = str((view.get("author") or {}).get("login") or "")
    parts = [
        Section("# Resolve evidence", ""),
        Section("## Provenance", json.dumps({"fetched_at": fetched_at, "repo": repo, "pr": pr, "worktree": str(worktree)}, indent=2)),
        Section("## PR", json.dumps(view, indent=2, sort_keys=True)),
        Section("## Threads", json.dumps(threads, indent=2, sort_keys=True)),
        Section("## Current thread ids", json.dumps(current_ids(threads.get("threads") or []), indent=2)),
        Section("## Waiting threads", json.dumps(waiting_ids(threads.get("threads") or [], author), indent=2)),
        *([Section("## Failing checks", checks.get("note") or json.dumps(failing, indent=2, sort_keys=True))] if failing or checks.get("note") else []),
        Section("## Guidance", json.dumps(guide, default=lambda item: item.__dict__, indent=2, sort_keys=True)),
        Section("## Memory", json.dumps(memory, default=lambda item: item.__dict__, indent=2, sort_keys=True)),
    ]
    if stale:
        parts.append(Section("## PR head", json.dumps(head or {}, indent=2, sort_keys=True)))
    return render_spaced(parts)


def resolve_prepare(root: str, repo: str, pr: int) -> ResolvePrepared:
    """Prepare one evidence package for `pr-resolver`: the PR, its review threads, its failing CI checks with
    their log excerpts (a checks read that fails is noted, not fatal), guidance and memory. The threads waiting on the
    PR's author are listed apart, and the failing checks handed over are kept (`keep_checks`) for the status read.

    Args:
        root: the checkout of the PR's repository
        repo: OWNER/REPO
        pr: the PR number
    """
    tree = Path(root).resolve()
    step = "view"
    scratch: Path | None = None
    try:
        view = pr_read("view", repo=repo, pr=pr, fields="branch,title,files,headRefOid,author").record
        paths = [str(entry["path"]) for entry in view.get("files") or []]  # gh returns each file as an object
        step = "threads"
        threads = pr_read("threads", repo=repo, pr=pr).record
        step = "checks"
        try:
            checks = pr_read("checks", repo=repo, pr=pr).record
        except ToolError as error:  # the threads are the run's work: an unread check is named, not fatal
            checks = {"note": f"checks unavailable: {error}"}
        step = "guidance"
        guide = guidance(str(tree), paths, kind=worker_for("resolver").name)
        step = "memory"
        memory = mem_recall(str(tree), mode="review", query=str(view.get("title") or ""), paths=paths)
        step = "worktree"
        facts = repo_facts(str(tree), field="head")
        stale = not (facts.head and view.get("headRefOid") and facts.head == view["headRefOid"])
        step = "head"
        scratch = Path(tempfile.mkdtemp(prefix="elcap-resolver-"))
        package = scratch / PACKAGE
        head = pr_read("head", repo=repo, pr=pr, out=str(package.parent / "head")).record if stale else None
        step = "package"
        package.write_text(package_text(view, threads, checks, guide, memory, head, stale, utc_iso(), repo, pr, tree), encoding="utf-8")
        listed = checks.get("checks")
        failing = failing_names(listed if isinstance(listed, list) else [])
        if failing and view.get("headRefOid"):  # the status read's `planned`: this head's failures reached a resolver
            with contextlib.suppress(OSError):  # unkept, the next follow-up dispatches once more; the package still goes
                keep_checks(repo, pr, str(view["headRefOid"]), failing)
    except (ToolError, OSError, ValueError) as error:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
        raise StepFailed(step, str(error)) from error
    return ResolvePrepared(str(package), fill(__name__, "resolver-dispatch.md", package=package, repo=repo, pr=pr, worktree=tree), stale)
