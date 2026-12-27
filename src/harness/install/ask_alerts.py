"""install.sh's phone alert questions: with a Telegram bot in a Claude config folder and no `alerts` in
~/.agent/config.json yet, ask whether to use it and whose sessions may alert, and save the answers there. Each question
defaults to no, so an account whose content must stay out of Telegram is never listed by accident."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from harness.install.install_blocks import config_dirs
from harness.runtime.alert import bot
from harness.runtime.config import shown
from lib.files import atomic_write, read_json_object
from lib.runtime import RuntimePaths

OTHERS = (("Codex", ".codex"), ("Cursor", ".cursor"))  # each harness beside Claude Code, and its config folder
OFF = {"telegram": "", "from": []}


def bots(folders: list[Path], environ: Mapping[str, str]) -> list[Path]:
    """The folders that hold a bot ready to send: the plugin's own setting, then `channels/telegram` of each config folder."""
    named = environ.get("TELEGRAM_STATE_DIR", "")
    found = []
    for place in [*([Path(named).expanduser()] if named else []), *(folder / "channels" / "telegram" for folder in folders)]:
        try:
            bot(str(place))
        except ValueError:
            continue
        found.append(place)
    return list(dict.fromkeys(found))


def yes(question: str, ask: Callable[[str], str]) -> bool:
    while True:
        reply = ask(f"  {question} [y/N] ").strip().lower()
        if reply in ("y", "yes", "n", "no", ""):
            return reply.startswith("y")
        print("  Answer y or n.")


def answers(home: Path, folders: list[Path], ready: list[Path], ask: Callable[[str], str]) -> dict:
    """The `alerts` section the user's answers make: the first bot they accept, and each folder they list."""
    names = ["" if len(ready) == 1 else f" in {shown(place, home)}" for place in ready]
    chosen = next((place for place, name in zip(ready, names, strict=True) if yes(f"Found a Telegram bot{name}. Send phone alerts through it?", ask)), None)
    if chosen is None:
        return OFF
    claude = [("Claude Code" if len(folders) == 1 else f"Claude Code ({shown(folder, home)})", folder) for folder in folders]
    listed = [shown(folder, home) for name, folder in [*claude, *((name, home / folder) for name, folder in OTHERS)] if yes(f"Alert for {name}?", ask)]
    return {"telegram": shown(chosen, home), "from": listed} if listed else OFF


def main(argv: list[str]) -> int:
    home, extra = Path(argv[0]), [word for word in argv[1:] if word != "--dry-run"]
    path = RuntimePaths.default(home).config
    try:
        config = read_json_object(path) if path.exists() else {}
    except ValueError as error:
        print(f"  phone alerts: not asked, because {error}", file=sys.stderr)
        return 0
    folders = config_dirs(home, extra)
    if "alerts" in config or not (ready := bots(folders, os.environ)):
        return 0
    if "--dry-run" in argv:
        print("  [dry-run] ask whether to send phone alerts through your Telegram bot")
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
