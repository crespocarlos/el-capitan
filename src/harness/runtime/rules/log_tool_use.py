"""The `log-tool-use` rule (`contract.json`, `post_tool`): minimal, local-only session telemetry, one JSON line per tool call
in `<memory>/.sessions/<session hash>.jsonl`. It never writes durable memory and never blocks a tool call."""

from __future__ import annotations

import datetime
import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

from lib import env as elcap_env
from lib.runtime import RuntimePaths


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    session_id = hashlib.sha256(str(event.get("session") or event.get("session_id") or "unknown").encode()).hexdigest()[:24]
    fields = event.get("input") or {}
    command = str(fields.get("command") or "")
    path = str(fields.get("file_path") or "")
    if command.startswith("git commit"):
        action = "commit"
    elif command.startswith("git push"):
        action = "push"
    elif command.startswith("gh pr "):
        action = "pull-request"
    elif path:
        action = "file-edit"
    else:
        action = "tool"
    record = {
        "ts": datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z"),
        "event": str(event.get("native") or "post_tool"),
        "tool": str(event.get("tool") or "unknown"),
        "action": action,
        "failure": event.get("failure") is True,
        "target": Path(path).name if path else action,
    }
    memory = elcap_env.read("MEMORY_DIR", environ=env)
    root = Path(memory) if memory else RuntimePaths.default(Path(env.get("HOME") or Path.home())).memory
    directory = root / ".sessions"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / f"{session_id}.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(record, sort_keys=True) + "\n")
    return {}
