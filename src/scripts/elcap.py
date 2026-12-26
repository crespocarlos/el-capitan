#!/usr/bin/env python3
"""`elcap <command> [args]`: one entry point for el-capitan's commands. `elcap mem` is `crew-mem.py`, `elcap lint` is
`crew-lint.py`, and so on; the `crew-*.py` names stay as aliases for two releases, and the hook registrations use them."""

from __future__ import annotations

import importlib
import sys

COMMANDS = {
    "doctor": ("scripts.crew_doctor", "crew-doctor.py"),
    "evals-compare": ("scripts.crew_evals_compare", "crew-evals-compare.py"),
    "evals-inspect": ("scripts.crew_evals_inspect", "crew-evals-inspect.py"),
    "hook": ("harness.runtime.crew_hook", "crew-hook.py"),
    "lint": ("scripts.crew_lint", "crew-lint.py"),
    "mcp": ("tools.crew_mcp", "crew-mcp.py"),
    "mem": ("tools.crew_mem", "crew-mem.py"),
    "nightshift-e2e": ("scripts.crew_nightshift_e2e", "crew-nightshift-e2e.py"),
    "review-findings": ("tools.crew_review_findings", "crew-review-findings.py"),
    "tool": ("tools.crew_tool", "crew-tool.py"),
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help") or args[0] not in COMMANDS:
        known = ", ".join(sorted(COMMANDS))
        print(f"usage: elcap <command> [args]\ncommands: {known}", file=sys.stderr if args and args[0] not in ("-h", "--help") else sys.stdout)
        return 0 if not args or args[0] in ("-h", "--help") else 2
    module, alias = COMMANDS[args[0]]
    sys.argv = [alias, *args[1:]]  # the command prints its own usage under the name it has always had
    return int(importlib.import_module(module).main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
