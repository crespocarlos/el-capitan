"""How a command answers: `ToolError` (a refusal or failure with an enumerated `code`, the step and the next move),
the one envelope every agent tool answers in, `fail` (exit with a message) and `ran` (a print-based command function
run as an agent verb, its output captured). `checkout_root` is a verb's `root` as a checkout's top level.

The envelope is `{v, ok, data | error:{code, step, message, hint}, warnings}`; concise text is its default rendering
and compact JSON its `--json` one. crew-lint `no-systemexit-str` bans `raise SystemExit("message")` (exit 1).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NoReturn

from crew.lib.markdown import Section, render_joined

EXIT_INVALID = 2
V = 1  # versions the envelope and the records in `data` together
FRACTION = re.compile(r"\d+/\d+")  # a `done/total` count, which a line names like a number
HARNESS_ENV = "CREW_HARNESS"  # in each crew server's registration: the harness id that starts it
HARNESS_ID = re.compile(r"[a-z][a-z-]*")  # the shape of a harness id (`harness.adapters.IDS`)
# A dispatch's marker, `crew-review-out: <dir> <name> <nonce>`: MARKER as a whole line of a prompt, MARKER_ANYWHERE
# inside other text (a tool's JSON output, where a quote or an escaped `\n` may touch it); and a task line anywhere.
MARKER_BODY = r"crew-review-out: ([^\\\"\n]+?) ([^\s\\\"]+) ([0-9a-f]{32})"
MARKER = re.compile(rf"^{MARKER_BODY}[ \t]*$", re.M)
MARKER_ANYWHERE = re.compile(rf"{MARKER_BODY}(?![0-9a-f])")
TASK_ANYWHERE = re.compile(r"crew-task: [^\s\\\"]+")
Code = Literal[
    "usage",  # a bad invocation
    "not_a_task",  # no task directory, SPEC.md or .task-id there
    "not_a_repo",  # not inside a git checkout
    "unresolved",  # no task, repository or path could be resolved
    "config",  # ~/.agent/config.json is unreadable or wrong
    "refused",  # a gate or guard rule said no; the message names the rule
    "worker_tree",  # another task's live worker holds the tree
    "nothing_to_review",  # an empty diff
    "git",  # a git command failed
    "gh",  # a gh command failed
    "memory",  # the memory store is unavailable or refused the unit
    "review",  # a review artifact is missing or malformed
    "unavailable",  # the fact asked for does not exist here
    "failed",  # a setup step could not finish; the step names which
    "stale",  # an MCP server's loaded code is older than the code on disk
    "mismatch",  # a report disagrees with the run it describes
]


@dataclass
class ToolError(Exception):
    """A refusal or failure: what went wrong (the full message), at which step, and what to do next."""

    code: Code
    message: str
    step: str = ""
    hint: str = ""
    exit: int = 1

    def __str__(self) -> str:
        return self.message


class StepFailed(ToolError):
    """One setup step could not finish: exit 1 when the user decides the next move (`refused`), else 2 (`failed`)."""

    def __init__(self, step: str, message: str, exit: int = 2) -> None:
        super().__init__("refused" if exit == 1 else "failed", f"{step}: {message}", step, exit=exit)


def checkout_root(root: str) -> Path:
    """The top level of the checkout `root`; refuses an empty root or a path that is not one."""
    from crew.lib.git import GitError, toplevel  # lib.git imports ToolError from here

    if not root:
        raise ToolError("usage", "no root given", "root", "pass root (the checkout the work is in)", 2)
    try:
        return toplevel(Path(root).expanduser())
    except (GitError, OSError) as error:
        raise ToolError("not_a_repo", f"{root} is not a git checkout: {error}", "root", "pass root (the checkout the work is in)", 2) from error


@dataclass
class Ran:
    """What a command function said: its exit and its output lines (stdout and stderr, in order)."""

    exit: int
    lines: list[str]


def ran(call: Callable[[], int | None], step: str, stdin: str = "", refuse: bool = True) -> Ran:
    """Run `call` with `stdin` and its output captured; a nonzero exit is a ToolError naming `step` unless not `refuse`."""
    out, given = io.StringIO(), sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = call() or 0
            except SystemExit as stop:
                code = stop.code if isinstance(stop.code, int) else 1
    finally:
        sys.stdin = given
    lines = out.getvalue().splitlines()
    if code and refuse:
        raise ToolError("failed", "; ".join(lines[-3:]) or f"exit {code}", step, exit=code)
    return Ran(code, lines)


def fail(message: str, code: int = EXIT_INVALID) -> NoReturn:
    """Print `message` to stderr and exit `code` (2: invalid invocation or unavailable infrastructure)."""
    print(message, file=sys.stderr)
    raise SystemExit(code)


def ok(data: object, warnings: list[str]) -> dict:
    plain = dataclasses.asdict(data) if dataclasses.is_dataclass(data) and not isinstance(data, type) else data
    return {"v": V, "ok": True, "data": json.loads(json.dumps(plain, default=str)), "warnings": warnings}  # a Path is its text


def failed(error: ToolError, warnings: list[str]) -> dict:
    return {"v": V, "ok": False, "error": {"code": error.code, "step": error.step, "message": error.message, "hint": error.hint}, "warnings": warnings}


def text(envelope: dict) -> str:
    """Concise text: an error line, a collection's items, or a record's `key: value` lines then its texts as sections."""
    if not envelope["ok"]:
        error = envelope["error"]
        step = f" [{error['step']}]" if error["step"] else ""
        return f"error {error['code']}{step}: {error['message']}" + (f" ({error['hint']})" if error["hint"] else "")
    data = envelope["data"]
    if isinstance(data, dict) and "items" in data:  # a collection: one item per line, then the hint
        return "\n".join([line(item) for item in data["items"]] + ([f"... {data['hint']}"] if data.get("hint") else []))
    if not isinstance(data, dict):
        return line(data)
    lines, parts = [], []
    for key, value in data.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, dict) and all(isinstance(part, str) for part in value.values()):
            parts += [Section(f"## {name}", part.rstrip()) for name, part in value.items()]
        elif isinstance(value, str) and "\n" in value:
            parts.append(Section(f"## {key}", value.rstrip()))
        elif isinstance(value, list) and all(isinstance(item, str) for item in value) and any(" " in item for item in value):
            parts.append(Section(f"## {key}", "\n".join(value)))  # sentences, one per line
        elif isinstance(value, list) and isinstance(value[0], dict):
            lines += [line(item) for item in value]
        else:
            lines.append(f"{key}: {line(value)}")
    return render_joined([Section("", "\n".join(lines)), *parts], "\n\n")


def line(value: object) -> str:
    """One value on one line: a record's values space-separated, each number as `name=value` so no count is bare, a
    list of words joined, else compact JSON."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(named(key, part) for key, part in value.items() if part not in (None, "", [], {}))
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return " ".join(value)
    return json.dumps(value, separators=(",", ":"))


def named(key: object, value: object) -> str:
    """A record's value on its line: a number or a `done/total` count carries its name (`idle_days=0`,
    `criteria=2/5`), anything else is `line(value)`."""
    number = isinstance(value, int | float) and not isinstance(value, bool)
    return f"{key}={value}" if number or (isinstance(value, str) and FRACTION.fullmatch(value)) else line(value)


class Parser(argparse.ArgumentParser):
    """An argparse error is one line naming the fix, exit 2, instead of the usage block."""

    def error(self, message: str) -> None:  # type: ignore[override]
        print(f"error usage [{self.prog}]: {message} (run {self.prog} --help)", file=sys.stderr)
        raise SystemExit(2)
