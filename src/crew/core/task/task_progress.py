"""The one owner of a task's PROGRESS.md: append and read entries, the BLOCKED, METRIC, usage, PR and status views.

An entry is `[<UTC stamp>] <KIND>: <body>` (`lib.files.utc_stamp`); legacy local stamps still parse. `stage_start`,
`stage_end`, `agent_end` and `cursor_stop` METRICs are validated here; `task_usage_totals` is the one token measure.
crew-task's gates end each status transition with `GATE_STAMP`; `recorded_status` is the status they last recorded
(`task_state` marks a spec that disagrees TAMPERED), and `step_refusal` is what `task-log --step` refuses.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from crew.core.task.task_status import ACCEPTED
from crew.core.task.task_status import head as state_head
from crew.lib.files import parse_stamp, utc_stamp
from crew.lib.markdown import blank_fences

STAGES = {"implement": "workers", "review": "personas"}
KEYS = ("stage_start", "stage_end")
AGENT_END = "agent_end"
BUILDER_REPORT = "builder_report"  # a builder run's report was saved: `agent_id` and `part` (its task range, or `final`)
BUILDER_HANDOFF = "builder_handoff"  # a bounded part recorded completed and remaining task ids
AGENT_COUNTS = ("tokens", "input", "output", "cache_read", "cache_write")
CURSOR_STOP = "cursor_stop"  # one Cursor `stop` payload's raw counts, with its conversation and generation ids
STOP_COUNTS = ("input", "output", "cache_read", "cache_write")
HARNESS_DEFAULT = "claude-code"  # an `agent_end` written before the `harness=` field
NEW_FIELDS = ("input", "output", "cache_write")  # an agent's new tokens: every summed count but the cache reads
UNSTAGED = "other"  # the stage of an `agent_end` with no `stage_start` before it
BLOCKED = "BLOCKED"  # the entry `crew-task.py blocked` writes; the task's status does not change
GATE_STAMP = "[gate]"  # ends every status transition crew-task writes; task-log --step refuses it
TARGET = re.compile(r"(?:→|->)\s*(\S+)")  # the state a TRANSITION body moves to (its first arrow)
ARROW = re.compile(r"→|->")
PROGRESS_FILE = "PROGRESS.md"
KINDS = ("TRANSITION", "METRIC", BLOCKED, "WORKTREE", "PR", "WARN", "SHIP", "TESTS")
# Audit, preference, PR, warning, ship-step and tests-amend lines never end a block (a stage_start does).
NEUTRAL = ("METRIC", "WORKTREE", "PR", "WARN", "SHIP", "TESTS")
# The one PR URL shape: read into a PR list, accepted by `mark-done`, kept from a `gh pr list` answer.
GITHUB_PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
ISSUE_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)")  # no `[` or `]`: a TUI link carries it
ISSUE_REF = re.compile(r"(?<![\w/])(?:([\w.-]+/[\w.-]+))?#(\d+)\b")


def fields(words: list[str]) -> dict[str, str]:
    return {k: v for k, _, v in (word.partition("=") for word in words if "=" in word)}


def metric(entry: Entry) -> tuple[str, dict[str, str]]:
    """The one METRIC reader: `(event, fields)` of a JSON entry, or of an `event key=value` line from before JSON
    (existing tasks' cost history); `("", {})` for any other entry."""
    if entry.kind != "METRIC":
        return "", {}
    if entry.body.startswith("{"):
        try:
            data = json.loads(entry.body)
        except ValueError:
            return "", {}
        return str(data.pop("event", "")), {key: str(value) for key, value in data.items() if key != "schema_version"}
    words = entry.body.split()
    return (words[0], fields(words)) if words else ("", {})


def validate(words: list[str]) -> str | None:
    """The problem with a metric payload, or None. Only the stage keys and `tokens_reported` are checked."""
    given = fields(words)
    tokens = given.get("tokens_reported")
    if tokens is not None and tokens != "unknown" and not tokens.isdigit():
        return f"tokens_reported must be a count or `unknown`, got {tokens!r}"
    if words and words[0] == AGENT_END:
        if "tokens" not in given:
            return "agent_end needs tokens=<n|unknown>"
        bad = [key for key in AGENT_COUNTS if key in given and not given[key].isdigit() and not (key == "tokens" and given[key] == "unknown")]
        return f"{bad[0]} must be a count, got {given[bad[0]]!r}" if bad else None
    if words and words[0] == CURSOR_STOP:
        bad = [key for key in STOP_COUNTS if not given.get(key, "").isdigit()]
        return f"{CURSOR_STOP} needs {bad[0]}=<n>" if bad else None
    if not words or words[0] not in KEYS:
        return None
    if given.get("stage") not in STAGES:
        return f"{words[0]} needs stage=<{'|'.join(STAGES)}>"
    if words[0] == "stage_end" and tokens is None:
        return "stage_end needs tokens_reported=<n|unknown>"
    for key in ("workers", "personas"):
        if key in given and not given[key].isdigit():
            return f"{key} must be a count, got {given[key]!r}"
    return None


def number(value: object) -> int:
    """A count field (a digit string or an int) as an int; anything else is 0."""
    text = str(value)
    return int(text) if text.isdigit() else 0


def new_tokens(counts: Mapping[str, object]) -> int:
    """An agent's new tokens: input + output + cache_write, each already summed over its calls."""
    return sum(number(counts.get(key, 0)) for key in NEW_FIELDS)


def sum_usage(items: list[Mapping[str, object]]) -> dict:
    """`new` and `cache_read` summed over `items` (None when no item knows it); approximate when any known `new` is."""
    news = [item["new"] for item in items if item["new"] is not None]
    reads = [item["cache_read"] for item in items if item["cache_read"] is not None]
    return {
        "new": sum(news) if news else None,
        "cache_read": sum(reads) if reads else None,
        "approximate": any(bool(item["approximate"]) for item in items if item["new"] is not None),
    }


def stage_usage(entries: list[Entry], start: datetime | None = None) -> dict[str, dict]:
    """Per stage: `new`, `cache_read`, `approximate`, `agents` (True when agents' entries counted), and `count`
    (agents, else the reported workers or personas) with its `noun`.

    A stage's agents (`agent_ends`: each id once) sum their `new_tokens` and `cache_read`. Each run of the stage (a
    `stage_start` to its `stage_end`) with no `agent_end` adds its `tokens_reported` as `new`, approximate (a final
    context, not a sum), with no cache reads. `start` keeps only the entries at or after it.
    """

    def kept(entry: Entry) -> bool:
        return start is None or (entry.at is not None and entry.at >= start)

    reported: dict[str, dict] = {}  # stage: the uncovered runs' summed `tokens_reported` and the last count
    covered: dict[str, bool] = {}  # stage: its current run has an `agent_end`
    current = UNSTAGED
    for entry in entries:
        event, given = metric(entry)
        stage, tokens = given.get("stage", ""), given.get("tokens_reported", "")
        if event == "stage_start" and stage in STAGES:
            current, covered[stage] = stage, False
        elif event == AGENT_END and given.get("tokens", "").isdigit():
            covered[current] = True
        elif event == "stage_end" and stage in STAGES and kept(entry):
            run = reported.setdefault(stage, {"new": None, "count": 0})
            run["count"] = number(given.get(STAGES[stage], 0)) or run["count"]
            if tokens.isdigit() and not covered.get(stage):
                run["new"] = (run["new"] or 0) + int(tokens)
            covered[stage] = False
    agents = [given for entry, given in agent_ends(entries) if kept(entry)]
    usage: dict[str, dict] = {}
    for stage in dict.fromkeys([*reported, *(agent["stage"] for agent in agents)]):
        mine = [agent for agent in agents if agent["stage"] == stage]
        run = reported.get(stage, {"new": None, "count": 0})
        items = [{"new": run["new"], "cache_read": None, "approximate": True}] if run["new"] is not None else []
        if mine:
            items.append(
                {"new": sum(new_tokens(agent) for agent in mine), "approximate": False, "cache_read": sum(number(agent.get("cache_read", 0)) for agent in mine)}
            )
        usage[stage] = {**sum_usage(items), "agents": bool(mine), "count": len(mine) if mine else run["count"], "noun": STAGES.get(stage, "workers")}
    return usage


def task_usage_totals(entries: list[Entry], start: datetime | None = None) -> dict:
    """One task's `{"new", "cache_read", "approximate"}`: its `stage_usage` summed, the one measure `crew ls --cost`,
    `crew ls --json`, `crew report` and the TUI show."""
    return sum_usage(list(stage_usage(entries, start).values()))


def agent_ends(entries: list[Entry], unknown: bool = False) -> list[tuple[Entry, dict[str, str]]]:
    """The one stage attribution of `agent_end` entries, for `crew ls --cost` and `crew report`: each agent's latest
    entry (one per `agent_id`; a resumed agent's later stop replaces its earlier one; an entry with no id counts
    alone), its fields with `stage`: the last `stage_start` before it, else `other`. Only entries with a token count,
    unless `unknown` (a Cursor subagent's `tokens=unknown` too)."""
    stage, latest = UNSTAGED, {}
    for index, entry in enumerate(entries):
        event, given = metric(entry)
        if event == "stage_start" and given.get("stage") in STAGES:
            stage = given["stage"]
        elif event == AGENT_END and (given.get("tokens", "").isdigit() or (unknown and given.get("tokens"))):
            key = given.get("agent_id") or f"#{index}"
            latest.pop(key, None)
            latest[key] = (entry, {**given, "stage": stage})
    return list(latest.values())


def resumes_after_report(entries: list[Entry], start: datetime | None = None) -> int:
    """Builder resumes after a report: every `agent_end` (each stop, unlike `agent_ends`) whose `agent_id` has a
    `builder_report` earlier in `entries`; only a builder's run writes one. `start` keeps the stops at or after it."""
    reported, count = set(), 0
    for entry in entries:
        event, given = metric(entry)
        agent_id = given.get("agent_id", "")
        if event == BUILDER_REPORT and agent_id:
            reported.add(agent_id)
        elif event == AGENT_END and agent_id in reported and (start is None or (entry.at is not None and entry.at >= start)):
            count += 1
    return count


def bounded_handoffs(entries: list[Entry]) -> list[dict[str, str]]:
    """The bounded builder handoffs since the latest implement `stage_start`, in PROGRESS order, with completed and
    remaining ids; a re-plan starts the stage again and drops the earlier ones."""
    found = []
    for entry in entries:
        event, given = metric(entry)
        if event == "stage_start" and given.get("stage") == "implement":
            found = []
        elif event == BUILDER_HANDOFF:
            found.append(given)
    return found


def issue_url(spec_text: str, repo: str, named: str = "") -> str:
    """The issue a spec names: its frontmatter `issue` (`named`: a URL, `#n` in `repo`, or `owner/repo#n`), else the
    first issue URL outside fences."""
    found = ISSUE_URL.search(named)
    if found:
        return found.group(0)
    ref = ISSUE_REF.search(named)
    if ref and (ref.group(1) or repo):
        return f"https://github.com/{ref.group(1) or repo}/issues/{ref.group(2)}"
    found = ISSUE_URL.search(blank_fences(spec_text))
    return found.group(0) if found else ""


@dataclass(frozen=True)
class Entry:
    at: datetime | None  # aware UTC; None for a line with no stamp
    kind: str  # one of KINDS, or "" for any other line
    body: str  # the text after `KIND: `, or the whole text
    text: str  # the line after its stamp


def parse_entry(line: str) -> Entry:
    """One line as an entry; a line with no readable stamp keeps its text and has no time."""
    at, text = None, line.strip()
    if text.startswith("[") and "] " in text:
        stamp, rest = text[1:].split("] ", 1)
        at = parse_stamp(stamp)
        text = rest if at else text
    kind, _, body = text.partition(": ")
    return Entry(at, kind, body, text) if kind in KINDS else Entry(at, "", text, text)


def read_text(task_dir: Path) -> str:
    """The raw file, or "" when it is missing or unreadable."""
    try:
        return (task_dir / PROGRESS_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def read_entries(task_dir: Path) -> list[Entry]:
    """Every non-blank line, in file order."""
    return [parse_entry(line) for line in read_text(task_dir).splitlines() if line.strip()]


def latest(task_dir: Path, entries: list[Entry] | None = None) -> datetime | None:
    """The newest stamped entry's time, legacy and UTC lines compared on one clock; `entries` when already read."""
    times = [entry.at for entry in (read_entries(task_dir) if entries is None else entries) if entry.at]
    return max(times) if times else None


def append_entry(task_dir: Path, kind: str, body: str) -> None:
    """Append one stamped `KIND: body` line; raises `FileNotFoundError` for a missing task directory."""
    if not task_dir.is_dir():
        raise FileNotFoundError(f"task_dir does not exist: {task_dir}")
    with (task_dir / PROGRESS_FILE).open("a", encoding="utf-8") as handle:
        handle.write(f"[{utc_stamp()}] {kind}: {body}\n")


def append_transition(task_dir: Path, transition: str) -> None:
    workflow = os.environ.get("CREW_WORKFLOW", "")
    crew = os.environ.get("CREW_MEMBER", "")
    suffix = ""
    if workflow or crew:
        step = transition.split("→", 1)[-1].strip()
        suffix = " " + json.dumps({"step": step, "workflow": workflow or None, "crew": crew or None}, separators=(",", ":"))
    append_entry(task_dir, "TRANSITION", transition + suffix)


def append_metric(task_dir: Path, payload: str) -> None:
    """The one METRIC writer: `event key=value ...` validated, appended as one JSON object (counts as numbers);
    raises `ValueError` naming an empty or invalid payload."""
    words = payload.split()
    problem = validate(words) if words else "empty payload"
    if problem:
        raise ValueError(problem)
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")  # the orchestrator's transcript, for the TUI's live tokens
    given = {**fields(words[1:]), **({"session": session} if words[0] == "stage_start" and session else {})}
    record = {"schema_version": 1, "event": words[0], **{key: int(value) if value.isdigit() else value for key, value in given.items()}}
    append_entry(task_dir, "METRIC", json.dumps(record, separators=(",", ":")))


def append_blocked(task_dir: Path, reason: str) -> None:
    """One `BLOCKED: <reason>` line; a reason spanning lines is collapsed to one."""
    append_entry(task_dir, BLOCKED, " ".join(reason.split()))


def pr_urls(task_dir: Path, entries: list[Entry] | None = None) -> list[str]:
    """The task's PR list, oldest first: every PR URL in a `PR:` entry or after `PR opened:`, once each.

    One store, two writers through `append_pr` and the DONE transition: `mark-done` writes `PR opened:
    <url>` in that transition and a `PR:` entry for a later PR, reconcile a `PR:` entry for a PR it
    found on the task's branch. `PR opened:` counts only in a transition or an untyped legacy line, so
    a BLOCKED reason that quotes one adds nothing. `entries` are the task's entries when the caller already read them.
    """
    found: list[str] = []
    for entry in read_entries(task_dir) if entries is None else entries:
        if entry.kind == "PR":
            text = entry.body
        elif entry.kind in ("TRANSITION", ""):
            text = entry.text.partition("PR opened:")[2]
        else:
            continue
        found.extend(url for url in (match.group(0) for match in GITHUB_PR_URL.finditer(text)) if url not in found)
    return found


def append_pr(task_dir: Path, url: str) -> bool:
    """Add `url` to the task's PR list; False when it is already there."""
    if url in pr_urls(task_dir):
        return False
    append_entry(task_dir, "PR", url)
    return True


def append_worktree(task_dir: Path, choice: str, marker: object) -> None:
    append_entry(task_dir, "WORKTREE", f"{choice} (asked once; recorded in {marker})")


def has_metric(task_dir: Path, event: str, **wanted: str) -> bool:
    """True when a METRIC entry is `event` with every field in `wanted`."""
    return any(found == event and wanted.items() <= given.items() for found, given in map(metric, read_entries(task_dir)))


def blocked_reason(task_dir: Path) -> str:
    """The reason of the last BLOCKED entry when no later entry ends it, else an empty string."""
    for entry in reversed(read_entries(task_dir)):
        if entry.kind in NEUTRAL and "stage_start" not in entry.body:
            continue
        return entry.body.strip() if entry.kind == BLOCKED else ""
    return ""


def status_target(text: str) -> str:
    """The status token a transition text moves to (its first arrow), or "" for a pipeline step or no arrow."""
    found = TARGET.search(text)
    token = state_head(found.group(1)) if found else ""
    return token if token in ACCEPTED else ""


def forged_transition(text: str, env: bool = False) -> str:
    """Why `task-log --step` refuses a transition text (or, with `env`, a `CREW_WORKFLOW`/`CREW_MEMBER` value, which
    may carry no arrow at all): the gate stamp, or a move to a status token; "" when it is a progress note."""
    if GATE_STAMP in text:
        return f"the {GATE_STAMP} stamp is written only by crew-task.py"
    if env and ARROW.search(text):
        return "an environment value carries an arrow"
    target = status_target(text)
    return (f"{target} is a status, and only crew-task.py's gates record a status (mark-approved, mark-implementing, mark-done)") if target else ""


def step_refusal(step: str) -> str:
    """Why `task-log --step` refuses this step: its text, else a `CREW_WORKFLOW`/`CREW_MEMBER` value; "" when none."""
    found = [forged_transition(step)]
    found += [f"{name}: {why}" for name in ("CREW_WORKFLOW", "CREW_MEMBER") if (why := forged_transition(os.environ.get(name, ""), env=True))]
    return next((why for why in found if why), "")


def transition_text(body: str) -> str:
    """A TRANSITION body without the JSON suffix `CREW_WORKFLOW`/`CREW_MEMBER` add (`append_transition`)."""
    stripped = body.rstrip()
    start = stripped.rfind(" {")
    if not stripped.endswith("}") or start < 0:
        return stripped
    try:
        json.loads(stripped[start + 1 :])
    except ValueError:
        return stripped
    return stripped[:start].rstrip()


def stamped(entry: Entry) -> bool:
    """A TRANSITION whose text, before any JSON suffix, ends with the gate stamp: a crew-task status move."""
    return entry.kind == "TRANSITION" and transition_text(entry.body).endswith(GATE_STAMP)


def recorded_status(entries: list[Entry]) -> tuple[str, bool]:
    """`(status, legacy)`: the status crew-task last recorded, "" for none (`task_state.recorded_state`: DRAFTING).

    Only a gate-stamped TRANSITION counts (`stamped`), its target read from the text before any JSON suffix. A task
    with no stamped line is legacy, from before the stamp: its status is the newest transition line, typed or untyped
    (as `pr_urls` reads them), that moves to a status token. `task_state.load` makes a task with a `.task-id` and no
    PROGRESS entries strict instead, so deleting the record never makes a task lenient.
    """
    gated = [entry for entry in entries if stamped(entry)]
    if gated:
        return status_target(transition_text(gated[-1].body)), False
    for entry in reversed(entries):
        target = status_target(transition_text(entry.body)) if entry.kind in ("TRANSITION", "") else ""
        if target:
            return target, True
    return "", True
