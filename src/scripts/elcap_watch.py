#!/usr/bin/env python3
"""Work across Claude Code, Codex and Cursor on one screen: what needs you, then each branch with its sessions, PR, review and tokens.

Read only: it starts, answers and merges nothing, and sends nothing but `gh` reads. `--once` prints the list and exits;
it is also what a pipe gets. `docs/watch.md` says what each harness can and cannot report.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from scripts.watch.listing import render
from scripts.watch.snapshot import Watch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="elcap watch", description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--once", action="store_true", help="print the list and exit")
    parser.add_argument("--all", action="store_true", help="print every task, not only the newest, and exit")
    args = parser.parse_args(argv)
    watch = Watch(Path.home())
    if not (args.once or args.all) and sys.stdin.isatty() and sys.stdout.isatty():
        from scripts.watch.screen import WatchScreen  # deferred: the plain list needs no Textual

        WatchScreen(watch).run()
        return 0
    try:
        print(render(watch.look(wait=True), shutil.get_terminal_size((160, 24)).columns, args.all))
    finally:
        watch.pulls.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
