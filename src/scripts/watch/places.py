"""Which repository and branch a path belonged to at a given time, from git and from what the sessions' commands named."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from harness.sessions.log import Touch
from lib import git

INSIDE = re.compile(r"^(.*?)/\.claude/worktrees/([^/]+)")  # a worktree Claude Code keeps inside the main checkout
AGENTS = re.compile(r"/\.claude/worktrees/agent-[0-9a-f]+$")  # one made for a single subagent: no task of its own
COMMIT = re.compile(r"[0-9a-f]{7,40}")
DEFAULTS = frozenset({"main", "master"})


@dataclass
class Places:
    """Paths and branches, asked of git once per folder; make a new one to see later branch switches (`renewed`)."""

    home: str
    made: dict[str, tuple[str, str]] = field(default_factory=dict)  # a worktree a command created: its branch and its base
    roots: dict[str, str] = field(default_factory=dict)
    mains: dict[str, str] = field(default_factory=dict)
    moves: dict[str, list[tuple[float, str, str]]] = field(default_factory=dict)
    now: dict[str, str] = field(default_factory=dict)
    defaults: dict[str, frozenset[str]] = field(default_factory=dict)

    def renewed(self) -> Places:
        return Places(self.home, self.made)

    def learn(self, touch: Touch) -> None:
        if touch.base and touch.branch:
            self.made[touch.path] = (touch.branch, touch.base)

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
        base = self.root(self.made[root][1]) if root in self.made else ""
        return self.main(base) if base and base != root else root

    def linked(self, root: str) -> bool:
        return self.main(root) != root

    def for_one_agent(self, root: str) -> bool:
        return bool(AGENTS.search(root))

    def branch(self, root: str, at: float) -> str:
        """The branch `root` was on at `at` (now when 0); empty when nothing says, or it was on a bare commit."""
        found = self.on_disk(root, at) if Path(root).is_dir() else self.made.get(root, ("", ""))[0]
        return "" if COMMIT.fullmatch(found) else found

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
