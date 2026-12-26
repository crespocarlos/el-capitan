#!/usr/bin/env python3
"""`elcap <command> [args]`: one entry point for el-capitan's commands. `elcap mem` is `elcap-mem.py`, `elcap lint` is
`elcap-lint.py`, and so on; the hook registrations use the `elcap-<x>.py` names."""

from __future__ import annotations

import importlib
import sys

COMMANDS = {
    "doctor": ("scripts.elcap_doctor", "elcap-doctor.py"),
    "evals-compare": ("scripts.elcap_evals_compare", "elcap-evals-compare.py"),
    "evals-inspect": ("scripts.elcap_evals_inspect", "elcap-evals-inspect.py"),
    "hook": ("harness.runtime.elcap_hook", "elcap-hook.py"),
    "lint": ("scripts.elcap_lint", "elcap-lint.py"),
    "mcp": ("tools.elcap_mcp", "elcap-mcp.py"),
    "mem": ("tools.elcap_mem", "elcap-mem.py"),
    "nightshift-e2e": ("scripts.elcap_nightshift_e2e", "elcap-nightshift-e2e.py"),
    "review-findings": ("tools.elcap_review_findings", "elcap-review-findings.py"),
    "tool": ("tools.elcap_tool", "elcap-tool.py"),
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help") or args[0] not in COMMANDS:
        known = ", ".join(sorted(COMMANDS))
        print(f"usage: elcap <command> [args]\ncommands: {known}", file=sys.stderr if args and args[0] not in ("-h", "--help") else sys.stdout)
        return 0 if not args or args[0] in ("-h", "--help") else 2
    module, alias = COMMANDS[args[0]]
    sys.argv = [alias, *args[1:]]  # the command prints its own usage under its `elcap-<x>.py` name
    return int(importlib.import_module(module).main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
