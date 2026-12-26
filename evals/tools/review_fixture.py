"""Shared fixtures: a persona's accepted reply, and the hook registrations an install leaves under a fake HOME."""

from __future__ import annotations

import json
from pathlib import Path

ANSWERED = ('Nothing in my lane.\n\n```elcap-reply\n{"assessment": {"word": "approve", "clause": "the change reads as intended"}, '
            '"findings": []}\n```\n')


def register_hooks(home: Path, files: dict[str, str]) -> None:
    """Write each harness's hooks file (`files`: harness -> path under `home`), registering el-capitan's launcher for it
    on one Stop entry, in the nested shape Claude Code and Codex use."""
    for harness, path in files.items():
        hooks = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f'"$HOME/.agent/bin/elcap-hook.py" {harness} Stop'}]}]}}
        (home / path).parent.mkdir(parents=True, exist_ok=True)
        (home / path).write_text(json.dumps(hooks), encoding="utf-8")
