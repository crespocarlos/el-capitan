#!/usr/bin/env python3
"""Plan GitHub PR review-thread actions; mutations require --execute.

`reply` and `resolve` print the exact `gh` plan unless `--execute`; the resolver's main session runs them after the
user approves. Reads (a PR, its diff, its threads, its head files) are the agent verb `crew-tool.py pr-read`. Other
mutations stay literal `gh` in prompts, where the guards see them. Contract: `TOOLS.md`.
"""

from __future__ import annotations

import argparse
import sys

from crew.core.review.review_pr_plan import guard, mutation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("resolve", "reply"):
        action = commands.add_parser(name)
        action.add_argument("--repo", required=True)
        action.add_argument("--pr", required=True, type=int)
        action.add_argument("--thread-id", required=True)
        guard(action)
        if name == "reply":
            action.add_argument("--comment-id", required=True)
            action.add_argument("--body", required=True)
    return mutation(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
