"""Install prunes session telemetry older than a month and keeps the review queue."""

from __future__ import annotations

import os
from pathlib import Path

from crew.core.memory.memory_inbox import REVIEW_QUEUE
from crew.core.memory.memory_maintenance import SESSION_KEEP_DAYS, prune_sessions

DAY = 86400


def touch(path: Path, age_days: float, now: float) -> None:
    path.write_text("{}\n", encoding="utf-8")
    os.utime(path, (now - age_days * DAY, now - age_days * DAY))


def test_old_telemetry_goes_and_recent_telemetry_and_the_queue_stay(tmp_path: Path) -> None:
    now = 1_800_000_000.0
    sessions = tmp_path / ".sessions"
    sessions.mkdir()
    touch(sessions / "old.jsonl", SESSION_KEEP_DAYS + 1, now)
    touch(sessions / "recent.jsonl", SESSION_KEEP_DAYS - 1, now)
    touch(sessions / REVIEW_QUEUE, SESSION_KEEP_DAYS + 90, now)
    assert prune_sessions(tmp_path, now) == 1
    assert {path.name for path in sessions.iterdir()} == {REVIEW_QUEUE, "recent.jsonl"}


def test_a_store_with_no_sessions_folder_prunes_nothing(tmp_path: Path) -> None:
    assert prune_sessions(tmp_path) == 0
