#!/usr/bin/env python3
"""The subcommand definitions for `crew-review-findings.py`, kept out of the entry point."""

from __future__ import annotations

from pathlib import Path

from crew.lib.output import DEFAULT_MAX_CHARS


def add_normalize_parsers(commands) -> None:
    """`normalize`: the candidate pipeline's gated write."""
    normalize_parser = commands.add_parser("normalize")
    normalize_parser.add_argument("input", type=Path)
    normalize_parser.add_argument("--output", type=Path)
    normalize_parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="bound the printed JSON; --output is never truncated")
    normalize_parser.add_argument("--lenient", action="store_true", help="skip the evidence gates")
    normalize_parser.add_argument("--hunks", type=Path, help="hunks.json; emitted findings must cite real hunk ids")
    normalize_parser.add_argument("--files", nargs="*", default=[], help="reviewed paths; evidence must point inside this set")
    normalize_parser.add_argument("--repo", type=Path, default=None, help="with --files: a tracked file at --head outside the set is a non-hunk anchor")
    normalize_parser.add_argument("--head", default="", help="the reviewed commit for --repo (default HEAD)")


def add_context_parsers(commands) -> None:
    """`spec-context`, `comments`, and the outcome subcommand."""
    spec_parser = commands.add_parser("spec-context", help="print the part of SPEC.md one persona's package carries")
    spec_parser.add_argument("--persona", required=True)
    spec_parser.add_argument("spec", type=Path)
    check_parser = commands.add_parser("outcomes", help="report a review's recorded outcomes; --acted fails on a missing one")
    check_parser.add_argument("--review-dir", required=True, type=Path)
    check_parser.add_argument("--acted", nargs="*", default=[], help="fingerprints this run applied or rejected; each needs one")
    comments_parser = commands.add_parser("comments", help="write comments.md, one paste-ready body per anchored finding")
    comments_parser.add_argument("--review-dir", required=True, type=Path)
    comments_parser.add_argument("--findings", type=Path, help="consolidation.json; defaults to the one in --review-dir")
    comments_parser.add_argument("--head", default="", help="the reviewed SHA, recorded in the draft")
    comments_parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="bound the printed summary")
