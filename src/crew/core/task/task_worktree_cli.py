"""Worktree writes: a branch's worktree created or resolved (the `task-worktree` verb, `task-prepare implement`),
stale ones pruned.

An occupied target is refused naming its branch; a fetch that cannot reach the remote stops before
anything is created; an existing non-worktree target gets a `<name>-<short sha>` suffix. Stale
registrations are pruned (fetch skipped within the hour).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from crew.core.task.task_worktrees import listing, remove, worktrees
from crew.lib.cli import in_checkout
from crew.lib.errors import ToolError
from crew.lib.git import GitError, current_branch, fetch_remote, head_sha, is_ancestor, output, rev_parse, run_git, toplevel

FETCH_EVERY = 3600  # seconds: a resolve within the hour of the last fetch skips the round trip


def existing_worktree(branch: str, top: Path) -> str | None:
    """The path of the worktree already holding `branch`, or None when none does."""
    try:
        if current_branch(None) == branch:
            return str(top)
    except GitError:
        pass
    for path, held in worktrees():
        if held == branch:
            return str(path)
    return None


def target_path(branch: str, top: Path) -> tuple[Path | None, str]:
    """Where the new worktree goes, or None and why an occupied path is not reused."""
    target = top.parent / "worktrees" / f"{top.name}-{branch.replace('/', '-')}"
    if not target.is_dir():
        return target, ""
    collision = next((held for path, held in worktrees() if path.resolve() == target.resolve()), None)
    if collision:
        return None, f"{target} is already a worktree for branch '{collision}'; cannot reuse it for '{branch}'"
    return target.with_name(f"{target.name}-{head_sha(None, short=True)}"), ""


def has_branch(branch: str) -> bool:
    """Whether a local `branch` exists."""
    return run_git(None, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], check=False).returncode == 0


def add_command(branch: str, base: str | None, target: Path) -> list[str]:
    """The `worktree add` arguments, without the leading `git`: a new branch from `base`, else the local branch, else a
    local branch tracking `origin/<branch>` (a PR's head), so the worktree is on a branch a later call finds."""
    if base:
        return ["worktree", "add", "-b", branch, str(target), base]
    if has_branch(branch):
        return ["worktree", "add", str(target), branch]
    return ["worktree", "add", "--track", "-b", branch, str(target), f"origin/{branch}"]


def follow(branch: str, held_in: str | None) -> None:
    """Bring the local `branch` up to `origin/<branch>`: fast-forward one that is behind, refuse one that diverged."""
    local, remote = rev_parse(None, f"refs/heads/{branch}"), rev_parse(None, f"origin/{branch}")
    if is_ancestor(None, remote, local):
        return
    if not is_ancestor(None, local, remote):
        raise ToolError("refused", f"local {branch} ({local[:12]}) and origin/{branch} ({remote[:12]}) have diverged", "worktree", "reconcile the branch first")
    run_git(Path(held_in), ["merge", "--ff-only", "--quiet", f"origin/{branch}"]) if held_in else run_git(None, ["branch", "-f", branch, f"origin/{branch}"])


def create(branch: str, base: str | None, top: Path, fetched: bool = False) -> tuple[int, str]:
    """Add the worktree, fetching its base first unless `fetched`; `(exit code, path or error message)`.

    A base that is not `origin/<branch>` (a SHA, say) is used as given: it names a commit, not a
    remote ref, and asking the remote for it would fail a well-formed create.
    """
    target, refusal = target_path(branch, top)
    if target is None:
        return 1, refusal
    if not fetched and (not base or base.startswith("origin/")):
        try:
            fetch_remote(None, "origin", (base or branch).removeprefix("origin/"))
        except GitError as error:
            return 2, str(error)
    target.parent.mkdir(exist_ok=True, parents=True)
    created = run_git(None, add_command(branch, base, target), check=False)
    if created.returncode:
        return created.returncode, created.stderr.strip()
    return 0, str(target.resolve())


def prune_stale() -> list[str]:
    """Prune stale registrations, then remove the worktrees whose remote branch is gone; one line for each.

    A gone branch that was never merged keeps its local branch: its commits exist nowhere else.
    """
    run_git(None, ["worktree", "prune"], check=False)
    git_dir = Path(output(None, ["rev-parse", "--git-dir"]))
    entries = listing()
    fetch_head = git_dir / "FETCH_HEAD"
    if not fetch_head.exists() or time.time() - fetch_head.stat().st_mtime >= FETCH_EVERY:
        run_git(None, ["fetch", "--prune", "--quiet"], check=False)
    lines = []
    for entry in (entry for entry in entries if entry["gone"] and not entry["main"]):
        code, message = remove(Path(entry["path"]), entry["branch"] if entry["merged"] else None)
        kept = "" if entry["merged"] else f"; kept local branch {entry['branch']} (remote gone, not merged)"
        lines.append(message if code else f"pruned stale worktree {entry['path']} ({entry['branch']}){kept}")
    return lines


@dataclass
class Worktree:
    """A branch's worktree, and the stale worktrees pruned on the way."""

    path: str
    branch: str
    pruned: list[str]


def task_worktree(root: str, branch: str) -> Worktree:
    """The worktree holding `branch` (a PR's head) at `origin/<branch>`, created when none does; stale ones pruned.

    Args:
        root: the repository's checkout
        branch: the branch, as `pr-read` names the PR's head
    """
    try:
        with in_checkout(root):
            pruned = prune_stale()
            top = toplevel(None)
            found = existing_worktree(branch, top)
            try:
                fetch_remote(None, "origin", branch)
            except GitError:
                if not found:  # a worktree already there is still the answer without the network
                    raise
            else:
                if has_branch(branch):
                    follow(branch, found)
            code, path = (0, found) if found else create(branch, None, top, fetched=True)
    except GitError as error:
        raise ToolError("git", str(error), "worktree", "check the remote and the branch name", 2) from error
    if code:
        raise ToolError("git", path or f"worktree add exited {code}", "worktree", exit=code)
    return Worktree(path, branch, pruned)
