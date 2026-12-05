#!/usr/bin/env python3
"""Store persona replies (the hook's `capture`).

A review's setup, dispatch, finish, comments and outcomes are agent verbs (`crew-tool.py review-*`). Entry point
only: logic in the `review_*` modules. Contract (fields, fingerprints, evidence gates): `src/crew/TOOLS.md`.
"""

from __future__ import annotations

import argparse
import json
import sys

from crew.core.review.review_capture import add_capture_parsers, capture


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Store persona replies.")
    commands = parser.add_subparsers(dest="command", required=True)
    add_capture_parsers(commands)
    args = parser.parse_args(argv)
    try:
        return capture(args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"review-findings: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
