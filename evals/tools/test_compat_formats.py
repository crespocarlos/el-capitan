"""Stored METRIC lines written before Phase 5a (`key=value`) read as the JSON ones in every reader."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from crew.core.task.ls_report import review_runs, stage_pairs
from crew.core.task.task_cost import task_summary
from crew.core.task.task_progress import agent_ends, has_metric, read_entries, stage_usage

SPEC = importlib.util.spec_from_file_location("dispatch_stats", Path(__file__).resolve().parents[2] / "scripts" / "dev" / "dispatch_stats.py")
assert SPEC and SPEC.loader
STATS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STATS)

LINES = [
    ("2026-11-20T10:00:00Z", "stage_start stage=review"),
    ("2026-11-20T10:10:00Z", "agent_end agent=reviewer-adversarial agent_id=a1 tokens=9000 input=1000 output=2000 cache_read=3000 cache_write=4000"),
    ("2026-11-20T10:20:00Z", "review run=r1 bytes_in=500 bytes_out=200"),
    ("2026-11-20T10:30:00Z", "stage_end stage=review personas=1 tokens_reported=9000"),
]


def progress(task: Path, old: bool) -> Path:
    """PROGRESS.md with LINES as `key=value` (old) or as the JSON `append_metric` writes (new)."""
    def body(text: str) -> str:
        event, *pairs = text.split()
        fields = dict(pair.split("=", 1) for pair in pairs)
        return json.dumps({"schema_version": 1, "event": event, **{k: int(v) if v.isdigit() else v for k, v in fields.items()}})

    task.mkdir(parents=True)
    (task / "PROGRESS.md").write_text("".join(f"[{at}] METRIC: {text if old else body(text)}\n" for at, text in LINES), encoding="utf-8")
    return task


def readings(task: Path) -> tuple:
    entries = read_entries(task)
    ends = [given for _, given in agent_ends(entries)]
    pairs = [{k: v for k, v in run.items() if k != "at"} for run in stage_pairs(entries)[0]]
    line, lenses = STATS.run_entries(task, "r1")
    return (stage_usage(entries), ends, pairs, review_runs(entries, entries[0].at), line, [given for _, given in lenses],
            has_metric(task, "review", run="r1"), task_summary(task))


def test_old_metric_lines_read_as_the_json_ones_in_every_reader(tmp: Path) -> None:
    old, new = readings(progress(tmp / "old", True)), readings(progress(tmp / "new", False))
    assert old == new, (old, new)
    assert old[6] and "review: 1 personas, new 7k" in old[7], old  # the review line is found and the cost line counts the agent
