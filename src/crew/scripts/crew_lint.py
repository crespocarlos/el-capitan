#!/usr/bin/env python3
"""Validate cross-file el-capitan conventions.

Usage: crew-lint.py [--root DIR] [--budget] [--json] [--list-rules | --commands | --write-readme | --write-capabilities | --dead-code]

Each family lives in its own `lint_*` module and every rule is registered in `lint_files.RULES`
(`--list-rules` prints it). This file only parses arguments and maps findings to an exit code.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from crew.lib.files import checkout
from crew.lib.git import GitError, merge_base, tree_sizes
from crew.scripts.maintenance.lint_capabilities import lint_capabilities, write_capabilities
from crew.scripts.maintenance.lint_catalog import installed_tool_names, lint_tool_catalog
from crew.scripts.maintenance.lint_dead_code import dead_code_rows, dead_code_table
from crew.scripts.maintenance.lint_docs import help_text, lint_readme, lint_release_files, write_readme
from crew.scripts.maintenance.lint_files import ROUTER, files, rule_table, sources, tracked_addons
from crew.scripts.maintenance.lint_prompts import (
    DELTA_BASE,
    DELTA_ROOTS,
    MAX_ALWAYS_RULE_TOKENS,
    always_on_files,
    lint_agent_readonly,
    lint_budget,
    lint_rule_setup,
    lint_skill_setup,
    lint_tool_surface,
    lint_turn_budget,
    prompt_byte_delta,
)
from crew.scripts.maintenance.lint_python import lint_python
from crew.scripts.maintenance.lint_references import lint_agent_skills, lint_documents, lint_handoff, lint_next_steps, lint_repo_paths
from crew.scripts.maintenance.lint_style import lint_style
from crew.scripts.maintenance.lint_writing import (
    lint_edit_discipline,
    lint_harness_knowledge,
    lint_hook_registration,
    lint_local_state_tracked,
    lint_progress_transitions,
    lint_removed_forms,
    lint_tool_prose,
    lint_tools_not_scripts,
)

Finding = tuple[str, int, str, str]
# The documentation a stale path is most likely to hide in, checked alongside the prompts.
DOC_ROOTS = ("README.md", "AGENTS.md", "CONTRIBUTING.md", "SECURITY.md", "docs/*.md")


def rule_names(root: Path) -> set[str]:
    """The `.mdc` filenames under `rules/`, core's and every add-on's."""
    return {path.name for path in sources(root, "rules/*.mdc")}


def budget_report(root: Path, delta_base: str = DELTA_BASE) -> None:
    """Print the always-on measurement to stderr, so stdout stays one finding per line."""
    sizes = always_on_files(root)
    print(f"always-on: {sum(size // 4 for _, size in sizes)} tokens (ceiling {MAX_ALWAYS_RULE_TOKENS})", file=sys.stderr)
    for name, size in sizes:
        print(f"  {size:>7} bytes  {size // 4:>6} tokens  {name}", file=sys.stderr)
    delta_report(root, delta_base)


def delta_report(root: Path, delta_base: str = DELTA_BASE) -> None:
    """Print each prompt file's byte delta against the merge base of HEAD and `delta_base` to stderr: information for
    the PR body (the growth rule in AGENTS.md), never a finding. The merge base keeps a stacked branch or a stale
    fetch from counting other changes; an unreadable base prints one note."""
    try:
        commit = merge_base(root, delta_base)
        base = tree_sizes(root, commit, list(DELTA_ROOTS))
    except (GitError, OSError) as error:
        reason = str(error).splitlines()[0] if str(error) else "git failed"
        print(f"prompt bytes vs {delta_base}: not measured ({reason})", file=sys.stderr)
        return
    deltas = prompt_byte_delta(root, base)
    print(f"prompt bytes vs merge-base({delta_base}, HEAD) {commit[:7]}: {sum(delta for _, delta in deltas):+d} ({len(deltas)} files changed)", file=sys.stderr)
    for name, delta in deltas:
        print(f"  {delta:>+7}  {name}", file=sys.stderr)


def lint(root: Path, budget: bool) -> list[Finding]:
    """Every check over one repository root; findings are `(path, line, rule, message)` tuples."""
    tracked_addons.cache_clear()  # one read of git per call: a later call sees an add-on tracked since
    findings: list[Finding] = []
    findings.extend(lint_tool_catalog(root))
    findings.extend(lint_rule_setup(root))
    findings.extend(lint_skill_setup(root))
    findings.extend(lint_agent_readonly(root))
    findings.extend(lint_turn_budget(root))
    all_files = files(root)
    installed_names = installed_tool_names(root)
    findings.extend(lint_tool_surface(root, all_files))
    findings.extend(lint_progress_transitions(root, all_files))
    findings.extend(lint_edit_discipline(root, all_files))
    docs = sorted(path for pattern in DOC_ROOTS for path in root.glob(pattern) if path.is_file())
    findings.extend(lint_repo_paths(root, all_files + docs))
    rules = rule_names(root)
    findings.extend(lint_documents(root, all_files, installed_names, rules, root / ROUTER))
    findings.extend(lint_agent_skills(root))
    findings.extend(lint_handoff(root))
    findings.extend(lint_next_steps(root))
    findings.extend(lint_hook_registration(root))
    findings.extend(lint_harness_knowledge(root))
    findings.extend(lint_local_state_tracked(root))
    findings.extend(lint_python(root))
    findings.extend(lint_removed_forms(root))
    findings.extend(lint_tools_not_scripts(root))
    findings.extend(lint_tool_prose(root))
    findings.extend(lint_style(root))
    findings.extend(lint_readme(root))
    findings.extend(lint_capabilities(root))
    findings.extend(lint_release_files(root))
    if budget:
        findings.extend(lint_budget(root, all_files))
    return findings


def dead_code(root: Path, as_json: bool) -> int:
    """The caller report: exit 1 when a command is uncalled, 2 when the catalog is unreadable."""
    try:
        results = dead_code_rows(root)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(results, indent=2) if as_json else "\n".join(dead_code_table(results)))
    return 1 if any(row["verdict"] == "uncalled" for row in results) else 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate repository conventions; --budget adds the size gates.")
    parser.add_argument("--root", type=Path, default=checkout())
    parser.add_argument("--budget", action="store_true", help="also check the always-on and prompt ceilings")
    parser.add_argument(
        "--delta-base", default=DELTA_BASE, help=f"with --budget, report prompt growth since the merge base of HEAD and this ref (default {DELTA_BASE})"
    )
    parser.add_argument("--json", action="store_true", help="print findings (or --dead-code rows) as JSON on stdout; the measurement goes to stderr")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-rules", action="store_true", help="print every registered rule and exit")
    mode.add_argument("--commands", action="store_true", help="print the crew command table (`crew help`), generated from the router and tools.json")
    mode.add_argument("--write-readme", action="store_true", help="rewrite the README's generated blocks: the command table and the counts")
    mode.add_argument("--write-capabilities", action="store_true", help="rewrite docs/capabilities.md: what each agent and skill can reach")
    mode.add_argument("--dead-code", action="store_true", help="report catalog commands no prompt, hook, installer or tool calls; exit 1 on one uncalled")
    return parser


def main() -> int:
    args = make_parser().parse_args()
    if args.list_rules:
        print("\n".join(rule_table()))
        return 0
    if not args.root.is_dir():
        print(f"error: root does not exist: {args.root}", file=sys.stderr)
        return 2
    root = args.root.resolve()
    if args.commands:
        print(help_text(root))
        return 0
    if args.write_readme:
        missing = write_readme(root)
        for name in missing:
            print(f"error: README.md has no generated:{name} block", file=sys.stderr)
        return 1 if missing else 0
    if args.write_capabilities:
        write_capabilities(root)
        return 0
    if args.dead_code:
        return dead_code(root, args.json)
    if args.budget:
        budget_report(root, args.delta_base)
    findings = lint(root, args.budget)
    if args.json:
        print(json.dumps([{"path": path, "line": line, "rule": rule, "message": message} for path, line, rule, message in findings], indent=2))
    else:
        for path, line, rule, message in findings:
            print(f"{path}:{line}: {rule}: {message}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
