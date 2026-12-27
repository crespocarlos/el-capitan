#!/usr/bin/env python3
"""Install health on one screen: links, hooks, blocks, auto-memory, agents, tools, gh, harnesses, MCP servers.

Read only, but `--mcp docs=a,b code_search=c` (owner only: the shell guard denies an agent), which writes the MCP role
map from registered servers (else exit 2), or any name with `--allow-unregistered`. Exit 0 healthy, 1 at least one
problem (each `FAIL` line names its fix); a `WARN` names something to do that breaks nothing, any other line is
information. The checks are `doctor_checks.py` and `doctor_mcp.py`;
the role map is `mcp` of `~/.agent/config.json` (`lib/config.py`'s defaults if invalid).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from harness.runtime import mcp_roles
from harness.runtime.config import ConfigError, load_config
from lib.runtime import RuntimePaths
from scripts.maintenance.doctor_checks import ROOT, Line, check_auto_memory, check_blocks, check_harness_files, check_hooks, check_links
from scripts.maintenance.doctor_env import check_alerts, check_architecture, check_environment, check_harnesses, check_hooks_ran, check_tools
from scripts.maintenance.doctor_mcp import check_elcap_servers, check_role_servers, repo_root


def set_roles(home: Path, words: list[str], allow_unregistered: bool) -> int:
    try:
        roles, unlisted = mcp_roles.set_roles(home, words, dict(os.environ), repo_root(Path.cwd()), allow_unregistered)
    except (OSError, ValueError) as error:
        print(f"elcap doctor --mcp: {error}", file=sys.stderr)
        return 2
    print("elcap doctor: MCP roles " + "; ".join(f"{role}: {', '.join(names) or 'none'}" for role, names in roles.items()))
    if unlisted:
        print(f"accepted with --allow-unregistered: {', '.join(unlisted)} ({mcp_roles.UNLISTED})")
    print("the agents re-render at the next session start, or run install.sh")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="elcap doctor", description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="skip `gh auth status`, the one network call")
    parser.add_argument("--mcp", nargs="+", metavar="ROLE=SERVERS", help="write the MCP role map (docs=a,b code_search=c) and exit")
    parser.add_argument("--allow-unregistered", action="store_true", help="with --mcp: accept a name no local config registers")
    args = parser.parse_args(argv)
    home = Path.home()
    if args.mcp:
        return set_roles(home, args.mcp, args.allow_unregistered)
    if not RuntimePaths.default(home).install_manifest.is_file():
        # Nothing to check: a list of failed checks would read as a broken install, not a missing one.
        print(f"elcap doctor: el-capitan is not installed for {home}. Run `bash install.sh` from the checkout (`bash install.sh --help` lists the options).")
        return 1
    lines = []
    mcp: dict | None
    try:
        config = load_config(RuntimePaths.default(home).agent)
        mcp = config["mcp"]
        lines += check_alerts(home, config["alerts"])
    except ConfigError as error:
        mcp = None
        lines.append(Line("FAIL", "config", f"{error}; fix the file"))
    lines += [
        *check_links(home),
        *check_hooks(home),
        *check_hooks_ran(home),
        *check_harness_files(home),
        *check_blocks(home),
        *check_auto_memory(home),
        *check_environment(home),
        *check_tools(sign_in=not args.offline),
        *check_harnesses(),
        *check_architecture(home, repo_root(Path.cwd())),
        *check_role_servers(home, mcp, Path.cwd(), dict(os.environ)),
        *check_elcap_servers(home, dict(os.environ)),
    ]
    print(f"elcap doctor: install from {ROOT}")
    print("\n".join(report(lines)))
    return 1 if any(line.level == "FAIL" for line in lines) else 0


def report(lines: list[Line]) -> list[str]:
    """The lines that need the user first (`FAIL`, then `WARN`), then the rest as information, and a last line that
    counts the first group."""
    fails, warns = ([line for line in lines if line.level == level] for level in ("FAIL", "WARN"))
    rest = [line for line in lines if line.level not in ("FAIL", "WARN")]
    shown = []
    for title, group in (("Needs you", [*fails, *warns]), ("Information", rest)):
        if group:
            shown += [f"{title}:", *(f"  {line.level:<4}  {line.area:<6}  {line.text}" for line in group)]
    todo = f"{len(warns)} {'thing' if len(warns) == 1 else 'things'} to do"
    if fails:
        also = f"; also {todo} (WARN)" if warns else ""
        return [*shown, f"{len(fails)} problem(s): fix each FAIL line, then run elcap doctor again{also}"]
    return [*shown, f"healthy, with {todo}: each WARN line says what" if warns else "healthy"]


if __name__ == "__main__":
    sys.exit(main())
