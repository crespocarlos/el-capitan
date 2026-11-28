"""`crew-verify.py report-check`: a builder's REPORT.md checked against the gates JSON a verify run wrote.

A report's machine part is the `crew-reply` block closing it (`crew.core.replies.BuildReport`); the prose around it
is for people. Its `gates` must equal the verify result.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from crew.core.replies import BuildReport, ReplyError, parse

BUILDER = "crew-builder"


def unverified_claims(text: str) -> list[tuple[str, str]]:
    """`(claim, command)` pairs of the block's `unverified_claims`; none without a valid block."""
    data = report_data(text)
    return [(claim.claim, claim.verify) for claim in data.unverified_claims] if data else []


def report_data(text: str) -> BuildReport | None:
    """The one reader: the report's block, or None when it has no valid one."""
    try:
        return parse(text, BUILDER)
    except ReplyError:
        return None


def load_gates(path: Path | None) -> dict[str, int] | None:
    """`{gate name: exit}` from a verify result file, or None when there is no such file."""
    if path is None or not path.is_file():
        return None
    try:
        gates = json.loads(path.read_text(encoding="utf-8")).get("gates", [])
        return {g["name"]: int(g["exit"]) for g in gates}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def problems(text: str, gates: dict[str, int] | None) -> list[str]:
    """Every problem with a report: no valid block, or its `gates` unequal to the verify result."""
    try:
        data = parse(text, BUILDER)
    except ReplyError as error:
        return [f"the report's crew-reply block: {error}"]
    reported = {gate.name: gate.exit for gate in data.gates}
    return [f"the report's gates {reported} differ from the verify result {gates}"] if gates is not None and reported != gates else []


def capped(text: str, limit: int) -> list[str]:
    """The Unverified claims for a confirmation step: at most `limit`, then a pointer to the rest."""
    claims = unverified_claims(text)
    lines = [f"- {claim} — verify: `{command}`" for claim, command in claims[:limit]]
    if len(claims) > limit:
        lines.append(f"(+{len(claims) - limit} more in REPORT.md)")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="crew-verify.py report-check", description="Check a builder REPORT.md against a crew-verify.py gates.json.")
    parser.add_argument("report", type=Path, help="the REPORT.md (or part report) to check; - reads a draft on stdin")
    parser.add_argument("--gates", type=Path, default=None, help="the JSON file `verify` wrote")
    parser.add_argument("--unverified", type=int, default=None, metavar="N", help="print at most N unverified claims and check nothing")
    args = parser.parse_args(argv)
    try:
        text = sys.stdin.read() if str(args.report) == "-" else args.report.read_text(encoding="utf-8")
    except OSError as error:
        print(f"report-check: {error}", file=sys.stderr)
        return 2
    if args.unverified is not None:
        print("\n".join(capped(text, args.unverified)))
        return 0
    found = problems(text, load_gates(args.gates))
    for line in found:
        print(f"report-check: {line}", file=sys.stderr)
    print("report-check: " + ("FAIL" if found else "ok"))
    return 1 if found else 0
