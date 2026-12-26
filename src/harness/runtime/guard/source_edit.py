"""The `source-edit` rule of the shell guard: a shell command that rewrites a file its checkout tracks (`rule_source_edit`
of the former `guard/shell.sh`, kept verdict for verdict).

A `>`/`>>` redirect, `tee`, `sed -i` or `perl -i` onto a tracked file, or a `python -c`, `node -e`, `perl -e` snippet or
heredoc that writes one. A Python snippet is parsed, never run (`write_targets`), so only a write's target counts; Node,
Perl and a Python snippet that does not parse count any quoted literal. A scratch or new file passes.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.guard.parse import Parsed
from harness.runtime.guard.segments import Segment
from harness.runtime.guard.write_targets import TooManyWords, write_targets
from lib.git import GitTimeout, run_git

SPACE = "[ \t\n\r\f\v]"  # grep's [[:space:]], in the C locale
QUOTE = "[\"']"
WRITE = re.compile(
    rf"write_(text|bytes){SPACE}*\(|os\.(replace|rename){SPACE}*\(|shutil\.(copy|move)"
    rf"|(writeFile|appendFile|copyFile|rename)(Sync)?{SPACE}*\(|createWriteStream"
)
PY_WRITE = re.compile(rf"subprocess|os\.(open|write|system|popen){SPACE}*\(|fileinput|(exec|eval|getattr|__import__){SPACE}*\(")
OPEN = re.compile(rf"open{SPACE}*\(")
OPEN_MODE = re.compile(rf"{QUOTE}([wax+]+b?|r\+b?){QUOTE}")
OPEN_REDIRECT = re.compile(rf"{QUOTE}{SPACE}*\+?>")
IN_PLACE = re.compile(r"^(-[nEprsuzlaw]*i|--in-place)")
QUOTED = re.compile(r"\"[^\"]+\"|'[^']+'")
SNIPPET_OPTIONS = ("-c", "-e", "-E", "-p", "--eval", "--print", "-[A-Za-z]*[ce]")
TOO_MANY = "Shell rewrite blocked: a Python snippet string holds too many words to check for a tracked file. Use the Edit or Write tool, or a shorter string."
TAB_REMEDY = "A command string naming a tracked file counts as a write; to read it, pass a list argv such as subprocess.run(['wc','-l','<path>'])."


class Tracked(Exception):
    """A tracked file: the rule's objection."""


def writes(snippet: str, python: bool) -> bool:
    """Whether a line of the snippet matches one of the write patterns (grep -E, line by line). The two patterns with a
    `.*` or `[^;]*` between their halves are read as 'the first `open(` and then a mode', so a long line stays linear."""
    for line in snippet.split("\n"):
        if WRITE.search(line) or (python and PY_WRITE.search(line)):
            return True
        if (opened := OPEN.search(line)) and OPEN_MODE.search(line, opened.end()):
            return True
        for chunk in line.split(";"):  # `open[^;]*` stays inside one `;`-free stretch
            if (at := chunk.find("open")) >= 0 and OPEN_REDIRECT.search(chunk, at + 4):
                return True
    return False


def operands(words: list[str], valued: str = "") -> list[str]:
    """Every operand of the segment: its words after the command, options left out; `--` ends the options, and each option
    named in `valued` (a `|`-separated list, matched as a substring like the shell's `case`) takes the next word as its value."""
    found, only, j, listed = [], False, 1, f"|{valued}|"
    while j < len(words):
        word = words[j]
        if not only and word == "--":
            only = True
        elif not only and len(word) > 1 and word[0] == "-":
            j += f"|{word}|" in listed
        elif word:
            found.append(word)
        j += 1
    return found


def physical(directory: str) -> str | None:
    """Where `cd <directory> && pwd -P` ends: bash resolves `..` against the name first and falls back to the real path."""
    for path in (posixpath.normpath(directory), directory):
        if os.path.isdir(path) and os.access(path, os.X_OK):  # noqa: PTH112 # `cd`: the name as written, trailing `/` and all
            return os.path.realpath(path)
    return None


def locate(path: str, directory: str, env: Mapping[str, str]) -> str:
    """An absolute path for `path` relative to `directory`; `~` is the hook's HOME."""
    if path == "~":
        return env.get("HOME") or "/"
    if path.startswith("~/"):
        return env.get("HOME", "") + "/" + path[2:]
    return path if path.startswith("/") else directory + "/" + path


def guarded(path: str, directory: str, env: Mapping[str, str], remedy: str = "") -> None:
    """Raise Tracked when `path`, resolved against `directory`, is an existing tracked file of its checkout."""
    located = locate(path, directory, env)
    if not os.path.isfile(located):  # noqa: PTH113 # `[ -f ]`: Path drops a trailing `/` or `/.`, which makes a file's path no file's
        return
    parent = physical(located.rsplit("/", 1)[0] + "/")
    if parent is None:
        return
    try:
        listed = run_git(Path(parent), ["--literal-pathspecs", "ls-files", "--error-unmatch", "--", located.rsplit("/", 1)[1]], check=False)
    except GitTimeout:  # bash's hung git ended in the hook's timeout, which denies
        raise Tracked("Blocked: the source-edit check could not read the git index (timed out), so this command was not checked.") from None
    except OSError:  # no git: bash ran the same command and read its failure as not tracked
        return
    if listed.returncode == 0:
        suffix = f" {remedy}" if remedy else ""
        raise Tracked(f"Shell rewrite blocked: '{path}' is a tracked file. Use the Edit or Write tool; shell writes are for scratch and new files.{suffix}")


def quoted_literals(snippet: str) -> list[str]:
    """Every quoted literal of the snippet, quotes cut off, line by line."""
    return [found[1:-1] for line in snippet.split("\n") for found in QUOTED.findall(line)]


def candidates_of(segment: Segment, snippet: str) -> list[str]:
    """What a snippet may write to: a Python snippet's parsed targets, else (or when it does not parse) its quoted literals."""
    if segment.words[0].rsplit("/", 1)[-1].startswith("python"):
        found = write_targets(snippet + "\n")
        if found is not None:
            return "\n".join(found).replace("\0", "").rstrip("\n").split("\n")
    return quoted_literals(snippet)


def segment_edit(segment: Segment, env: Mapping[str, str]) -> None:
    words, command = segment.words, segment.words[0].rsplit("/", 1)[-1]
    targets: list[str] = []
    if command == "tee":
        targets = operands(words)
    elif command in ("sed", "perl") and any(IN_PLACE.match(word) for word in words[1:]):
        targets = operands(words, "-e|-f|--expression|--file")
    for word in targets:
        guarded(word, segment.dir, env)
    if not (command in ("python", "node", "nodejs", "perl") or fnmatch.fnmatchcase(command, "python[0-9]*")):
        return
    snippet = segment.body
    for j, word in enumerate(words[1:], 1):
        if word in SNIPPET_OPTIONS[:-1] or fnmatch.fnmatchcase(word, SNIPPET_OPTIONS[-1]):
            snippet += "\n" + (words[j + 1] if j + 1 < len(words) else "")
    if not snippet or not writes(snippet, command.startswith("python")):
        return
    try:
        found = candidates_of(segment, snippet)
    except TooManyWords:
        raise Tracked(TOO_MANY) from None
    for candidate in found:
        remedy = ""
        if candidate.startswith("\t"):  # a word inside a command or code string (`write_targets`)
            candidate, remedy = candidate[1:], TAB_REMEDY
        candidate = candidate.lstrip("+<> ")
        if candidate:
            guarded(candidate, segment.dir, env, remedy)


def source_edit(command: str, parsed: Parsed, env: Mapping[str, str], hooks: Path) -> str:
    """The objection to a command that rewrites a tracked file, else ''."""
    try:
        for where, target in parsed.redirs:
            guarded(target, where, env)
        for segment in parsed.segments:
            segment_edit(segment, env)
    except Tracked as found:
        return str(found)
    return ""
