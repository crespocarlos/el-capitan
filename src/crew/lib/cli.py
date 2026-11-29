"""`fail` exits a command with a message; `ran` runs a print-based command function as an agent verb, its output captured;
`checkout_root` is a verb's `root` as a checkout's top level, so git runs there and never in the MCP server's cwd.

crew-lint `no-systemexit-str` bans `raise SystemExit("message")` (exit 1); other codes are listed in `src/crew/AGENTS.md`.
"""

from __future__ import annotations

import contextlib
import io
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from crew.lib.errors import ToolError
from crew.lib.git import GitError, toplevel

EXIT_INVALID = 2


def checkout_root(root: str) -> Path:
    """The top level of the checkout `root`; refuses an empty root or a path that is not one."""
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
