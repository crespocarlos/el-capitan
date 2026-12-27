#!/usr/bin/env python3
"""`elcap <command> [args]`: the one entry point for el-capitan's commands; each command is a module with a `main`."""

from __future__ import annotations

import importlib
import sys

COMMANDS = {
    "doctor": "scripts.elcap_doctor",
    "evals-compare": "scripts.elcap_evals_compare",
    "evals-inspect": "scripts.elcap_evals_inspect",
    "hook": "harness.runtime.elcap_hook",
    "lint": "scripts.elcap_lint",
    "mcp": "tools.elcap_mcp",
    "mem": "tools.elcap_mem",
    "nightshift-e2e": "scripts.elcap_nightshift_e2e",
    "review-findings": "tools.elcap_review_findings",
    "tool": "tools.elcap_tool",
    "watch": "scripts.elcap_watch",
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help") or args[0] not in COMMANDS:
        known = ", ".join(sorted(COMMANDS))
        print(f"usage: elcap <command> [args]\ncommands: {known}", file=sys.stderr if args and args[0] not in ("-h", "--help") else sys.stdout)
        return 0 if not args or args[0] in ("-h", "--help") else 2
    sys.argv = [f"elcap {args[0]}", *args[1:]]  # the command prints its own usage as `elcap <command>`
    return int(importlib.import_module(COMMANDS[args[0]]).main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
