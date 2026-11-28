#!/usr/bin/env python3
"""Normalize review findings, store persona replies, draft PR comments and check recorded outcomes.

Subcommands: `normalize`, `spec-context`, `outcomes`, `save-out`, `expect`, `capture`, `comments`. A review's setup,
dispatch, finish and an outcome are the agent verbs `crew-tool.py review-*`. Entry point only: logic in the
`review_*` modules. Contract (fields, fingerprints, evidence gates, `--files`, `--head`): `src/crew/TOOLS.md`.
"""

from __future__ import annotations

import argparse
import json
import sys

from crew.core.review.review_capture import add_capture_parsers, capture, expect, save_out_command
from crew.core.review.review_cli import add_context_parsers, add_normalize_parsers
from crew.core.review.review_coverage import spec_context
from crew.core.review.review_findings import normalize
from crew.core.review.review_pr_plan import comments
from crew.core.review.review_render import add_save_out_parser
from crew.core.review.review_report import check_outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Normalize findings, store persona replies, and draft PR comments.")
    commands = parser.add_subparsers(dest="command", required=True)
    add_normalize_parsers(commands)
    add_context_parsers(commands)
    add_save_out_parser(commands)
    add_capture_parsers(commands)
    args = parser.parse_args(argv)
    handlers = {
        "normalize": normalize,
        "outcomes": check_outcomes,
        "spec-context": spec_context,
        "save-out": save_out_command,
        "expect": expect,
        "capture": capture,
        "comments": comments,
    }
    try:
        return handlers[args.command](args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"review-findings: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
