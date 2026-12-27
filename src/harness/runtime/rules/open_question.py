"""The `open-question` rule (`contract.json`, `needs_you`): hands a session's question to a process of its own
(`harness.runtime.saved_questions`), which saves it for `elcap watch`. It works with phone alerts off and never answers
the question. A session that only stopped asks nothing, so nothing is saved for it: Cursor reports no more than that."""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from pathlib import Path

from harness.runtime.questions import ancestors, hand_over, processes, session_pid, size, started


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    if not event.get("tool"):
        return {}
    opened, asked = size(event.get("log")), time.time()
    pid = session_pid(ancestors(os.getppid(), processes()))
    given = {"event": event, "pid": pid, "born": started(pid) if pid else "", "opened": opened, "asked": asked}
    hand_over("harness.runtime.saved_questions", given, env, Path(env.get("HOME") or Path.home()))
    return {}
