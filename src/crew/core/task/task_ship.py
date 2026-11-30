"""`crew-tool.py task-ship`: stage, commit, merge the base, re-run the spec's tests, push, open a draft PR, mark done.

It runs in the task's recorded worktree against the approved `--base` and `--repo` and never asks; `--phase` (one
PR of a program) records the PR and keeps IMPLEMENTING, `--no-task` ships the current checkout. A refusal exits 2
before `stage`. Each finished step appends `SHIP: <branch> <step> <value>` to PROGRESS.md; a re-run on that branch
resumes at the first step missing or failing its re-check. A stop exits 1. It never amends or force-pushes.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from crew.core.task.api import Shipped
from crew.core.task.spec_meta import SpecMetaError, spec_meta
from crew.core.task.task_gates import mark_done
from crew.core.task.task_lock import worker_tree
from crew.core.task.task_next import OPENED, Facts, answer, task_answer
from crew.core.task.task_progress import GITHUB_PR_URL, append_entry, append_pr, read_entries
from crew.core.task.task_prs import branch_urls, gh_read, pr_state
from crew.core.task.task_ship_checks import destination, index_refusals, leaks, refusal, ship_checkout, untracked, untracked_refusals
from crew.core.task.task_state import TaskState, head, load, name
from crew.core.task.vocabulary import TaskStatus
from crew.lib.cli import ToolError
from crew.lib.git import (
    SLOW_TIMEOUT,
    GitError,
    conflicted_paths,
    current_branch,
    dirty_files,
    head_sha,
    is_ancestor,
    output,
    rev_parse,
    run_git,
    staged_paths,
    unstaged_paths,
)
from crew.lib.github import fetch_remote, gh

STEPS = ("stage", "commit", "merge", "test", "push", "pr", "done")
COMMAND_LIMIT = 600.0  # seconds for one `tests` command
TOTAL_LIMIT = 1200.0  # seconds for all of them
ATTRIBUTION = "Co-Authored-By: Claude <noreply@anthropic.com>"
PUSH_TIMEOUT = 120
PR_TIMEOUT = 60.0


class Stop(Exception):
    """A step cannot finish; the message says what to fix before a re-run."""


@dataclass(frozen=True)
class Commit:
    """What `stage`, `commit` and `push` read, and all they read (`review_close` builds one too)."""

    tree: Path
    branch: str
    remote: str  # the remote a push publishes the branch to
    title: str
    attribution: str  # the commit's trailer line
    rerun: str = "re-run ship"  # what a stop's message asks for once its cause is fixed


@dataclass
class Ship:
    """What every step reads: the task (None with `--no-task`), the commit, where the PR goes, the recorded steps."""

    task: TaskState | None
    git: Commit
    base_remote: str  # the remote the base is merged from: the one whose repository is `--repo`
    base: str
    target: str  # owner/repo of the PR
    owner: str  # the owner of the PR's head repository
    body_file: Path
    phase: bool = False  # one PR of a program: the PR is recorded and the task stays IMPLEMENTING
    recorded: dict[str, str] = field(default_factory=dict)

    @property
    def tree(self) -> Path:
        return self.git.tree

    @property
    def branch(self) -> str:
        return self.git.branch

    @property
    def head_ref(self) -> str:
        """The branch, or `owner:branch` when the head lives in a fork of the target."""
        same = self.target.split("/")[0].lower() == self.owner.lower()
        return self.branch if same else f"{self.owner}:{self.branch}"


def merging(tree: Path) -> bool:
    """True while a merge waits for its commit."""
    return run_git(tree, ["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], check=False).returncode == 0


def stage(git: Commit) -> str:
    conflicts = conflicted_paths(git.tree)
    if conflicts:
        raise Stop(f"unresolved conflicts in: {', '.join(conflicts)}; resolve them and {git.rerun} (it commits the resolution), or run `git merge --abort`")
    new = untracked(git.tree)
    refused = untracked_refusals(git.tree, new)
    if refused:
        raise Stop(f"untracked files not staged: {', '.join(refused)}; delete them, add them to .gitignore, or commit them yourself, then {git.rerun}")
    output(git.tree, ["add", "--update"])
    if new:
        output(git.tree, ["add", "--", *new])
    refused = index_refusals(git.tree)
    if refused:
        raise Stop(f"staged files refused: {', '.join(refused)}; unstage them (`git restore --staged <file>`), then {git.rerun}")
    return ""


def stage_holds(ship: Ship, _: str) -> bool:
    return not unstaged_paths(ship.tree) and not untracked(ship.tree) and not conflicted_paths(ship.tree)


def commit(git: Commit) -> str:
    if staged_paths(git.tree) or merging(git.tree):
        leaked = leaks(git.tree)
        if leaked:
            raise Stop(
                f"staged changes in {', '.join(leaked)} contain a credential-like token or private key; remove it (rotate it if it was real), then {git.rerun}"
            )
        result = run_git(git.tree, ["commit", "--quiet", "-m", git.title, "-m", git.attribution], check=False, timeout=SLOW_TIMEOUT)
        if result.returncode:
            raise Stop(f"git commit failed: {(result.stderr or result.stdout).strip()}")
    return head_sha(git.tree)


def commit_holds(ship: Ship, value: str) -> bool:
    return bool(value) and is_ancestor(ship.tree, value, "HEAD") and not staged_paths(ship.tree) and not merging(ship.tree)


def merge(ship: Ship) -> str:
    fetch_remote(ship.tree, ship.base_remote, ship.base)
    upstream = f"{ship.base_remote}/{ship.base}"
    result = run_git(ship.tree, ["merge", "--no-edit", upstream], check=False, timeout=SLOW_TIMEOUT)
    if result.returncode:
        conflicts = conflicted_paths(ship.tree)
        if conflicts:
            raise Stop(
                f"merging {upstream} conflicts in: {', '.join(conflicts)}; resolve them and {ship.git.rerun} (it commits the resolution), or run `git merge --abort`"
            )
        raise Stop(f"git merge {upstream} failed: {(result.stderr or result.stdout).strip()}")
    return head_sha(ship.tree)


def merge_holds(ship: Ship, _: str) -> bool:
    """True when the freshly fetched base is already in HEAD."""
    try:
        fetch_remote(ship.tree, ship.base_remote, ship.base)
        return is_ancestor(ship.tree, f"{ship.base_remote}/{ship.base}", "HEAD")
    except GitError:
        return False


def run_command(command: str, tree: Path, limit: float, log: Path) -> int | None:
    """The command's exit code, or None when it ran past `limit`. Its process group is killed on every exit path, so
    nothing it started outlives it; it runs without the `CLAUDE*` session variables."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("CLAUDE")}
    with log.open("w", encoding="utf-8") as sink:
        process = subprocess.Popen(
            ["bash", "-c", command], cwd=tree, env=environment, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT, start_new_session=True
        )
        try:
            return process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            return None
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass  # the group already ended
            process.wait()


def test(ship: Ship) -> str:
    if ship.task is None:
        return head_sha(ship.tree)
    try:
        commands = spec_meta((ship.task.task / "SPEC.md").read_text(encoding="utf-8")).test_commands
    except SpecMetaError as error:
        raise Stop(f"SPEC.md's frontmatter: {error}") from error
    logs = ship.task.task / "artifacts" / "ship"
    logs.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + TOTAL_LIMIT
    for number, command in enumerate(commands, 1):
        remaining, log = deadline - time.monotonic(), logs / f"test-{number}.log"
        if remaining <= 0:
            raise Stop(f"the {TOTAL_LIMIT:g} s limit for all tests ran out before `{command}`")
        limit = min(COMMAND_LIMIT, remaining)
        print(f"ship: running `{command}` (log: {log})", file=sys.stderr)
        code = run_command(command, ship.tree, limit, log)
        if code is None:
            raise Stop(f"`{command}` ran past {limit:.2g} s and was stopped (log: {log}); fix it in a new commit")
        if code:
            raise Stop(f"`{command}` failed with exit {code} (log: {log}); fix it in a new commit, then re-run ship")
    changed = dirty_files(ship.tree)
    if changed:
        raise Stop(
            f"tests changed files: {', '.join(line[3:] for line in changed)}; remove them or add them to .gitignore before re-running ship, which would otherwise commit them"
        )
    return head_sha(ship.tree)


def test_holds(ship: Ship, value: str) -> bool:
    return value == head_sha(ship.tree)


def push(git: Commit) -> str:
    result = run_git(git.tree, ["push", "--quiet", "-u", git.remote, f"HEAD:refs/heads/{git.branch}"], check=False, timeout=PUSH_TIMEOUT)
    if result.returncode:
        raise Stop(f"git push failed (never forced): {(result.stderr or result.stdout).strip()}")
    return head_sha(git.tree)


def push_holds(ship: Ship, _: str) -> bool:
    try:
        return rev_parse(ship.tree, f"refs/remotes/{ship.git.remote}/{ship.branch}") == head_sha(ship.tree)
    except GitError:
        return False


def open_pr(ship: Ship) -> str:
    """The open PR of this head (owner and branch) when there is one, else a new draft PR."""
    existing = branch_urls(gh_read, ship.target, ship.branch, ship.owner, PR_TIMEOUT, state="open") or []
    if existing:
        print(f"ship: a PR is already open: {existing[0]}", file=sys.stderr)
        return existing[0]
    created = gh(
        "pr",
        "create",
        "--draft",
        "--title",
        ship.git.title,
        "--body-file",
        str(ship.body_file),
        "--base",
        ship.base,
        "--repo",
        ship.target,
        "--head",
        ship.head_ref,
        cwd=None,
        timeout=PR_TIMEOUT,
    )
    found = GITHUB_PR_URL.search(created.stdout)
    if created.returncode or not found:
        raise Stop(f"gh pr create failed: {(created.stderr or created.stdout).strip() or 'no PR URL printed'}")
    print(f"ship: opened {found.group(0)}", file=sys.stderr)
    return found.group(0)


def pr_holds(_: Ship, value: str) -> bool:
    """True only while the recorded PR is open: a closed or merged one is opened again."""
    return bool(value) and pr_state(value, PR_TIMEOUT) == "OPEN"


def done(ship: Ship) -> str:
    url = ship.recorded.get("pr", "")
    if ship.task is not None:
        try:
            mark_done(ship.task.task, url, root=ship.tree)
        except ToolError as error:
            raise Stop(f"the PR is open ({url}) but mark-done refused it: {error}; fix that and re-run ship") from error
    return ""


def done_holds(ship: Ship, _: str) -> bool:
    return ship.task is not None and head(load(ship.task.task)) == TaskStatus.DONE


STEP_RUNS: dict[str, Callable[[Ship], str]] = {
    "stage": lambda ship: stage(ship.git),
    "commit": lambda ship: commit(ship.git),
    "merge": merge,
    "test": test,
    "push": lambda ship: push(ship.git),
    "pr": open_pr,
    "done": done,
}
STEP_HOLDS: dict[str, Callable[[Ship, str], bool]] = {
    "stage": stage_holds,
    "commit": commit_holds,
    "merge": merge_holds,
    "test": test_holds,
    "push": push_holds,
    "pr": pr_holds,
    "done": done_holds,
}


def recorded_steps(task: Path, branch: str) -> dict[str, str]:
    """Each step's last recorded value on `branch` from the `SHIP:` entries of PROGRESS.md, so one phase's steps
    never stand for the next phase's on a new branch."""
    found = {}
    for entry in read_entries(task):
        match entry.body.strip().split(" ", 2):
            case [on, step, *value] if entry.kind == "SHIP" and on == branch:
                found[step] = "".join(value).strip()
    return found


def prepare(
    task_dir: Path | None, title: str, body_file: Path, base: str, repo: str, attribution: str, phase: bool = False, root: Path | None = None
) -> Ship | str:
    """The ship context, or why it cannot start (exit 2)."""
    try:
        found = ship_checkout(task_dir, root)
        if isinstance(found, str):
            return found
        task, tree = found
        worker_tree(tree, task.task.name if task is not None else "")
        if phase and (task is None or head(task) != TaskStatus.IMPLEMENTING):
            return "--phase needs an IMPLEMENTING task" + (f"; {name(task)} is {head(task)}" if task else "")
        branch = current_branch(tree)
        if branch == base:
            return f"{tree} is on the base branch {base}; ship a feature branch"
        if not title.strip() or not body_file.is_file():
            return "--title must be non-empty and --body-file must name a file"
        where = destination(task, tree, base, repo)
        if isinstance(where, str):
            return where
        refused = refusal(task, tree, phase) if task is not None else ""
        if refused:
            return refused
    except GitError as error:
        return str(error)
    recorded = recorded_steps(task.task, branch) if task is not None else {}
    git = Commit(tree=tree, branch=branch, remote="origin", title=title.strip(), attribution=attribution.strip() or ATTRIBUTION)
    return Ship(task, git, base_remote=where[0], base=base, target=repo, owner=where[1], body_file=body_file.resolve(), phase=phase, recorded=recorded)


def ship_task(
    task_dir: Path | None, title: str, body_file: Path, base: str, repo: str, attribution: str = "", phase: bool = False, root: Path | None = None
) -> Shipped:
    """Run the steps from the first that is missing or fails its re-check; refused (exit 2) when it cannot start, exit 1 at a stop."""
    ship = prepare(task_dir, title, body_file, base, repo, attribution, phase, root)
    if isinstance(ship, str):
        raise ToolError("refused", f"{ship}; nothing done", "start", exit=2)
    resumed, steps = False, []
    for step in STEPS if ship.task is not None and not phase else STEPS[:-1]:
        try:
            if not resumed and step in ship.recorded and STEP_HOLDS[step](ship, ship.recorded[step]):
                steps.append(f"{step} already done")
                continue
            resumed = True
            print(f"ship: {step}", file=sys.stderr)
            value = STEP_RUNS[step](ship)
        except (Stop, GitError, OSError, ValueError, subprocess.SubprocessError) as error:
            raise ToolError("failed", f"ship stopped at {step}: {error}", step, "fix it, then re-run ship: it resumes here") from error
        if ship.task is not None:
            append_entry(ship.task.task, "SHIP", f"{ship.branch} {step} {value}".strip())
            if step == "pr" and phase and append_pr(ship.task.task, value):
                steps.append(f"recorded PR: {value} (the task stays IMPLEMENTING)")
        ship.recorded[step] = value
        steps.append(step)
    shipped = Shipped(name(ship.task) if ship.task is not None else ship.branch, ship.recorded.get("pr", ""), steps)
    try:  # the PR is open: a failed lookup is a warning, never a failed ship
        shipped.next = task_answer(ship.task.task, ship.tree).next if ship.task is not None else answer(OPENED, Facts(None, ship.tree))
    except (OSError, ValueError, ToolError) as error:
        shipped.warning = f"no next step: {error}"
    return shipped
