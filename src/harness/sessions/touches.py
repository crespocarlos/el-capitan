"""Where a shell command worked: the worktrees and branches it created, the folders it moved to or named, and whether it
committed.

A session often runs in one folder and works in another, so a session's own folder does not say which branch it is on.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from harness.sessions.log import Touch

WORKTREE_ADD = re.compile(r"\bworktree add\s+([^\n;&|]+)")
MOVED = re.compile(r"(?:^|[\s;&(])cd\s+[\"']?([^\s\"';&|)]+)|\bgit\s+-C\s+[\"']?([^\s\"';&|)]+)")
NAMED = re.compile(r"(?<![\w.:/~$-])(?:~|\$HOME)?(?:/[\w.@+-]+){2,}")
COMMITS = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?commit\b")
BRANCHED = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?(?:checkout|switch)\s+(?:-q\s+|--quiet\s+)*-[bBcC]\s+[\"']?([^\s\"';&|)]+)")
ASSIGNED = re.compile(r"(?:^|[\s;&(])([A-Za-z_]\w*)=[\"']?([^\s\"';&|)]+)")
VARIABLE = re.compile(r"\$\{?([A-Za-z_]\w*)\}?")
HOME = re.compile(r"^\$(?:HOME\b|\{HOME\})")
VALUED = frozenset({"-b", "-B", "--reason"})  # the options of `git worktree add` that take a value
# What git checks out without a branch: a remote's branch, a commit, a version tag, or an expression such as `HEAD~1`.
BARE = re.compile(r"(?:origin|upstream|refs)/.*|(?:[A-Z]+_)?HEAD|[0-9a-f]{7,40}|(?:v\d+|\d+\.\d+)\.\d+.*|.*(?:[~^:]|@\{).*")


def full(path: str, cwd: str) -> str:
    """`path` as an absolute path without links resolved; empty when a shell variable or a user in it is unknown."""
    path = os.path.expanduser(HOME.sub("~", path.strip("\"'")))  # noqa: PTH111 - Path.expanduser raises for an unknown user
    return "" if path.startswith("~") or "$" in path or "`" in path else os.path.normpath(Path(cwd or "/") / path)


def created(words: list[str], cwd: str) -> Touch | None:
    """The worktree that `git worktree add <words>` creates; its branch is git's default, the folder's name, when the
    command names none, and empty for a bare commit."""
    branch, given, index = "", [], 0
    while index < len(words):
        if words[index] in VALUED:
            branch = words[index + 1].strip("\"'") if words[index] != "--reason" and index + 1 < len(words) else branch
            index += 1
        elif not words[index].startswith("-") and ">" not in words[index]:
            given.append(words[index].strip("\"'"))
        index += 1
    path = full(given[0], cwd) if given else ""
    if not path or "$" in branch:
        return None
    started = given[1] if len(given) > 1 else ""
    if not branch and "--detach" not in words and "-d" not in words and "$" not in started and not BARE.fullmatch(started):
        branch = started or Path(path).name
    return Touch(path, True, branch, cwd)


def of_command(command: str, cwd: str) -> tuple[Touch, ...]:
    """The places `command` worked in. A commit or a new branch happens where the command moved to, else in `cwd`."""
    values = dict(ASSIGNED.findall(command))
    command = VARIABLE.sub(lambda name: values.get(name[1], name[0]) if name[1] != "HOME" else name[0], command)
    made = [touch for words in WORKTREE_ADD.findall(command) if (touch := created(words.split(), cwd))]
    moved = list(dict.fromkeys(path for cd, git in MOVED.findall(command) if (path := full(cd or git, cwd))))
    named = [] if moved else list(dict.fromkeys(path for name in NAMED.findall(command) if (path := full(name, cwd))))
    branch = next((name for name in reversed(BRANCHED.findall(command)) if "$" not in name), "")
    changes = bool(branch or COMMITS.search(command))
    if changes and not moved and not made:
        return (*(Touch(path) for path in named), Touch(cwd, True, branch))
    last = len(moved) - 1
    return (*made, *(Touch(path, changes, branch if index == last else "") for index, path in enumerate(moved)), *(Touch(path) for path in named))
