#!/usr/bin/env python3
"""The subcommand definitions for `crew-review-findings.py`, kept out of the entry point."""

from __future__ import annotations

from pathlib import Path


def add_context_parsers(commands) -> None:
    """`spec-context`: the part of SPEC.md one persona's package carries."""
    spec_parser = commands.add_parser("spec-context", help="print the part of SPEC.md one persona's package carries")
    spec_parser.add_argument("--persona", required=True)
    spec_parser.add_argument("spec", type=Path)
