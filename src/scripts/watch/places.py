"""Which repository and branch a path belonged to at a given time, from git and from what the sessions' commands named."""

from __future__ import annotations

import os
import re
from bisect import insort
from dataclasses import dataclass, field
from pathlib import Path

from harness.sessions.log import Touch
from harness.sessions.touches import BARE
from lib import git

INSIDE = re.compile(r"^(.*?)/\.claude/worktrees/([^/]+)")  # a worktree Claude Code keeps inside the main checkout
AGENTS = re.compile(r"/\.claude/worktrees/agent-[0-9a-f]+$")  # one made for a single subagent: no task of its own
DEFAULTS = frozenset({"main", "master"})

Made = tuple[float, str, str]  # when a command created a worktree, its branch, and the checkout it was created from


@dataclass
class Places:
    """Paths and branches, asked of git once per folder; make a new one to see later branch switches (`renewed`)."""

    home: str
    made: dict[str, list[Made]] = field(default_factory=dict)  # per path, oldest first: a removed one's path may be used again
    roots: dict[str, str] = field(default_factory=dict)
    mains: dict[str, str] = field(default_factory=dict)
    moves: dict[str, list[tuple[float, str, str]]] = field(default_factory=dict)
    now: dict[str, str] = field(default_factory=dict)
    defaults: dict[str, frozenset[str]] = field(default_factory=dict)
    remotes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    branches: dict[str, frozenset[str]] = field(default_factory=dict)

    def renewed(self) -> Places:
        return Places(self.home, self.made)

    def deleted(self, repo: str, branch: str) -> bool:
        """Whether git says that `branch` is gone; not when it cannot say."""
        if repo not in self.branches:
            try:
                self.branches[repo] = frozenset(git.local_branches(Path(repo)))
            except git.GitError:
                self.branches[repo] = frozenset()
        return bool(self.branches[repo]) and branch not in self.branches[repo]

    def learn(self, touch: Touch, at: float) -> None:
        if touch.base and (found := (at, touch.branch, touch.base)) not in (known := self.made.setdefault(touch.path, [])):
            insort(known, found)

    def root(self, path: str) -> str:
        """The checkout `path` lies in, also when that worktree has been removed since; empty outside any."""
        if path not in self.roots:
            self.roots[path] = self.find(path)
        return self.roots[path]

    def find(self, path: str) -> str:
        if "/.git/" in path or not path.startswith("/"):
            return ""
        if (inside := INSIDE.match(path)) and "$" not in inside[2]:
            return inside[0]
        while path not in ("/", self.home, ""):
            if path in self.made or os.path.lexists(f"{path}/.git"):
                return path
            path = str(Path(path).parent)
        return ""

    def main(self, root: str) -> str:
        """The checkout `root` was created from, or `root` itself when it is no linked worktree."""
        if root not in self.mains:
            self.mains[root] = self.find_main(root)
        return self.mains[root]

    def find_main(self, root: str) -> str:
        if inside := INSIDE.match(root):
            return inside[1]
        if Path(root).is_dir():
            try:
                return str(git.main_checkout(Path(root)))
            except git.GitError:
                return root
        base = self.root(self.made[root][-1][2]) if root in self.made else ""
        return self.main(base) if base and base != root else root

    def linked(self, root: str) -> bool:
        return self.main(root) != root

    def for_one_agent(self, root: str) -> bool:
        return bool(AGENTS.search(root))

    def branch(self, root: str, at: float) -> str:
        """The branch `root` was on at `at` (now when 0); empty when nothing says, or it was on no branch."""
        found = self.checked_out(root, at)
        return "" if BARE.fullmatch(found) or found.startswith(self.remote_names(root)) else found

    def checked_out(self, root: str, at: float) -> str:
        made, there = self.made.get(root, []), Path(root).is_dir()
        before = [entry for entry in made if not at or entry[0] <= at]
        # Git knows only the checkout that is there now, not one removed before the same path was used again.
        if made and (not there or (before and before[-1] != made[-1])):
            return (before[-1] if before else made[0])[1]
        return self.on_disk(root, at) if there else ""

    def remote_names(self, root: str) -> tuple[str, ...]:
        """What the name of a remote's branch starts with; checking one out leaves no branch."""
        repo = self.main(root)
        if repo not in self.remotes:
            try:
                self.remotes[repo] = tuple(f"{name}/" for name in git.remotes(Path(repo))) if Path(repo).is_dir() else ()
            except git.GitError:
                self.remotes[repo] = ()
        return self.remotes[repo]

    def on_disk(self, root: str, at: float) -> str:
        if root not in self.moves:
            self.moves[root] = git.switches(Path(root))
            try:
                self.now[root] = git.current_branch(Path(root))
            except git.GitError:
                self.now[root] = ""
        moves, last = self.moves[root], ""
        for when, came, went in moves if at else []:
            if when > at:
                return last or came
            last = went
        return self.now[root]

    def default(self, repo: str, branch: str) -> bool:
        """Whether `branch` is the repository's main line, which many tasks share."""
        if repo not in self.defaults:
            names = [git.symref_default(Path(repo), remote) for remote in ("upstream", "origin")] if Path(repo).is_dir() else []
            self.defaults[repo] = DEFAULTS | {name for name in names if name}
        return branch in self.defaults[repo]
