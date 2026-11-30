#!/usr/bin/env python3
"""Print one persona's spec context, and store persona replies (the hook's `capture`).

A review's setup, dispatch, finish, comments and outcomes are agent verbs (`crew-tool.py review-*`). Entry point
only: logic in the `review_*` modules. Contract (fields, fingerprints, evidence gates): `src/crew/TOOLS.md`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from crew.core.review.review_capture import add_capture_parsers, capture
from crew.core.review.review_coverage import spec_context


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a persona's spec context, and store persona replies.")
    commands = parser.add_subparsers(dest="command", required=True)
    spec_parser = commands.add_parser("spec-context", help="print the part of SPEC.md one persona's package carries")
    spec_parser.add_argument("--persona", required=True)
    spec_parser.add_argument("spec", type=Path)
    add_capture_parsers(commands)
    args = parser.parse_args(argv)
    handlers = {"spec-context": spec_context, "capture": capture}
    try:
        return handlers[args.command](args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"review-findings: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
