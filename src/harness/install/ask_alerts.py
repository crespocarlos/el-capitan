"""install.sh's phone alert questions: with a channel (`harness.runtime.channels`) ready to send on this machine and no
`alerts` in ~/.agent/config.json yet, ask which to use and whose sessions may alert, and save the answers there. Each
question defaults to no, so an account whose content must stay on this machine is never listed by accident."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

from harness.install.install_blocks import config_dirs
from harness.runtime.channels import CHANNELS
from harness.runtime.config import shown
from lib.files import atomic_write, read_json_object
from lib.runtime import RuntimePaths

OTHERS = (("Codex", ".codex"), ("Cursor", ".cursor"))  # each harness beside Claude Code, and its config folder


def yes(question: str, ask: Callable[[str], str]) -> bool:
    while True:
        reply = ask(f"  {question} [y/N] ").strip().lower()
        if reply in ("y", "yes", "n", "no", ""):
            return reply.startswith("y")
        print("  Answer y or n.")


def pick(label: str, places: list[Path], home: Path, ask: Callable[[str], str]) -> Path | None:
    """The first of a channel's places the user accepts; its folder shows only when there are several."""
    for place in places:
        where = f" ({shown(place, home)})" if len(places) > 1 else ""
        if yes(f"{label} is set up{where}. Send phone alerts through it?", ask):
            return place
    return None


def answers(home: Path, folders: list[Path], ready: dict[str, list[Path]], ask: Callable[[str], str]) -> dict:
    """The `alerts` section the user's answers make: a place per accepted channel, and each folder they list."""
    picked = {name: pick(CHANNELS[name].LABEL, places, home, ask) for name, places in ready.items()}
    to = {name: shown(place, home) for name, place in picked.items() if place}
    claude = [("Claude Code" if len(folders) == 1 else f"Claude Code ({shown(folder, home)})", folder) for folder in folders]
    sources = [*claude, *((name, home / folder) for name, folder in OTHERS)] if to else []
    listed = [shown(folder, home) for name, folder in sources if yes(f"Alert for {name}?", ask)]
    return {"to": to if listed else {}, "from": listed}


def main(argv: list[str]) -> int:
    home, extra = Path(argv[0]), [word for word in argv[1:] if word != "--dry-run"]
    path = RuntimePaths.default(home).config
    try:
        config = read_json_object(path) if path.exists() else {}
    except ValueError as error:
        print(f"  phone alerts: not asked, because {error}", file=sys.stderr)
        return 0
    folders = config_dirs(home, extra)
    ready = {name: places for name, found in CHANNELS.items() if (places := found.find(folders, os.environ))}
    if "alerts" in config:
        used = config["alerts"].get("to") if isinstance(config["alerts"], dict) else None
        if unused := [CHANNELS[name].LABEL for name in ready if name not in (used or {})]:
            print(f"  Phone alerts do not use {', '.join(unused)}. To change that, edit `alerts` in {shown(path, home)}.")
        return 0
    if not ready:
        return 0
    if "--dry-run" in argv:
        print(f"  [dry-run] ask whether to send phone alerts through {', '.join(CHANNELS[name].LABEL for name in ready)}")
        return 0
    if not sys.stdin.isatty():
        return 0
    try:
        config["alerts"] = answers(home, folders, ready, input)
    except EOFError:  # the terminal closed: nothing was decided, so the next install asks again
        print()
        return 0
    atomic_write(path, json.dumps(config, indent=2) + "\n")
    state = f"on for {', '.join(config['alerts']['from'])}" if config["alerts"]["from"] else "off"
    print(f"  Phone alerts are {state}. To change that, edit `alerts` in {shown(path, home)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
