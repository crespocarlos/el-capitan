#!/usr/bin/env python3
"""Run the repository's CI as CI runs it: `crew-verify.py [--repo R] [--task-dir D] [--list] [--background | --wait JSON]`.

The run is `task_verify.py`; an agent calls the `task-verify` verb, and checks a report with `task-report`.
"""

from __future__ import annotations

import sys

from crew.core.task.task_verify import main as verify


def main(argv: list[str] | None = None) -> int:
    return verify(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
