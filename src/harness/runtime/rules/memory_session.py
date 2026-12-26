"""The `memory-session` rule (`contract.json`, `session_start`): the five memory units of this repository with the best
track record, as context, because agents told to call `mem_recall` mostly do not (16% of recorded sessions). The listing is
`elcap mem context --mode session`; the agent reads one unit in full with `mem_read`. Never blocks: a missing install, an
empty store, a failed listing or a compaction (the context survives it) adds nothing."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from lib.runtime import RuntimePaths

TIMEOUT = 9  # seconds: the rule's contract timeout (10) less one, so the subprocess ends before the thread is abandoned
HEADER = "Memory of this repository, best record first. Read one with mem_read; recall more with mem_recall."


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    if event.get("source") == "compact":
        return {}
    tool = RuntimePaths.default(Path(env.get("HOME") or Path.home())).bin / "elcap"
    if not (tool.is_file() and tool.stat().st_mode & 0o111):
        return {}
    where = event.get("cwd")
    try:
        done = subprocess.run(
            [str(tool), "mem", "context", "--mode", "session", "--limit", "5", "--max-chars", "700"],
            capture_output=True,
            text=True,
            env=dict(env),
            cwd=where if isinstance(where, str) and where and Path(where).is_dir() else None,
            timeout=TIMEOUT,
            check=False,
        )
    except OSError:
        return {}
    listing = done.stdout.rstrip("\n")
    if done.returncode or listing in ("", "memory: no relevant entries"):
        return {}
    return {"context": f"{HEADER}\n{listing}"}
