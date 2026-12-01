"""`task-stats` (and `crew-ls.py --report`): what happened over a window, over the rows `ls_data` loads and filters.

Tasks opened (`created_at`, else the first PROGRESS entry) and closed (a `→ DONE` transition), verdicts of the tasks
active in the window, findings by label with the fixed rate (`<task>/review/outcomes.jsonl`, the last record per
fingerprint), the window's tokens over every task, DONE included, stage runs, agents and Cursor sessions (`task_cost`),
review run sizes, tool failures (`.sessions` telemetry), and `numbers`, whose one table the README and the TUI show.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from crew.core.review.review_vocabulary import PROBE_OUTCOMES
from crew.core.task.task_cost import agent_kinds, count_text, cursor_session_usage, kind_text, session_text, usage_text
from crew.core.task.task_gc import DEFAULTS, ConfigError, Places, load_config
from crew.core.task.task_progress import metric, read_entries, resumes_after_report, stage_usage, sum_usage, task_usage_totals
from crew.core.task.task_state import TaskState, head
from crew.core.task.vocabulary import TaskStatus
from crew.lib.cli import ToolError, checkout_root
from crew.lib.files import HOUR_MINUTES, MINUTE, parse_stamp

SINCE = re.compile(r"^(\d+)d$")
QUEUE = "review-queue.jsonl"
# Beside every number, where it comes from: the outcome rates are what the coordinating agent recorded, not reviewed
# by the owner one by one; rounds and tokens are PROGRESS METRIC lines.
SOURCE = "outcomes recorded by the coordinator agent"
ROUNDS_SOURCE = "review run METRIC lines in PROGRESS"
USAGE_SOURCE = "usage METRIC lines in PROGRESS"
MIN_N = 10  # a figure over fewer cases is null in the JSON and `—` in the table, with its n still listed
NO_REPO = "no repository"
RESUME_GUARD = "builder-resume"  # the hook rule that denies resuming a builder that reported (hooks/contract.json)
LABELS = {
    "fixed_rate": "fixed rate",
    "rejected_with_reason_rate": "rejected with a reason",
    "probe_backed_rate": "probe-backed",
    "review_rounds_per_pr": "review rounds per PR",
    "tokens_per_done_task": "tokens per DONE task",
}


class Decision(NamedTuple):
    """One finding's last recorded outcome; `probed` when its `probe` is one of `PROBE_OUTCOMES`."""

    label: str
    outcome: str
    reason: str
    probed: bool


def since_days(text: str) -> int:
    """`30d` as 30; a ValueError names the accepted form."""
    found = SINCE.match(text.strip())
    if not found:
        raise ValueError(f"--since takes a day count such as 30d, not {text!r}")
    return int(found.group(1))


def moment(text: object) -> datetime | None:
    """An aware time from a stamp, an ISO string, or an ISO string ending in `Z` (Python 3.9 reads none of those)."""
    if not isinstance(text, str):
        return None
    return parse_stamp(text) or (parse_stamp(text[:-1] + "+00:00") if text.endswith("Z") else None)


def in_window(at: datetime | None, start: datetime) -> bool:
    """True when `at` is known and not before `start`."""
    return at is not None and at >= start


def opened_at(r: TaskState, entries: list) -> datetime | None:
    found = moment(r.meta.get("created_at"))
    if found:
        return found
    stamped = [entry.at for entry in entries if entry.at]
    return min(stamped) if stamped else None


def closed_at(entries: list) -> datetime | None:
    done = [e.at for e in entries if e.kind == "TRANSITION" and e.at and re.search(r"(→|->)\s*DONE\b", e.body)]
    return max(done) if done else None


def stage_pairs(entries: list) -> tuple[list[dict], dict[str, tuple[datetime, dict]]]:
    """`stage_start`/`stage_end` matched per stage: the closed runs and the starts still open.

    A run is `{stage, at (its end), tokens (None when unreported), seconds (None without a start)}`;
    an open start is `{stage: (at, its METRIC fields)}`, the latest start of each stage.
    """
    opened: dict[str, tuple[datetime, dict]] = {}
    runs = []
    for entry in entries:
        event, given = metric(entry)
        if event not in ("stage_start", "stage_end") or not entry.at:
            continue
        stage = given.get("stage", "?")
        if event == "stage_start":
            opened[stage] = (entry.at, given)
            continue
        began = opened.pop(stage, None)
        tokens = given.get("tokens_reported", "")
        runs.append(
            {
                "stage": stage,
                "at": entry.at,
                "tokens": int(tokens) if tokens.isdigit() else None,
                "seconds": (entry.at - began[0]).total_seconds() if began else None,
            }
        )
    return runs, opened


def stage_runs(entries: list, start: datetime) -> list[dict]:
    """One record per `stage_end` in the window: stage, tokens (None when unreported), seconds since its start."""
    return [{key: run[key] for key in ("stage", "tokens", "seconds")} for run in stage_pairs(entries)[0] if run["at"] >= start]


def cursor_sessions(entries: dict, start: datetime | None) -> dict | None:
    """The Cursor session usage (`task_cost.cursor_session_usage`) since `start` (None: all), summed over the
    tasks' entries."""
    found = [used for used in (cursor_session_usage(rows, start) for rows in entries.values()) if used]
    if not found:
        return None
    return {key: sum(used[key] for used in found) for key in ("new", "cache_read", "stops", "conversations")}


def stage_totals(tasks: list[tuple[list[dict], dict[str, dict]]]) -> dict:
    """Per stage over `(stage runs, task_progress.stage_usage)` per task: runs, agents, tasks with no reported tokens,
    median duration, and the one measure (`sum_usage` of the tasks' stage usage: new tokens and cache reads)."""
    totals: dict[str, dict] = {}
    for runs, usage in tasks:
        for stage in {run["stage"] for run in runs} | set(usage):
            mine = [run for run in runs if run["stage"] == stage]
            used = usage.get(stage)
            total = totals.setdefault(stage, {"runs": 0, "agents": 0, "unreported": 0, "seconds": [], "usage": []})
            total["runs"] += len(mine)
            total["seconds"] += [run["seconds"] for run in mine if run["seconds"] is not None]
            total["usage"] += [used] if used else []
            total["agents"] += used["count"] if used and used["agents"] else 0
            total["unreported"] += 1 if mine and (used is None or used["new"] is None) else 0
    stages = {}
    for stage in sorted(totals):
        durations, usage = totals[stage].pop("seconds"), totals[stage].pop("usage")
        stages[stage] = {**totals[stage], **sum_usage(usage), "median_seconds": statistics.median(durations) if durations else None}
    return stages


def agent_totals(kinds: list[dict]) -> dict:
    """`{"<kind> (<harness>)": {kind, harness, runs, new (None: tokens unknown), cache_read, tool_calls, seconds}}` over
    each task's `task_progress.agent_kinds`, the costliest first and the agents with unknown tokens last."""
    totals: dict[tuple[str, str], dict] = {}
    for found in kinds:
        for key, data in found.items():
            mine = totals.setdefault(key, {"runs": 0, "new": None, "cache_read": 0, "tool_calls": 0, "seconds": 0.0})
            for field in ("runs", "cache_read", "tool_calls", "seconds"):
                mine[field] += data[field]
            if data["new"] is not None:
                mine["new"] = (mine["new"] or 0) + data["new"]
    ordered = sorted(totals.items(), key=lambda item: (item[1]["new"] is None, -(item[1]["new"] or 0), item[0]))
    return {f"{kind} ({harness})": {"kind": kind, "harness": harness, **data} for (kind, harness), data in ordered}


def review_runs(entries: list, start: datetime) -> list[dict]:
    """The `review run=` METRIC lines in the window, with their input and output byte counts."""
    runs = [given for e, (event, given) in ((e, metric(e)) for e in entries) if event == "review" and "run" in given and in_window(e.at, start)]
    return [{key: int(value) for key, value in given.items() if value.isdigit()} for given in runs]


def decisions(rows: list[TaskState], start: datetime) -> dict[tuple[str, str], Decision]:
    """`(task uuid, fingerprint) -> Decision` over the window's records, the last one per fingerprint."""
    decided: dict[tuple[str, str], Decision] = {}
    for r in rows:
        path = r.task / "review" / "outcomes.jsonl"
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            at = moment(record.get("ts")) if isinstance(record, dict) else None
            if at and at >= start and isinstance(record.get("fingerprint"), str):
                label, outcome = str(record.get("label") or "?"), str(record.get("outcome") or "?")
                probed = record.get("probe") in PROBE_OUTCOMES
                decided[(r.uuid, record["fingerprint"])] = Decision(label, outcome, str(record.get("reason") or "").strip(), probed)
    return decided


def findings(decided: dict[tuple[str, str], Decision]) -> dict[str, Counter]:
    """`{label: Counter(outcome)}` over `decisions`."""
    labels: dict[str, Counter] = {}
    for decision in decided.values():
        labels.setdefault(decision.label, Counter())[decision.outcome] += 1
    return labels


def quality_metrics(rows: list[TaskState], entries: dict, decided: dict, start: datetime) -> dict[str, float | int | None]:
    """Finished-task quality measures used by controlled baseline comparisons."""
    done = [row for row in rows if in_window(closed_at(entries[row.task]), start)]
    usages = [task_usage_totals(entries[row.task]) for row in done]
    known = [usage["new"] for usage in usages if usage["new"] is not None]
    reads = [usage["cache_read"] for usage in usages if usage["cache_read"] is not None]
    failed = sum(row.verdict.lower() == "block" for row in done)
    done_ids = {row.uuid for row in done}
    return {
        "finished_tasks": len(done),
        "new_tokens": sum(known) if known else None,
        "cache_read": sum(reads) if reads else None,
        "median_new_tokens": statistics.median(known) if known else None,
        "failed_task_rate": failed / len(done) if done else None,
        "findings_per_task": sum(uuid in done_ids for uuid, _ in decided) / len(done) if done else None,
    }


def numbers(rows: list[TaskState], entries: dict, decided: dict, start: datetime, now: datetime) -> dict[str, dict[str, dict]]:
    """Review in numbers per repository, never pooled: `{repo: {field: {value (None below MIN_N), definition, n, window, source}}}`."""
    window = f"{start:%Y-%m-%d} to {now:%Y-%m-%d}"
    ever = datetime.min.replace(tzinfo=UTC)
    datasets: dict[str, dict[str, dict]] = {}
    for repo in sorted({r.repo or NO_REPO for r in rows}):
        mine = [r for r in rows if (r.repo or NO_REPO) == repo]
        uuids = {r.uuid for r in mine}
        outcomes = [decision for (uuid, _), decision in decided.items() if uuid in uuids]
        done = [r for r in mine if in_window(closed_at(entries[r.task]), start)]
        reviewed = [(r, runs) for r in done if r.prs and (runs := len(review_runs(entries[r.task], ever)))]
        prs, rounds = sum(len(r.prs) for r, _ in reviewed), sum(runs for _, runs in reviewed)
        tokens = [used for used in (task_usage_totals(entries[r.task])["new"] for r in done) if used is not None]
        fixed = sum(1 for d in outcomes if d.outcome == "fixed")
        rejected = sum(1 for d in outcomes if d.outcome == "rejected" and d.reason)
        backed = sum(1 for d in outcomes if d.probed)

        def field(part: float, n: int, digits: int, definition: str, source: str = SOURCE) -> dict:
            value = round(part / n, digits) if n >= MIN_N else None
            return {"value": value, "definition": definition, "n": n, "window": window, "source": source}

        if outcomes or done:
            datasets[repo] = {
                "fixed_rate": field(fixed, len(outcomes), 3, "share of decided review findings recorded as fixed"),
                "rejected_with_reason_rate": field(rejected, len(outcomes), 3, "share of decided review findings rejected with a recorded reason"),
                "probe_backed_rate": field(backed, len(outcomes), 3, "share of decided review findings whose recorded outcome carries a probe outcome"),
                "review_rounds_per_pr": field(
                    rounds, prs, 1, "review runs per PR of the tasks with recorded review runs that reached DONE in the window", ROUNDS_SOURCE
                ),
                "tokens_per_done_task": field(
                    sum(tokens), len(tokens), 0, "new tokens over the whole life of each task with recorded usage that reached DONE in the window", USAGE_SOURCE
                ),
            }
    return datasets


def number_text(name: str, value: float | None) -> str:
    if value is None:
        return "—"
    if name.endswith("_rate"):
        return f"{round(100 * value)}%"
    return count_text(int(value)) if name == "tokens_per_done_task" else f"{value:g}"


def numbers_table(datasets: dict[str, dict[str, dict]]) -> list[str]:
    """The numbers as one Markdown table, the one rendering the README section and the TUI's cost view share."""
    lines = ["| Dataset | Number | Value | Definition | n | Window | Source |", "|---|---|---|---|---|---|---|"]
    for repo, fields in datasets.items():
        for name, data in fields.items():
            value = number_text(name, data["value"])
            lines.append(f"| {repo} | {LABELS[name]} | {value} | {data['definition']} | {data['n']} | {data['window']} | {data['source']} |")
    return lines


def tool_failures(memory: Path, start: datetime) -> dict:
    """Tool calls and failures per tool from the session telemetry in the window."""
    calls, failed = 0, Counter()
    sessions = memory / ".sessions"
    for path in sorted(sessions.glob("*.jsonl")) if sessions.is_dir() else []:
        if path.name == QUEUE or path.stat().st_mtime < start.timestamp():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            at = moment(record.get("ts")) if isinstance(record, dict) else None
            if at and at >= start:
                calls += 1
                failed[str(record.get("tool") or "?")] += 1 if record.get("failure") is True else 0
    return {"calls": calls, "failures": sum(failed.values()), "by_tool": {k: v for k, v in failed.most_common() if v}}


def guard_denials(agent: Path, rule: str, start: datetime) -> int:
    """The guard log's denials by `rule` in the window (`hooks/lib/hook.sh`: time, rule, harness, hash per line)."""
    try:
        text = (agent / "state" / "guard.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    rows = (line.split("\t") for line in text.splitlines())
    return sum(1 for row in rows if len(row) > 1 and row[1] == rule and in_window(moment(row[0]), start))


def gather(rows: list[TaskState], days: int, memory: Path | None = None, now: datetime | None = None) -> dict:
    """The report over `rows` (already filtered by repository) for the last `days` days."""
    now = now or datetime.now(UTC)
    start = now - timedelta(days=days)
    places = Places.here()
    memory = memory or places.memory
    entries = {r.task: read_entries(r.task) for r in rows}
    active = [r for r in rows if r.activity <= days]
    kinds = [agent_kinds(entries[r.task], start) for r in rows]
    usages = {r.task: stage_usage(entries[r.task], start) for r in rows}
    stages = stage_totals([(stage_runs(entries[r.task], start), usages[r.task]) for r in rows])
    decided = decisions(rows, start)
    labels = findings(decided)
    quality = quality_metrics(rows, entries, decided, start)
    reviews = [run for r in rows for run in review_runs(entries[r.task], start)]
    try:
        policy = load_config(places.agent)["gc"]
    except ConfigError:
        policy = DEFAULTS["gc"]
    retention = min(policy["archive_days"], policy["sessions_days"])
    return {
        "days": days,
        "since": start.strftime("%Y-%m-%d"),
        "retention_note": (
            f"tasks crew gc archived (after {policy['archive_days']} days) and session files it removed (after {policy['sessions_days']} days) are not counted"
        )
        if days > retention
        else "",
        "opened": sum(1 for r in rows if in_window(opened_at(r, entries[r.task]), start)),
        "closed": sum(1 for r in rows if in_window(closed_at(entries[r.task]), start)),
        "open_now": sum(1 for r in rows if head(r) != TaskStatus.DONE),
        "verdicts": dict(Counter(r.verdict.lower() if r.verdict != "?" else "none" for r in active).most_common()),
        "findings": {label: dict(counts) for label, counts in sorted(labels.items())},
        "tokens": sum_usage([used for usage in usages.values() for used in usage.values()]),  # = task_usage_totals
        "stages": stages,
        "agents": agent_totals(kinds),
        "cursor_sessions": cursor_sessions(entries, start),
        "reviews": {
            "runs": len(reviews),
            "in_bytes": sum(run.get("in_bytes", 0) for run in reviews),
            "out_bytes": sum(run.get("out_bytes", 0) for run in reviews),
        },
        "tools": tool_failures(memory, start),
        "builder_resumes": {
            "after_report": sum(resumes_after_report(entries[r.task], start) for r in rows),
            "denied": guard_denials(places.agent, RESUME_GUARD, start),
        },
        "quality": quality,
        "numbers": numbers(rows, entries, decided, start, now),
    }


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "duration unknown"
    minutes = round(seconds / MINUTE)
    return f"{minutes // HOUR_MINUTES}h {minutes % HOUR_MINUTES}m" if minutes >= HOUR_MINUTES else f"{minutes}m"


def rate(fixed: int, total: int) -> str:
    return f"{fixed} fixed ({round(100 * fixed / total)}%)" if total else "none"


def render(report: dict, scope: str) -> list[str]:
    """The report as one screen of text."""
    lines = [
        f"crew report: last {report['days']} days (since {report['since']}), {scope}",
        f"tasks: {report['opened']} opened, {report['closed']} closed, {report['open_now']} open now",
    ]
    verdicts = ", ".join(f"{k} {v}" for k, v in report["verdicts"].items()) or "none"
    lines.append(f"review verdicts (tasks active in the window): {verdicts}")
    total = sum(sum(c.values()) for c in report["findings"].values())
    fixed = sum(c.get("fixed", 0) for c in report["findings"].values())
    lines.append(f"findings decided: {total}, {rate(fixed, total)}")
    quality = report.get("quality", {})
    if quality:
        median, failed, findings = quality.get("median_new_tokens"), quality.get("failed_task_rate"), quality.get("findings_per_task")
        lines.append(
            "quality: "
            f"median new tokens/task {'—' if median is None else f'{median:g}'}, "
            f"failed-task rate {'—' if failed is None else f'{failed:.0%}'}, "
            f"decided findings/task {'—' if findings is None else f'{findings:.1f}'}"
        )
    for label, counts in report["findings"].items():
        lines.append(f"  {label:<16} {sum(counts.values()):>4}  {rate(counts.get('fixed', 0), sum(counts.values()))}")
    lines.append(f"tokens (last {report['days']} days, all tasks): {usage_text(report['tokens'])}")
    for stage, data in report["stages"].items():
        unreported = f" ({data['unreported']} unreported)" if data["unreported"] else ""
        tokens = f"new {count_text(data['new'], data['approximate'])}{unreported}"
        if data.get("agents"):
            tokens += f", cache reads {count_text(data['cache_read'])}, from {data['agents']} agent(s)"
        runs = "" if data.get("agents") and not data["runs"] else f"{data['runs']} run(s), "
        lines.append(f"stage {stage}: {runs}{tokens}, median {duration(data['median_seconds'])}")
    if not report["stages"]:
        lines.append("stages: no stage_end recorded in the window")
    for data in report.get("agents", {}).values():
        lines.append("  agent " + kind_text((data["kind"], data["harness"]), data).replace(") ", "): ", 1))
    if report.get("cursor_sessions"):
        lines.append(f"  {session_text(report['cursor_sessions'])}")
    reviews = report["reviews"]
    sizes = f"{reviews['in_bytes'] / 1e6:.1f} MB in, {reviews['out_bytes'] / 1e6:.1f} MB out"
    lines.append(f"review runs: {reviews['runs']}, {sizes}")
    tools = report["tools"]
    by_tool = ", ".join(f"{k} {v}" for k, v in tools["by_tool"].items())
    lines.append(f"tool failures (session telemetry, all repos): {tools['failures']} of {tools['calls']} calls" + (f" ({by_tool})" if by_tool else ""))
    resumes = report["builder_resumes"]
    lines.append(f"builder resumes after a report: {resumes['after_report']}")
    lines.append(f"{RESUME_GUARD} guard denials (all repos): {resumes['denied']}")
    if report.get("retention_note"):
        lines.append(f"note: the window is longer than the retention policy: {report['retention_note']}")
    if report.get("numbers"):
        lines += ["review in numbers:", *numbers_table(report["numbers"])]
    return lines


def task_stats(root: str, since: str = "30d", repo: str = "") -> dict:
    """What happened over a window: tasks opened and closed, verdicts, findings fixed, stage costs, tool failures, builder
    resumes after a report and the guard's denials of them (`builder_resumes`), and
    the review in numbers per repository (`numbers`: labelled fields with their definition, n, window and source; a
    figure over fewer than MIN_N cases is null and is not to be quoted).

    Args:
        root: the checkout `here` means
        since: the window, as Nd
        repo: OWNER/NAME, a comma list of names, here, or all (default: ls.repo of ~/.agent/config.json, else here)
    """
    from crew.core.task.ls_data import load_rows, repo_filter, select

    try:
        days, repos = since_days(since), repo_filter(repo or None, checkout_root(root))
    except ConfigError as error:
        raise ToolError("config", str(error), "scope", "fix ls.repo in ~/.agent/config.json or pass repo", 2) from error
    except ValueError as error:
        raise ToolError("usage", str(error), "since", exit=2) from error
    tasks = Places.here().tasks
    if not tasks.is_dir():
        raise ToolError("unavailable", f"no tasks directory {tasks}", "tasks", "run install.sh", 2)
    return gather(select(load_rows(tasks), repos, None), days) | {"scope": "repo " + ", ".join(sorted(repos)) if repos else "every repo"}
