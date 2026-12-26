"""The `commit-format` shell guard rule: a commit subject in a repository whose own history is Conventional Commits must be
one too. It reads the parsed segments, and returns its objection, if any."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.guard.parse import Parsed
from harness.runtime.guard.segments import Segment
from lib.git import GitError, output_bytes

CONVENTIONAL = re.compile(r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^)]+\))?!?: [^ ].*")
# Subjects git or a tool writes, never held to the format.
GENERATED_SUBJECT = re.compile(r'^(Merge |Revert "|fixup! |squash! |amend! )')
HEREDOC_START = re.compile(r"""<<-?[ \t]*["']?[A-Za-z_][A-Za-z0-9_]*""")
BLOCKED = "Commit blocked: this repository's history uses Conventional Commits ({matching} of its last {total} subjects), and '{subject}' is not one."
HOW_TO_FIX = (
    "Write `<type>(<optional scope>): <imperative summary>` (feat, fix, docs, refactor, perf, test, build, ci, chore, revert), "
    "at most 72 characters, no trailing period, then commit again."
)
BLANK = " \t\n\v\f\r"
REUSE = ("-C", "-c", "--reuse-message*", "--reedit-message*", "--fixup*", "--squash*", "--no-edit")
# Global options that take the next word as their value.
VALUED = ("-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix")
MIN_SUBJECTS, CONVENTIONAL_SHARE, MAX_SUBJECT = 10, 14, 72  # a history of at least 10 subjects, 14 of every 20 conventional


def path_of(word: str, base: str, env: Mapping[str, str]) -> str:
    """An absolute path for `word` relative to `base`; `~` is the hook's HOME."""
    home = env.get("HOME", "")
    if word == "~":
        return home or "/"
    if word.startswith("~/"):
        return f"{home}/{word[2:]}"
    return word if word.startswith("/") else f"{base}/{word}"


def git_call(segment: Segment, env: Mapping[str, str]) -> tuple[str, list[str], str] | None:
    """(subcommand, its arguments, the tree with each `-C` applied) when the segment runs git, else None. The git word is
    the first whose basename is `git` and that is the command itself or an unquoted word, so a runner in front hides
    nothing while a quoted argument of another command stays data."""
    words, count = segment.words, len(segment.words)
    start = next((i for i, word in enumerate(words) if word.rsplit("/", 1)[-1] == "git" and (i == 0 or segment.quoted[i : i + 1] == "0")), count)
    i, tree = start + 1, segment.dir
    while start < count and i < count:
        word = words[i]
        if word == "-C":
            i += 1
            tree = path_of(words[i] if i < count and words[i] else ".", tree, env)
        elif word in VALUED:
            i += 1
        elif not word.startswith("-"):
            break
        i += 1
    return (words[i], words[i + 1 :], tree) if i < count else None


def heredoc_subject(command: str) -> str:
    """The first line of the heredoc that follows `commit` in the raw command: the message of `-m "$(cat <<'EOF' ...)"`,
    which the parser flattens into one word."""
    seen, delimiter = False, ""
    for line in command.split("\n"):
        seen = seen or "commit" in line
        if seen and not delimiter:
            if found := HEREDOC_START.search(line):
                delimiter = re.sub(r"""^<<-?[ \t]*["']?""", "", found.group())
            continue
        if delimiter and re.fullmatch(rf"[ \t]*{delimiter}[ \t]*", line):
            return ""
        if delimiter and re.search(r"[^ \t]", line):
            return line.lstrip(" \t")
    return ""


def file_subject(name: str, segment: Segment, env: Mapping[str, str]) -> str:
    """The first line of the message file that is not blank or a comment; empty for a file that is not there."""
    path = Path(path_of(name, segment.dir, env))
    try:
        lines = path.read_bytes().decode("utf-8", "replace").split("\n") if path.is_file() else []
    except OSError:
        return ""
    return next((line for line in lines if not re.fullmatch(r"[ \t\n\v\f\r]*(#.*)?", line)), "")


def message_option(word: str) -> tuple[str, str, str]:
    """(kind, how, value) of an option word: kind `m` (a message), `F` (a message file) or `reuse` (a reused message), empty
    for any other option; how is `next` (the value is the following word), `inline` (the value is `value`) or empty."""
    if any(fnmatch.fnmatchcase(word, pattern) for pattern in REUSE):
        return "reuse", "", ""
    for prefix, kind in (("--message=", "m"), ("--file=", "F")):
        if word.startswith(prefix):
            return kind, "inline", word[len(prefix) :]
    if word in ("--message", "--file"):
        return ("m" if word == "--message" else "F"), "next", ""
    if word.startswith("--"):
        return "", "", ""
    if fnmatch.fnmatchcase(word, "-*m?*") and not word.endswith("m"):
        return "m", "inline", word.split("m", 1)[1]
    for pattern, kind in (("-*m", "m"), ("-*F", "F")):
        if fnmatch.fnmatchcase(word, pattern):
            return kind, "next", ""
    return ("reuse" if fnmatch.fnmatchcase(word, "-*[Cc]*") else ""), "", ""


def message_of(arguments: list[str]) -> tuple[str, str]:
    """(source, message) of the first message option before `--`: source is `m` (a message), `F` (a file name) or `reuse`
    (a reused message, never checked); empty when the editor writes it."""
    source = message = ""
    j = 0
    while j < len(arguments):
        word = arguments[j]
        following = arguments[j + 1] if j + 1 < len(arguments) else ""
        j += 1
        if word == "--":
            break
        kind, how, value = message_option(word)
        if kind == "reuse":
            return "reuse", ""
        if how == "next":
            j += 1
            value = following
        if kind and not source:
            source, message = kind, value
    return source, message


def history_format(tree: str) -> tuple[int, int]:
    """How many of the repository's last 20 non-merge subjects are Conventional Commits, and how many there are."""
    try:
        log = output_bytes(Path(tree), ["log", "-20", "--no-merges", "--format=%s"])
    except (GitError, OSError):  # not a repository, no commits, or no git: no history to hold the message to
        return 0, 0
    subjects = [line for line in log.decode("utf-8", "replace").split("\n") if line]
    return sum(1 for line in subjects if CONVENTIONAL.search(line)), len(subjects)


def commit_format(command: str, parsed: Parsed, env: Mapping[str, str]) -> str:
    """A commit subject in a repository whose own history is Conventional Commits (at least 14 of its last 20 subjects)
    must be one too: `type(scope): summary`, at most 72 characters, no trailing period. Read from `-m`/`--message` (a
    `$(cat <<EOF ...)` heredoc included) or `-F`/`--file`; a reused message (`-C`, `-c`, `--fixup`, `--squash`,
    `--no-edit`) and a message from an editor are not checked. Elsewhere the repository's own format holds."""
    for segment in parsed.segments:
        call = git_call(segment, env)
        if call is None or call[0] != "commit":
            continue
        source, message = message_of(call[1])
        if source == "m":
            subject = heredoc_subject(command) if message.startswith("$(") and "<<" in message else message.split("\n", 1)[0]
        elif source == "F" and message != "-":
            subject = file_subject(message, segment, env)
        else:
            continue
        subject = subject.strip(BLANK)
        if not subject or GENERATED_SUBJECT.search(subject) or subject.startswith("$"):
            continue
        matching, total = history_format(call[2])
        if total < MIN_SUBJECTS or matching * 20 < total * CONVENTIONAL_SHARE:
            continue
        if not CONVENTIONAL.search(subject) or len(subject) > MAX_SUBJECT or subject.endswith("."):
            return f"{BLOCKED.format(matching=matching, total=total, subject=subject)} {HOW_TO_FIX}"
    return ""
