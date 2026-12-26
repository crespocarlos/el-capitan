"""The git and gh commands inside a segment, the way the shell guard's rules read them (`hook_git`, `hook_gh`, `hook_path`,
`hook_repo` in `hooks/lib/hook.sh`, which `commit-format` and `credentials` still use until they move too)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from harness.runtime.guard.segments import Segment
from lib.git import run_git

GIT_VALUED = ("-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix")
GH_VALUED = ("-R", "--repo", "--hostname", "--jq", "--json", "--template", "--config", "--cache", "--timeout", "--color")
GIT_TIMEOUT = 15


@dataclass
class Git:
    """`sub` is the subcommand after every global option, `args` its arguments, `tree` the segment's directory with each `-C`."""

    sub: str
    args: list[str]
    tree: str


@dataclass
class Gh:
    """`cmd` and `sub` are the first two words that are not options, `args` the words after the subcommand."""

    cmd: str
    sub: str
    args: list[str] = field(default_factory=list)


def resolve(word: str, base: str, env: Mapping[str, str]) -> str:
    """An absolute path for `word` relative to `base`; `~` is the hook's HOME."""
    home = env.get("HOME", "")
    if word == "~":
        return home or "/"
    if word.startswith("~/"):
        return f"{home}/{word[2:]}"
    return word if word.startswith("/") else f"{base}/{word}"


def tool_index(segment: Segment, name: str) -> int | None:
    """The first word whose basename is `name` and that is the command itself or an unquoted word, so a runner in front
    (`timeout 10 git`, `xargs git`, `find -exec git`) hides nothing and a quoted argument of another command stays data."""
    for i, word in enumerate(segment.words):
        if word.rsplit("/", 1)[-1] == name and (i == 0 or segment.quoted[i : i + 1] == "0"):
            return i
    return None


def git_of(segment: Segment, env: Mapping[str, str]) -> Git | None:
    """The git command of the segment, None when it runs none or git has no subcommand."""
    start = tool_index(segment, "git")
    if start is None:
        return None
    words, tree, i = segment.words, segment.dir, start + 1
    while i < len(words):
        word = words[i]
        if word == "-C":
            i += 1
            tree = resolve((words[i] if i < len(words) else "") or ".", tree, env)
        elif word in GIT_VALUED:
            i += 1
        elif not word.startswith("-"):
            break
        i += 1
    if i >= len(words):
        return None
    return Git(words[i], words[i + 1 :], tree)


def gh_of(segment: Segment) -> Gh | None:
    """The gh command of the segment, None unless it names a command and a subcommand."""
    start = tool_index(segment, "gh")
    if start is None:
        return None
    words, i, found = segment.words, start + 1, Gh("", "")
    while i < len(words) and not found.sub:
        word = words[i]
        if word in GH_VALUED:
            i += 1
        elif not word.startswith("-"):
            if not found.cmd:
                found.cmd = word
            else:
                found.sub, found.args = word, words[i + 1 :]
        i += 1
    return found if found.cmd and found.sub else None


def has_arg(git: Git, pattern: str) -> bool:
    """Whether an argument before `--` matches the extended regex `pattern` in full."""
    for word in git.args:
        if word == "--":
            return False
        if re.fullmatch(pattern, word, re.DOTALL):
            return True
    return False


def succeeds(directory: str, arguments: list[str]) -> bool:
    """Whether git run in `directory` exits 0; git missing counts as no. The hook's own environment is git's."""
    try:
        return run_git(Path(directory), arguments, check=False, timeout=GIT_TIMEOUT).returncode == 0
    except OSError:
        return False


def repo_of(directory: str, cwd: str) -> str:
    """`directory` when it is a git repository, else the hook's cwd when that is one, else empty."""
    return next((where for where in (directory, cwd) if succeeds(where, ["rev-parse", "--git-dir"])), "")


def has_remote(repo: str, name: str) -> bool:
    return succeeds(repo, ["remote", "get-url", name])
