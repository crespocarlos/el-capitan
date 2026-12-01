"""The rule of `hooks/builder-resume.sh`: whether an agent id has a saved builder report.

Usage: python -I -m crew.core.task.task_builder_resume <tasks root> <agent id>, on the installed venv (the hook copies
under ~/.agent/hooks import no `crew` module). Prints one line, or nothing:
  deny          a `builder_report` METRIC in some `<tasks root>/*/PROGRESS.md` names the id (a final or a part report);
  unread <path> no report names it, and that PROGRESS.md could not be read, so the answer is unknown.
Nothing means no report names it. Entries are read with `task_progress.metric`, the reader of what `append_metric` writes.
"""

from __future__ import annotations

import sys
from pathlib import Path

from crew.core.task.task_progress import BUILDER_REPORT, PROGRESS_FILE, metric, parse_entry


def verdict(tasks: Path, agent_id: str) -> str:
    unread = ""
    for progress in sorted(tasks.glob(f"*/{PROGRESS_FILE}")):
        try:
            text = progress.read_text(encoding="utf-8", errors="replace")
        except OSError:
            unread = unread or str(progress)
            continue
        for line in text.splitlines():
            event, given = metric(parse_entry(line))
            if event == BUILDER_REPORT and given.get("agent_id") == agent_id:
                return "deny"
    return f"unread {unread}" if unread else ""


if __name__ == "__main__":
    print(verdict(Path(sys.argv[1]), sys.argv[2]))
