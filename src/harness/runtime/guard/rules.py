"""The shell guard rules that run in process: each reads the parsed segments and returns its objection, if any."""

from __future__ import annotations

import fnmatch
import json
import shutil
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.guard.parse import Parsed
from harness.runtime.guard.segments import Segment

OWNER_ONLY = (
    "Owner only: elcap doctor --mcp writes the MCP role map, which sets every read-only agent's allowlist; "
    "report the fix, and the owner runs it in their own terminal."
)
CODE_MODULES = ("core.*elcap_*", "harness.*elcap_*", "lib.*elcap_*", "scripts.*elcap_*", "tools.*elcap_*")
# A word that is not the command: a runner, its option, an assignment or a count.
RUNNERS = ("python*", "bash", "sh", "zsh", "env", "exec", "nohup", "timeout", "uv", "run", "xargs", "-*", "*=*", "[0-9]*")


def matches(word: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(word, pattern) for pattern in patterns)


def owner_only(command: str, parsed: Parsed) -> str:
    """`elcap doctor --mcp` (any `--m*` word, an abbreviation argparse accepts): the MCP role map, which sets every
    read-only agent's allowlist, so only the owner runs it, in their own terminal. Found by file name behind an
    interpreter, a wrapper, `sh -c` or `$(...)`."""
    if "--m" not in command:
        return ""
    for segment in parsed.segments:
        tool = ""
        for word in segment.words:
            if not tool:
                tool = {"elcap_doctor.py": "doctor", "elcap": "elcap"}.get(word.rsplit("/", 1)[-1], "")
            elif tool == "elcap":
                tool = "doctor" if word == "doctor" else ""
            elif word.startswith("--m"):
                return OWNER_ONLY
    return ""


def open_commands(hooks: Path) -> list[str]:
    """The commands marked `agent_shell` in tools.json: install's list beside the hook lib, else the checkout's catalog."""
    try:
        return (hooks / "lib" / "agent-shell.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        catalog = json.loads((hooks / ".." / "src" / "tools.json").read_text(encoding="utf-8"))
        return [tool["name"] for tool in catalog["tools"] if tool.get("agent_shell")]


def launcher_path(word: str, segment: Segment, env: Mapping[str, str]) -> str:
    if word.startswith(("/", "~/", "$")):
        return word
    if "/" in word:
        return segment.dir + "/" + word.removeprefix("./")
    return shutil.which(word, path=env.get("PATH")) or ""


def launchers(command: str, parsed: Parsed, env: Mapping[str, str], hooks: Path) -> str:
    """The command a segment runs, behind any runner, its options, assignments and durations: `elcap <command>` through
    the launcher under ~/.agent/bin (any spelling of HOME, relative to the segment's directory, or found on PATH) or
    `-m elcap_` is denied; an agent calls the MCP tools instead. The commands marked `agent_shell` in tools.json stay open,
    and so do plain `elcap` and `elcap --help`."""
    if "elcap" not in command:
        return ""
    open_set = open_commands(hooks)
    for segment in parsed.segments:
        words, j, word = segment.words, 0, ""
        while j < len(words):
            word = words[j]
            j += 1
            if word == "-m" and j < len(words) and matches(words[j], CODE_MODULES):
                return f"Blocked: -m {words[j]} is el-capitan's code; use the elcap MCP tool."
            if not matches(word.rsplit("/", 1)[-1], RUNNERS):
                break
        else:
            continue
        if not launcher_path(word, segment, env).endswith("/.agent/bin/elcap"):
            continue
        sub = words[j] if j < len(words) else ""
        if sub and not sub.startswith("-") and sub not in open_set:
            return f"Blocked: elcap {sub} is an el-capitan command; use the elcap MCP tool."
    return ""
