"""The `capture-reply` rule (`contract.json`, `subagent_stop`; `elcap review-findings capture`): saves a dispatched agent's
reply (a reviewer persona, the probe or the verifier) when the dispatch prompt carries the `elcap-review-out:` marker its
`.expect` nonce confirms. Never blocks. Each outcome is one line, in the answer's context and in
~/.agent/state/capture-reply.log. When the reply answers nothing, the command's `capture-continue:` line becomes, once per
dispatch, a followup (then the only answer). A crash is `failed (exit N)`."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path

from lib.runtime import RuntimePaths

TIMEOUT = 29  # seconds: the rule's contract timeout (30) less one, so the subprocess ends before the thread is abandoned


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    paths = RuntimePaths.default(Path(env.get("HOME") or Path.home()))
    log = paths.state / "capture-reply.log"
    harness = str(event.get("harness") or "") or "?"
    printed: list[str] = []
    followup = ""

    def say(line: str) -> None:
        printed.append(line)
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {harness} {line}\n")
        except OSError:
            pass

    def answer() -> dict:
        if followup:
            return {"followup": followup}
        return {"context": "\n".join(printed)} if printed else {}

    tool = paths.bin / "elcap"
    if not (tool.is_file() and tool.stat().st_mode & 0o111):
        say(f"capture-reply: {tool} missing; re-run install.sh")
        return answer()
    where = event.get("cwd")
    done = subprocess.run(
        [str(tool), "review-findings", "capture"],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=dict(env),
        cwd=where if isinstance(where, str) and where and Path(where).is_dir() else None,
        timeout=TIMEOUT,
        check=False,
    )
    for line in done.stdout.splitlines():
        if line.startswith("capture-reply: "):
            say(line)
        elif line.startswith("capture-continue: "):
            followup = line[len("capture-continue: ") :]
    if done.returncode:
        say(f"capture-reply: failed (exit {done.returncode})")
    return answer()
