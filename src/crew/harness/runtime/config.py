"""`~/.agent/config.json`: `mcp` (the server names doctor looks for, empty by default) and `architecture` (any label,
its regex checked by `review_vocabulary.architecture_lines`, a doctor WARN). An unset key takes its default."""

from __future__ import annotations

import os
from pathlib import Path

from crew.harness.runtime.mcp_roles import NAMES_RULE, ROLES, server_names
from crew.lib.files import read_json_object

DEFAULTS = {"mcp": {role: [] for role in ROLES}, "architecture": {}}  # project-agnostic: the user names their own servers
OPEN_SECTIONS = frozenset({"architecture"})  # a section whose keys the user names
RULES = {"mcp": NAMES_RULE, "architecture": "a regular expression per label"}


class ConfigError(ValueError):
    """An unreadable or invalid `config.json`: the command names the file and exits 2."""


def valid(section: str, value: object) -> bool:
    """An `mcp` value is server names; an `architecture` label's value, a string."""
    return server_names(value) if section == "mcp" else isinstance(value, str)


def load_config(agent: Path) -> dict:
    """The defaults overlaid with `<agent>/config.json`; an unknown key or an invalid value is a ConfigError."""
    merged = {section: dict(values) for section, values in DEFAULTS.items()}
    path = agent / "config.json"
    if not path.exists():
        return merged
    try:
        data = read_json_object(path)
    except ValueError as error:
        raise ConfigError(str(error)) from error
    for section, given in data.items():
        if section not in DEFAULTS or not isinstance(given, dict):
            raise ConfigError(f"{path}: {section!r} is not one of {sorted(DEFAULTS)} as an object")
        for key, value in given.items():
            if (key not in DEFAULTS[section] and section not in OPEN_SECTIONS) or not valid(section, value):
                keys = "" if section in OPEN_SECTIONS else f"one of {sorted(DEFAULTS[section])}, "
                raise ConfigError(f"{path}: {section}.{key} must be {keys}{RULES[section]}")
            merged[section][key] = value
    return merged


def shown(path: Path, home: Path | None = None) -> str:
    """`path` with HOME (or `home`) written as `~`."""
    base, text = str(home or Path.home()), str(path)
    return "~" + text[len(base) :] if text.startswith(base + os.sep) else text
