"""Which word of a simple command is the command, and what a shell given `-c`, a script or nothing runs."""

from __future__ import annotations

import re

ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
WRAPPER = re.compile(r"^(env|command|exec|nohup|time|timeout|stdbuf|builtin|sudo|nice|then|do|else|if|elif|while|until|!|\{|\})$")
SHELL = re.compile(r"^(sh|bash|zsh|dash|ksh)$")
OPTION_VALUE = {"sudo": r"^-[ugCDhpRrtTU]$", "env": r"^-[uCS]$", "timeout": r"^-[sk]$", "stdbuf": r"^-[ioe]$"}


def takes_value(wrapper: str, option: str) -> bool:
    """Whether `option` of the wrapper takes the next word as its value."""
    if wrapper == "nice":
        return option == "-n"
    pattern = OPTION_VALUE.get(wrapper)
    return bool(pattern and re.search(pattern, option))


def lead(words: list[str]) -> int:
    """The index of the command word: leading assignments and wrappers with their options are skipped."""
    n, i = len(words), 0
    while i < n:
        word = words[i]
        if ASSIGNMENT.search(word):
            i += 1
        elif not WRAPPER.search(word):
            break
        else:
            i += 1
            while i < n and words[i].startswith("-"):
                if takes_value(word, words[i]):
                    i += 1
                i += 1
            if word == "timeout" and i < n:
                i += 1
    return i


def script(word: str) -> str:
    """A script argument: stdin by name reads stdin; any other script is a file the guard does not read."""
    return "stdin" if word in ("/dev/stdin", "/dev/fd/0") else "none"


def shell_input(words: list[str], i: int) -> tuple[str, int]:
    """What the shell at `words[i]` runs: ("c", index of its payload), ("stdin", _) or ("none", _). A `-c` payload is the
    first word after `-c` that is not an option."""
    n, j, reads_stdin = len(words), i + 1, False
    while True:
        if j >= n:
            return "stdin", j
        word = words[j]
        if re.search(r"^-[A-Za-z]*c[A-Za-z]*$", word):
            j += 1
            while j < n and re.search(r"^[-+]", words[j]):
                if words[j] in ("--", "-"):
                    j += 1
                    break
                j += 2 if re.search(r"^[-+][oO]$|^--(rcfile|init-file)$", words[j]) else 1
            return ("c" if j < n else "none"), j
        if re.search(r"^[-+][oO]$|^--(rcfile|init-file)$", word):
            j += 2
        elif word == "--":
            j += 1
            return (script(words[j]) if j < n and not reads_stdin else "stdin"), j
        elif re.search(r"^[-+]", word):
            reads_stdin = reads_stdin or bool(re.search(r"^-[A-Za-z]*s", word))
            j += 1
        elif not reads_stdin:
            return script(word), j
        else:
            return "stdin", j


def literal(words: list[str], i: int, base: str) -> str:
    """The literal text `echo` or `printf` writes, with `\\n` read as a newline."""
    rest = words[i + 1 :]
    skip = next((k for k, word in enumerate(rest) if not re.search(r"^-[neE]+$", word)), len(rest)) if base == "echo" else 0
    return " ".join(rest[skip:]).replace("\\n", "\n")


def resolve(path: str, directory: str, home: str) -> str:
    if path in ("", "-"):
        return directory
    if path == "~":
        return home
    if path.startswith("~/"):
        return home + path[1:]
    return path if path.startswith("/") else directory + "/" + path
