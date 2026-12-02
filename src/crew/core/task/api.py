"""The task verbs as typed functions: context, list, repository facts, guidance, a move, a log entry, a stage's setup, the worker lock and ship.

Each takes typed parameters with defaults, returns a dataclass and raises `ToolError` with an enumerated code;
`crew-tool.py` builds its command line from these signatures, and an MCP server can register them unchanged.
"""

from __future__ import annotations

import json
import os
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from crew.lib.cli import ToolError, checkout_root


@dataclass
class Step:
    """A run-dependent workflow step the harness's progress panel mirrors: an implement task, a dispatched lens."""

    id: str
    title: str
    active_form: str


@dataclass
class Prepared:
    """A stage's setup: its work directory, one summary line, its dispatch prompts in order, their steps, its `next` step."""

    work_dir: str
    summary: str
    prompts: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    next: str = ""


@dataclass
class Shipped:
    """A finished ship: the task (or branch), its PR, each step as run or `<step> already done`, the next step or why none."""

    shipped: str
    pr: str
    steps: list[str]
    next: str = ""
    warning: str = ""


@dataclass
class TaskContext:
    """The task for this checkout or directory: `state` ok, or none with `task_dir` empty; the artifacts asked for."""

    state: Literal["ok", "none"]
    task_dir: str
    status: str | None = None
    slug: str | None = None
    branch: str | None = None
    remote: str | None = None
    artifacts: dict[str, str] = field(default_factory=dict)
    note: str = ""  # several tasks matched: which one was taken


def identity(directory: Path) -> TaskContext:
    from crew.core.task.task_status import read_status

    try:
        record = json.loads((directory / ".task-id").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ToolError("not_a_task", f"{directory} has no readable .task-id ({error})", "resolve", "pass a task directory under ~/.agent/tasks", 2) from error
    return TaskContext("ok", str(directory), read_status(directory / "SPEC.md"), record.get("slug"), record.get("branch"), record.get("repo_remote_url"))


def task_context(root: str, task_dir: str = "", branch: str = "", remote: str = "", artifacts: str = "", max_chars: int = 12_000) -> TaskContext:
    """The task for a directory, else CREW_TASK_DIR, else the checkout's repo and branch, with the artifacts asked for.

    Args:
        root: the checkout whose repo and branch resolve the task
        task_dir: this task directory
        branch: resolve for this branch instead of the checkout's
        remote: resolve for this remote URL instead of origin's
        artifacts: comma-separated: task_id, spec, progress, report (the newest, after `(from <file>)`), review, deferred, handoff, criteria (crew open pr's),
            ticked (the task ids SPEC.md ticks)
        max_chars: per artifact; a cut keeps the newest end of a log
    """
    from crew.core.task.task_artifacts import ARTIFACT_KEYS, artifact_texts
    from crew.core.task.task_resolve import ResolverUnavailable, best_match, matching_tasks, resolve_context

    requested = [key.strip() for key in artifacts.split(",") if key.strip()]
    unknown = sorted(set(requested) - ARTIFACT_KEYS)
    if unknown or max_chars < 1:
        raise ToolError("usage", f"unknown artifacts {unknown} or --max-chars below 1", "arguments", f"choose from {sorted(ARTIFACT_KEYS)}", 2)
    directory = task_dir or ("" if branch or remote else os.environ.get("CREW_TASK_DIR", ""))
    if directory:
        found = identity(Path(directory).expanduser())
    else:
        try:
            if not (remote and branch):
                remote, branch = resolve_context(checkout_root(root), remote, branch)
        except ResolverUnavailable as error:
            raise ToolError("unresolved", str(error), "resolve", "check out a branch with an origin remote, or pass --task-dir", 2) from error
        matches = matching_tasks(remote, branch)
        if not matches:
            return TaskContext("none", "", remote=remote, branch=branch)
        best = best_match(matches)
        found = identity(Path(best))
        found.remote, found.branch = remote, branch
        found.note = f"{len(matches)} tasks match this repo and branch; using {best} (newest not DONE)" if len(matches) > 1 else ""
    if requested:
        found.artifacts = artifact_texts(Path(found.task_dir), requested, max_chars, found.branch or "")
    return found


@dataclass
class TaskItem:
    """One task, compact: id, status, slug, repo, idle days, `criteria`: every SPEC.md checkbox (not only criteria) done/total."""

    id: str
    status: str | None
    slug: str
    repo: str
    idle_days: int
    criteria: str


@dataclass
class Collection:
    """Items, cut at a limit with a hint naming how to get the rest: never a silent cut."""

    items: list
    returned: int
    total: int
    truncated: bool
    hint: str = ""


def collection(items: list, limit: int) -> Collection:
    kept, cut = items[:limit], len(items) > limit
    return Collection(kept, len(kept), len(items), cut, f"{len(items) - len(kept)} more: raise --limit" if cut else "")


def task_list(root: str, repo: str = "", status: list[str] | None = None, all: bool = False, limit: int = 30) -> Collection:
    """Tasks, one compact item each, newest activity first; DONE only with `all` or a `status` naming it.

    Args:
        root: the checkout `here` means
        repo: OWNER/NAME, a comma list of names, here, or all (default: ls.repo of ~/.agent/config.json, else here)
        status: only tasks in these states
        all: DONE tasks too
    """
    from crew.core.task.ls_data import load_rows, repo_filter, select
    from crew.core.task.task_gc import ConfigError
    from crew.core.task.task_state import head
    from crew.core.task.vocabulary import TaskStatus

    tasks_dir = Path.home() / ".agent" / "tasks"
    if not tasks_dir.is_dir():  # "no tasks" must not be read from a store that is not there
        raise ToolError("unavailable", f"no tasks directory {tasks_dir}", "tasks", "run install.sh", 2)
    try:
        repos = repo_filter(repo or None, checkout_root(root))
        rows = select(load_rows(tasks_dir), repos, status)
    except ConfigError as error:
        raise ToolError("config", str(error), "scope", "fix ls.repo in ~/.agent/config.json or pass --repo", 2) from error
    rows = sorted((row for row in rows if all or status or head(row) != TaskStatus.DONE), key=lambda row: row.activity)
    return collection([TaskItem(row.uuid, row.status, row.slug, row.repo, row.activity, f"{row.done}/{row.done + row.open}") for row in rows], limit)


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
        field: the one fact to read (default: every one but the diff fields and mcp)
        remote: the remote to report (default: upstream, else origin)
        network: resolve default_branch over the network (gh, then git)
        files: narrow the diff fields to these paths
    """
    from crew.core.task.task_repo_facts import DEFAULT, FIELDS, Facts, NothingToReview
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
        kind: whose cap and ranking apply (builder, reviewer-<lens>, specwriter, ...)
        full: every guidance file whole, uncapped
    """
    from crew.core.task.task_guidance import collect, kinds, narrow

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


@dataclass
class Done:
    """What a write did, in one line (empty when it said nothing)."""

    said: str = ""


def task_transition(
    move: Literal["approve", "implement", "done", "block"], task_dir: Path, branch: str = "", root: str = "", pr_url: str = "", reason: str = ""
) -> Done:
    """One gated move of a task's state: approve (Gate 1), implement, done (a PR is open), or block (a PROGRESS line).

    Args:
        move: approve, implement, done or block
        branch: implement: the branch being implemented
        root: implement (required) and done: the implementation checkout (done's default: the task's recorded worktree)
        pr_url: done: the PR
        reason: block: what the task waits on
    """
    from crew.core.task.task_gates import mark_approved, mark_done, mark_implementing
    from crew.core.task.task_lock import blocked

    if move == "approve":
        return Done(mark_approved(task_dir))
    if move == "implement":
        return Done(mark_implementing(task_dir, branch, checkout_root(root)))
    if move == "done":
        return Done(mark_done(task_dir, pr_url, root=checkout_root(root) if root else None))
    return Done(blocked(task_dir, reason))


@dataclass
class Logged:
    """The PROGRESS entry written; a `stage_end` metric also carries its cost line."""

    logged: Literal["step", "metric"]
    cost: str = ""


def task_log(task_dir: Path, step: str = "", metric: list[str] | None = None) -> Logged:
    """Append one PROGRESS entry: a pipeline step ("IMPLEMENTING → REVIEW", never a status) or a metric.

    Args:
        step: a pipeline step; a status changes only through task-transition
        metric: EVENT [KEY=VALUE ...]: stage_start, stage_end, agent_end, review, commit, ...
    """
    from crew.core.task.task_cost import cost_line
    from crew.core.task.task_progress import append_metric, append_transition, fields, step_refusal

    if not task_dir.is_dir():
        raise ToolError("not_a_task", f"no task directory {task_dir}", "arguments", "pass the TASK_DIR from task-context", 2)
    if bool(step) == bool(metric):
        raise ToolError("usage", "give --step or --metric, one of them", "arguments", exit=2)
    if step:
        refused = step_refusal(step)
        if refused:
            raise ToolError("refused", f"refused: {refused}; nothing written", "step", "a status changes only through task-transition", 2)
        append_transition(task_dir, step)
        return Logged("step")
    words = metric or []
    try:
        append_metric(task_dir, " ".join(words))
    except ValueError as error:
        raise ToolError("usage", str(error), "metric", "see crew-tool.py task-log --help") from error
    return Logged("metric", cost_line(fields(words)) if words[0] == "stage_end" else "")


def task_prepare(
    stage: Literal["implement", "spec"],
    root: str,
    task_dir: str = "",
    where: Literal["", "worktree", "here"] = "",
    branch: str = "",
    slug: str = "",
    bug: bool = False,
    paths: list[str] | None = None,
    tasks: list[str] | None = None,
    questions: list[str] | None = None,
    modules: list[str] | None = None,
) -> Prepared:
    """A stage's setup in one call: the worker's checkout and dispatches (implement), or a new task and its explorer prompt (spec).

    Args:
        stage: implement or spec
        root: the checkout the spec is drafted in
        task_dir: implement: the task
        where: implement: worktree or here, where the worker runs
        branch: implement: default the spec's `branch:`
        slug: spec: lowercase, hyphens
        bug: spec: the bug template
        paths: spec: files the request names
        tasks: implement: only these open task ids (`T4.6`), as one batch whose report is final (default: every open task)
        questions: spec (required): the explorer's 3 to 6 research questions about existing code, written from the request
        modules: spec: the files or packages the request hints at (default: none)
    """
    from crew.core.task.task_prepare import prepare_implement
    from crew.core.task.task_prepare_spec import prepare_spec

    if stage == "spec" and not slug:
        raise ToolError("usage", "spec needs --slug", "arguments", exit=2)
    if stage == "implement" and not task_dir:
        raise ToolError("usage", "implement needs TASK_DIR", "arguments", exit=2)
    top = checkout_root(root)
    return prepare_spec(top, slug, questions or [], bug, paths, modules) if stage == "spec" else prepare_implement(top, Path(task_dir), where, branch, tasks)


@dataclass
class Locked:
    """The lock file, and whether it is there now."""

    lock: str
    held: bool


def task_lock(
    action: Literal["write", "remove"], tree: Path, task: str, task_dir: Path | None = None, harness: str = "", agent_id: str = "", session: str = ""
) -> Locked:
    """Write or remove the worker lock on a tree; another task's live lock refuses both.

    Args:
        action: write (at dispatch) or remove (the builder's last step)
        tree: the worker's checkout
        task: the task the worker runs
        task_dir: the dispatched task directory, to own its worker session record
        harness: the harness that supplied the builder identity
        agent_id: the dispatched builder identity
        session: the harness session identity when it does not supply an agent id
    """
    from crew.core.task.task_lock import LOCK_NAME, remove_lock, remove_session, write_lock, write_session

    if not tree.is_dir():
        raise ToolError("unavailable", f"no such directory: {tree}", "lock", exit=1)
    if action == "write":
        if task_dir is not None or harness or agent_id or session:
            if task_dir is None or not task_dir.is_dir():
                raise ToolError("not_a_task", f"no such task directory: {task_dir}", "task_dir", exit=2)
            if not (harness and (agent_id or session)):
                raise ToolError("usage", "worker session needs a harness and agent_id or session", "worker-session", exit=2)
        lock = write_lock(tree, task)
        if task_dir is not None:
            try:
                write_session(task_dir, task, harness, agent_id, session)
            except Exception:
                with suppress(Exception):
                    remove_lock(tree, task)
                raise
        return Locked(str(lock), True)
    remove_lock(tree, task)
    if task_dir is not None:
        remove_session(task_dir)
    return Locked(str(tree / LOCK_NAME), False)


def task_ship(
    title: str, body_file: Path, base: str, repo: str, task_dir: str = "", phase: bool = False, attribution: str = "", root: str = "", unreviewed: str = ""
) -> Shipped:
    """After the owner's go: commit (after the credential scan), merge the base once, push, open a draft PR, mark done.

    Args:
        title: the commit message and the PR title
        body_file: the PR description
        base: the base branch approved at Gate 2
        repo: the owner/repo the PR targets, approved at Gate 2
        task_dir: the task, shipped from its recorded worktree (default: none: ship the branch of `root`, no mark-done)
        phase: one PR of a program: record the PR, keep IMPLEMENTING
        attribution: the commit's trailer line
        root: with no task_dir: the checkout to ship; with one, refused unless it is the task's recorded worktree
        unreviewed: with no task_dir: the owner's reason to ship with no finished review of the branch; the PR body says so
    """
    from crew.core.task.task_ship import ship_task

    if phase and not task_dir:
        raise ToolError("usage", "--phase needs TASK_DIR", "arguments", exit=2)
    tree = checkout_root(root) if root else None
    return ship_task(Path(task_dir) if task_dir else None, title, body_file, base, repo, attribution, phase=phase, root=tree, unreviewed=unreviewed)
