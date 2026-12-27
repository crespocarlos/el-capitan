"""Where a shell command worked: the worktrees it created, the folders it moved to or named, and whether it committed.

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
ASSIGNED = re.compile(r"(?:^|[\s;&(])([A-Za-z_]\w*)=[\"']?([^\s\"';&|)]+)")
VARIABLE = re.compile(r"\$\{?([A-Za-z_]\w*)\}?")
VALUED = frozenset({"-b", "-B", "--reason"})  # the options of `git worktree add` that take a value


def full(path: str, cwd: str) -> str:
    """`path` as an absolute path without links resolved; empty when a shell variable in it is unknown."""
    path = path.strip("\"'").replace("$HOME", "~", 1) if path.startswith("$HOME") else path.strip("\"'")
    if "$" in path or "`" in path:
        return ""
    return os.path.normpath(Path(cwd or "/") / Path(path).expanduser())


def created(words: list[str], cwd: str) -> Touch | None:
    """The worktree that `git worktree add <words>` creates; its branch is git's default, the folder's name, when the
    command names none."""
    branch, given, index = "", [], 0
    while index < len(words):
        if words[index] in VALUED:
            branch = words[index + 1] if words[index] != "--reason" and index + 1 < len(words) else branch
            index += 1
        elif not words[index].startswith("-") and ">" not in words[index]:
            given.append(words[index].strip("\"'"))
        index += 1
    path = full(given[0], cwd) if given else ""
    if not path or "$" in branch:
        return None
    started = given[1] if len(given) > 1 and "$" not in given[1] else ""
    detached = "--detach" in words
    return Touch(path, True, "" if detached else branch or started.removeprefix("origin/") or Path(path).name, cwd)


def of_command(command: str, cwd: str) -> tuple[Touch, ...]:
    """The places `command` worked in, the last one first in importance: it is where the next step most likely works."""
    values = dict(ASSIGNED.findall(command))
    command = VARIABLE.sub(lambda name: values.get(name[1], name[0]) if name[1] != "HOME" else name[0], command)
    made = [touch for words in WORKTREE_ADD.findall(command) if (touch := created(words.split(), cwd))]
    moved = [full(cd or git, cwd) for cd, git in MOVED.findall(command)]
    commits = bool(COMMITS.search(command))
    places = [path for path in moved or [full(path, cwd) for path in NAMED.findall(command)] if path]
    if commits and not places and not made:
        places = [cwd]
    return (*made, *(Touch(path, commits) for path in dict.fromkeys(places)))
