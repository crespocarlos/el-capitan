"""A fixture task's SPEC.md (`spec_doc`) and its recorded status: what `crew-task.py` would have logged had it moved
the spec there.

A task's `status:` must equal the newest gate-stamped TRANSITION in its PROGRESS.md (DRAFTING when there is none),
or `crew ls` shows it TAMPERED and every gate refuses it. A fixture that writes SPEC.md at another status records it
here: one gate-stamped `TRANSITION` line with no time, first in PROGRESS.md, so the task's activity is unchanged and
no later entry (a BLOCKED line) is ended by it, and PROGRESS.md takes the spec's modification time, so its age is
unchanged too.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

# A reviewer persona's reply that answered and found nothing: prose, then its crew-reply block.
ANSWERED = ('Nothing in my lane.\n\n```crew-reply\n{"assessment": {"word": "approve", "clause": "the change reads as intended"}, '
            '"findings": []}\n```\n')


def spec_doc(title: str, status: str | None = None, body: str = "", **keys: object) -> str:
    """A SPEC.md: YAML frontmatter with `keys` (`branch`, `tests`, ...) and `status` (None: no key), then `# <title>`
    and `body`."""
    meta = {**keys, **({} if status is None else {"status": status})}
    front = f"---\n{yaml.safe_dump(meta, sort_keys=False, width=10**6)}---\n\n" if meta else ""
    return f"{front}# {title}\n\n{body}"


def register_hooks(home: Path, files: dict[str, str]) -> None:
    """Write each harness's hooks file (`files`: harness -> path under `home`), registering el-capitan's launcher for it
    on one Stop entry, in the nested shape Claude Code and Codex use."""
    for harness, path in files.items():
        hooks = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f'"$HOME/.agent/bin/crew-hook.py" {harness} Stop'}]}]}}
        (home / path).parent.mkdir(parents=True, exist_ok=True)
        (home / path).write_text(json.dumps(hooks), encoding="utf-8")


def record_status(task: Path, status: str) -> Path:
    """Put `TRANSITION: (fixture) → <status token> [gate]` first in `task`'s PROGRESS.md; returns `task`."""
    token = status.split()[0].upper().rstrip("(:.,;") if status.strip() else ""
    progress = task / "PROGRESS.md"
    before = progress.read_text(encoding="utf-8") if progress.is_file() else ""
    progress.write_text(f"TRANSITION: (fixture) → {token or 'DRAFTING'} [gate]\n{before}", encoding="utf-8")
    spec = task / "SPEC.md"
    if spec.exists():
        stat = spec.stat()
        os.utime(progress, (stat.st_atime, stat.st_mtime))
    return task
