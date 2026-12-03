#!/usr/bin/env python3
"""The crew TUI (`crew_tui`): its view model over seeded task directories, the GitHub facts from one stubbed
`gh` call, the runs ledger, `--once` without Textual, pilot tests and per-tab snapshots (Textual and the snapshot
plugin come with the `tui` dependency group), and one status move run for real against a temp task.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from task_fixture import record_status, spec_doc

from crew.core.memory.memory_claude import default_config_dirs
from crew.core.review.review_records import append_run, open_run, read_runs
from crew.core.task.task_gc import old_lines
from crew.core.task.task_progress import append_metric
from crew.core.task.workflow_state import WORKER_STALE_SECONDS
from crew.harness.install_blocks import config_dirs
from crew.scripts import crew_task
from crew_tui import tui_model, tui_runs, tui_views
from crew_tui.tui_github import Facts, fetch, landed, pr_cell, query
from crew_tui.tui_model import Caches, Filters, collect, live_tick, parse_filter
from crew_tui.tui_views import CREW_TASK, SHIPPED_NOTE, STALE_NOTE, expanded, moves

if TYPE_CHECKING:
    from textual.app import App
    from textual.pilot import Pilot

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TUI_SRC = ROOT / "tui" / "src"

NOW = time.time()
HOUR = 3600


def stamp(hours_ago: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - hours_ago * HOUR))


ISSUE = "https://github.com/acme/widgets/issues/12"
PR = "https://github.com/acme/widgets/pull/{}"


def agent_end(agent_id: str, new: int, cache_read: int) -> str:
    """An `agent_end` METRIC whose new tokens (input + output + cache_write) total `new`."""
    return (f"METRIC: agent_end agent=crew-builder agent_id={agent_id} tokens=99000 input=10 output=990 "
            f"cache_read={cache_read} cache_write={new - 1000}")


WORKERS = {"T3": ("fresh", 600), "T4": ("old", 7 * HOUR)}  # task: (tree, seconds since its worker started)


def seed(home: Path) -> Path:
    """Tasks: running with an issue and a PR, blocked with a dead stage, stale under a live worker, done with two PRs
    and a worker past the stale age. Tokens: 259k from an agent, `-`, ~259k reported, 1.1M from agents."""
    tasks = home / ".agent" / "tasks"
    specs = (
        ("T1", "running", "IMPLEMENTING", "acme/widgets", f"Issue: {ISSUE}\n\n- [x] a\n- [ ] b\n",
         [(5, "METRIC: stage_start stage=review"), (4.5, agent_end("a1", 259_000, 401_000)),
          (4, "METRIC: stage_end stage=review"),
          (2, f"PR: {PR.format(9)}"), (0.1, "METRIC: stage_start stage=implement workers=2")]),
        ("T2", "blocked", "APPROVED", "acme/gadgets", "",
         [(8, "METRIC: stage_start stage=review"), (1, "BLOCKED: waiting for keys")]),
        ("T3", "idle", "IMPLEMENTING", "acme/widgets", "",
         [(20 * 24 + 1, "METRIC: stage_end stage=implement workers=1 tokens_reported=259000"),
          (20 * 24, "TRANSITION: APPROVED → IMPLEMENTING")]),
        ("T4", "shipped", "DONE", "acme/widgets", "",
         [(50, "METRIC: stage_start stage=review"), (49.5, agent_end("a4", 600_000, 1000)),
          (49.4, agent_end("a5", 500_000, 2000)), (49, f"PR opened: {PR.format(7)}"), (49, f"PR: {PR.format(8)}")]),
    )
    for uuid, slug, status, repo, body, progress in specs:
        task = tasks / uuid
        task.mkdir(parents=True)
        (task / "SPEC.md").write_text(spec_doc(slug, status, body, **({"branch": "feat/gadgets"} if uuid == "T2" else {})))
        (task / ".task-id").write_text(json.dumps({"schema_version": 1, "slug": slug, "repo_remote_url": f"git@github.com:{repo}.git"}))
        (task / "PROGRESS.md").write_text("".join(f"[{stamp(h)}] {line}\n" for h, line in progress))
        record_status(task, status)
        old = NOW - max(h for h, _ in progress) * HOUR
        for path in task.iterdir():
            os.utime(path, (old, old))
    return tasks


def hold(home: Path) -> None:
    """Record the `WORKERS` in their tasks' `.task-id`, as a dispatch does (the snapshots show none)."""
    for uuid, (tree, age) in WORKERS.items():
        (home / tree).mkdir(exist_ok=True)
        meta = home / ".agent" / "tasks" / uuid / ".task-id"
        worker = {"scope": {"status": "running", "tasks": ["T1"]}, "worker": {"tree": str(home / tree), "started": int(NOW - age)}}
        meta.write_text(json.dumps({**json.loads(meta.read_text()), "schema_version": 1, **worker}))


@pytest.fixture
def home(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp))
    monkeypatch.delenv("CREW_MEMORY_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)  # no transcript outside the temp home is read
    monkeypatch.chdir(tmp)
    seed(tmp)
    return tmp


def views(home: Path, filters: Filters, facts: Facts | None = None) -> dict:
    hold(home)
    return collect(home / ".agent" / "tasks", filters, facts, here=lambda: {}, now=NOW)[0]


def pr_item(number: int, state: str, head: str, ci: str = "SUCCESS", review: str | None = None) -> dict:
    """A PR as the GraphQL query returns it, into `main`."""
    return {"number": number, "state": state, "isDraft": False, "reviewDecision": review, "updatedAt": "2026-11-27T10:00:00Z",
            "mergedAt": "2026-11-27T10:00:00Z" if state == "MERGED" else None, "title": f"change {number}", "headRefName": head,
            "baseRefName": "main", "mergeCommit": {"oid": "abc"} if state == "MERGED" else None,
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": ci}}}]}}


SEEDED = {ISSUE: {"state": "OPEN", "title": "widgets break"}, PR.format(9): pr_item(9, "OPEN", "feat/run", "FAILURE", "APPROVED"),
          PR.format(7): pr_item(7, "MERGED", "fix/a"), PR.format(8): pr_item(8, "MERGED", "fix/b")}


def github(items: dict[str, dict], calls: list[str]) -> Callable[[str], tuple[int, str]]:
    """A stub for `gh api graphql`: answers the query for `items`' URLs with them, each repository's default `main`."""
    def run(text: str) -> tuple[int, str]:
        calls.append(text)
        data: dict = {}
        for (repo, alias), url in query(list(items))[1].items():
            data.setdefault(repo, {"defaultBranchRef": {"name": "main"}})[alias] = items[url]
        return 0, json.dumps({"data": data})
    return run


def facts_of(items: dict[str, dict]) -> Facts:
    return fetch(list(items), Facts(), github(items, []), now=NOW)


@pytest.mark.parametrize("config,filters,slugs", [
    (None, Filters(), ["blocked", "running", "idle"]),  # BLOCKED needs you: pinned first
    (None, Filters(repo="widgets"), ["running", "idle"]),
    ("acme/gadgets", Filters(), ["blocked"]),  # ls.repo is the scope when no repo is given
    ("acme/gadgets,acme/widgets", Filters(), ["blocked", "running", "idle"]),  # ls.repo takes a comma list too
    ("acme/gadgets", Filters(repo="all"), ["blocked", "running", "idle"]),  # --repo wins
    ("acme/gadgets", Filters(repo="here"), ["blocked", "running", "idle"]),  # here: the cwd's, none outside a repo
    (None, Filters(text=("idle",)), ["idle"]),  # a filter word
])
def test_ongoing_order_and_scope(home: Path, config: str | None, filters: Filters, slugs: list[str]) -> None:
    """Ongoing never shows DONE; the summary shows every task, DONE included, newest first."""
    if config:
        (home / ".agent" / "config.json").write_text(json.dumps({"ls": {"repo": config}}))
    found = views(home, filters)
    assert [row[1] for row in found["ongoing"].rows] == slugs
    assert found["ongoing"].rows[0][0] == ("! APPROVED" if slugs[0] == "blocked" else "IMPLEMENTING")
    newest = [slug for slug in ("blocked", "running", "shipped", "idle") if slug in slugs or (slug == "shipped" and "running" in slugs)]
    assert [row[0] for row in found["summary"].rows] == newest


@pytest.mark.parametrize("slug,cells,links", [
    ("running", ("#12 ●open", "#9 ●open CI✗ approved", "1/2", "running implement", "-", "259k", ""), {"ISSUE": ISSUE, "PR": PR.format(9)}),
    ("blocked", ("-", "-", "-", "idle 0d", "-", "-", "BLOCKED: waiting for keys"), {}),
    ("idle", ("-", "-", "-", "running implement", "-", "~259k", "stale"), {}),
])
def test_ongoing_cells(home: Path, slug: str, cells: tuple, links: dict) -> None:
    """ISSUE and PR with their GitHub state, PROGRESS, ACTIVITY (a fresh stage, a live lock, a dead stage), LIVE,
    TOKENS (agents' new tokens, none, a `tokens_reported` as `~`), NOTE."""
    view = views(home, Filters(), facts_of(SEEDED))["ongoing"]
    index = [row[1] for row in view.rows].index(slug)
    assert view.header[3:] == ("ISSUE", "PR", "PROGRESS", "ACTIVITY", "LIVE", "TOKENS", "NOTE")
    assert (view.rows[index][3:], view.links[index]) == (cells, links)


def test_summary_rows_and_pr_children(home: Path) -> None:
    """One row per task, newest first, one compact cell per PR (newest first); several PRs expand into child rows,
    each selectable with its own PR link; before the first GitHub read every cell waits with `…`."""
    view = views(home, Filters(), facts_of(SEEDED))["summary"]
    shipped = [row[0] for row in view.rows].index("shipped")
    assert view.rows[shipped][2:] == ("DONE", "-", "#8 ✓merged landed  #7 ✓merged landed")
    opened = expanded(view, {view.keys[shipped]})
    assert opened.rows[shipped][0] == "▾ shipped" and opened.rows[shipped + 1:shipped + 3] == [
        ("  └ change 8", "fix/b", "", "", "#8 ✓merged landed"), ("  └ change 7", "fix/a", "", "", "#7 ✓merged landed")]
    assert opened.links[shipped + 1] == {"PR": PR.format(8)} and opened.moves[shipped + 1] == []
    assert views(home, Filters())["summary"].rows[shipped][4] == "#8 …  #7 …"


PROGRAM = """---
status: IMPLEMENTING
---

# program

## Acceptance criteria
### Closing
- [ ] z

### Phase 1: hotfixes (`fix/one`)
- [x] a
- [x] b

### Phase 2: views (`feat/two`)
- [x] c
- [ ] d

### Phase 3: later `x` work (`feat/three`)
- [ ] e

### Phase 3b: live checks (owner, 2026-11-28: "everything must work")
- [ ] f

## Tasks
- [ ] T0

**Phase 1** (PR `fix/one`)
- [x] T1

**Phase 3b** (PRs `fix/live`, then `feat/everywhere`; gates later merges)
- [ ] T2
"""

PROGRAM_PRS = {PR.format(20): pr_item(20, "MERGED", "fix/one"), PR.format(21): pr_item(21, "OPEN", "feat/two", "PENDING"),
               PR.format(22): pr_item(22, "OPEN", "feat/everywhere", "PENDING")}


def program(home: Path) -> Path:
    """A task whose spec has phases, with a PR for phases 1, 2 and 3b's second branch."""
    task = home / ".agent" / "tasks" / "T6"
    task.mkdir()
    (task / "SPEC.md").write_text(PROGRAM)
    (task / ".task-id").write_text(json.dumps({"schema_version": 1, "slug": "program", "repo_remote_url": "git@github.com:acme/widgets.git"}))
    (task / "PROGRESS.md").write_text("".join(f"[{stamp(1)}] PR: {PR.format(n)}\n" for n in (20, 21, 22)))
    record_status(task, "IMPLEMENTING")
    return task


def test_phases_count_tasks_and_criteria_in_one_unit(home: Path) -> None:
    """Each phase row counts its `### Phase` criteria plus its `**Phase**` task group, and maps to the task's PRs by
    branch; a heading with no branch and a group naming several gets a row; `other` holds the rest, so the task row's
    bar is the sum of the rows; a task appended under a phase moves that phase's count on the next read."""
    task = program(home)
    items = {**SEEDED, **PROGRAM_PRS}

    def read() -> tuple[tuple[str, ...], list[tuple]]:
        view = views(home, Filters(), facts_of(items))["ongoing"]
        row = [r[1] for r in view.rows].index("program")
        return view.rows[row], [(c.cells[1], c.cells[2], c.cells[4], c.cells[5], c.newest_pr) for c in view.children[view.keys[row]]]

    parent, children = read()
    assert (parent[4], parent[5]) == ("phase 2/4", "████░░░░░░ 40%  4/10")
    assert children == [
        ("  └ Phase 1: hotfixes", "fix/one", "#20 ✓merged landed", "█████ 3/3", PR.format(20)),
        ("  └ Phase 2: views", "feat/two", "#21 ●open CI…", "██░░░ 1/2", PR.format(21)),
        ("  └ Phase 3: later `x` work", "feat/three", "-", "░░░░░ 0/1", ""),
        ("  └ Phase 3b: live checks", "fix/live, feat/everywhere", "#22 ●open CI…", "░░░░░ 0/2", PR.format(22)),
        ("  └ other", "-", "-", "░░░░░ 0/2", "")]
    counts = [tuple(map(int, child[3].split()[-1].split("/"))) for child in children]
    assert [sum(column) for column in zip(*counts, strict=True)] == [4, 10], "the parent is the sum of its rows"
    spec = task / "SPEC.md"
    spec.write_text(spec.read_text().replace("- [x] T1\n", "- [x] T1\n- [ ] T1.1\n"))
    parent, children = read()
    assert (parent[5], children[0][3]) == ("████░░░░░░ 36%  4/11", "████░ 3/4")


@pytest.mark.parametrize(("tasks", "progress", "rows"), [
    ("", "-", [("  └ Phase 1: core", "-")]),  # phases but no checkbox yet: no division by zero
    ("### Phase 1: notes\n**Phase 1**\n- [ ] T1\n", "░░░░░░░░░░ 0%  0/1", [("  └ Phase 1: core", "░░░░░ 0/1")]),  # counted once
])
def test_phase_rows_on_edge_specs(home: Path, tasks: str, progress: str, rows: list[tuple[str, str]]) -> None:
    """A `### Phase` section counts as criteria only under `## Acceptance criteria`, so a task group under a `### Phase`
    heading in `## Tasks` counts once and `other` stays empty; a phased spec with no checkbox reads `-`."""
    task = home / ".agent" / "tasks" / "T6"
    task.mkdir()
    (task / "SPEC.md").write_text(f"---\nstatus: IMPLEMENTING\n---\n\n# edge\n\n## Acceptance criteria\n### Phase 1: core (`feat/core`)\n\n## Tasks\n{tasks}")
    (task / ".task-id").write_text(json.dumps({"schema_version": 1, "slug": "edge", "repo_remote_url": "git@github.com:acme/widgets.git"}))
    record_status(task, "IMPLEMENTING")
    view = views(home, Filters())["ongoing"]
    row = [r[1] for r in view.rows].index("edge")
    assert view.rows[row][5] == progress
    assert [(c.cells[1], c.cells[5]) for c in view.children[view.keys[row]]] == rows


def test_github_facts_one_batched_call_partial_and_offline(home: Path) -> None:
    """N PRs and an issue across two repositories are one `gh` call. A partial read (one repository null, GraphQL's
    error, exit 1) keeps that repository's cached facts and shows the error; a failed read keeps every fact; with no
    facts the cells show `…` before the first read and `?` offline."""
    other = "https://github.com/acme/gadgets/pull/3"
    items = {**SEEDED, other: pr_item(3, "OPEN", "x")}
    calls: list[str] = []
    facts = fetch(list(items), Facts(), github(items, calls), now=NOW)
    assert len(calls) == 1 and calls[0].count("repository(") == 2 and calls[0].count("pullRequest(") == 4
    answer = json.loads(github(items, [])(calls[0])[1])
    answer["data"]["r0"], answer["errors"] = None, [{"message": "Could not resolve to a Repository"}]
    partial = fetch(list(items), facts, lambda text: (1, json.dumps(answer)), now=NOW + 60)
    assert partial.prs == facts.prs and (partial.fetched_at, partial.error) == (NOW + 60, "Could not resolve to a Repository")
    assert tui_model.freshness(partial, NOW + 60) == "GitHub 0m ago (Could not resolve to a Repository)"
    offline = fetch(list(items), facts, lambda text: (1, "error connecting to api.github.com"))
    assert (offline.prs, offline.fetched_at, offline.error) == (facts.prs, NOW, "error connecting to api.github.com")
    assert tui_model.freshness(offline, NOW + 7200) == "GitHub 2h ago (error connecting to api.github.com)"
    assert [pr_cell(other, f) for f in (Facts(), Facts(error="offline"))] == ["#3 …", "#3 ?"]


def test_landed_reads_each_repository_clone(home: Path) -> None:
    """Launched from a third directory, a PR merged into a landing base is landed when its own repository's clone
    names that base, and `landed? (repo not local)` with no clone; an empty defaultBranchRef takes the base."""
    clones = {}
    for name in ("widgets", "gadgets"):
        repo = home / "clones" / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", f"git@github.com:acme/{name}.git"], check=True)
        (repo / "AGENTS.md").write_text("landing_bases: release\n")
        clones[f"acme/{name}"] = repo
    items = {f"https://github.com/acme/{name}/pull/1": {**pr_item(1, "MERGED", "x"), "baseRefName": "release"} for name in ("widgets", "gadgets", "other")}
    facts = fetch(list(items), Facts(), github(items, []), now=NOW, clones=clones)
    assert [pr_cell(url, facts) for url in items] == ["#1 ✓merged landed", "#1 ✓merged landed", "#1 ✓merged landed? (repo not local)"]
    assert landed({"number": 1, "state": "MERGED", "base": "release"}, PR.format(1), "", None) == "yes"


def restamp(ledger: Path, stamps: dict[str, str]) -> None:
    """Give every line of each run in `stamps` (run id to `at`) that stamp."""
    lines = [json.loads(line) for line in ledger.read_text().splitlines()]
    ledger.write_text("".join(json.dumps({**line, "at": stamps.get(line["id"], line["at"])}, separators=(",", ":")) + "\n" for line in lines))


def test_runs_ledger_lists_standalone_runs_and_gc_prunes_it(runs_ledger: Path, tmp: Path) -> None:
    """Standalone runs newest first with their recorded target and own report, one row per resolve; gc prunes by stamp."""
    resolve, reviews = "resolve acme/widgets#6", tmp / "reviews"
    own, shared, from_home = reviews / "widgets" / "1", reviews / "el-capitan" / "2", reviews / "kibana" / "3"
    append_run("/t/T1/review/2", "start", kind="review", mode="self", target="widgets", task="/t/T1")
    append_run(f"{resolve}@1", "start", kind="resolve", target="acme/widgets#6")
    append_run(open_run(resolve), "end", outcome="done")
    append_run(f"{resolve}@2", "start", kind="resolve", target="acme/widgets#6")
    append_run(str(own), "start", kind="review", mode="self", target=str(tmp / "widgets"), task="")
    append_run(str(own), "end", outcome="PASS", report=str(own / "REVIEW.md"))
    append_run(str(shared), "start", kind="review", mode="pr", target="acme/el-capitan#5", task="")
    append_run(str(shared), "end", outcome="WARN", report=str(shared.parent / "REVIEW.md"))
    append_run(str(from_home), "start", kind="review", mode="self", target=str(Path.home()), task="")
    restamp(runs_ledger, {f"{resolve}@1": stamp(8)})
    view = tui_views.runs_view([], tui_views.Snapshot({}, [], NOW, runs=read_runs()))
    assert [row[:2] for row in view.rows] == [("review self", "kibana"), ("review pr", "acme/el-capitan#5"), ("review self", "widgets"),
                                              ("resolve pr", "acme/widgets#6"), ("resolve pr", "acme/widgets#6")]
    assert [row[4] for row in view.rows[1:3]] == ["WARN · https://github.com/acme/el-capitan/pull/5", f"PASS · {own / 'REVIEW.md'}"]
    assert view.links[1:3] == [{"PR": "https://github.com/acme/el-capitan/pull/5"}, {"REPORT": (own / "REVIEW.md").as_uri()}]
    kept, dropped = old_lines(runs_ledger, NOW - 7 * HOUR)
    assert (len(dropped), len(kept)) == (2, 7)


@pytest.mark.parametrize("quiet_minutes,ended,live,seen,state", [
    (5, False, False, True, "running"),  # its directory moved within WINDOW
    (90, False, True, True, "running"),  # a live agent of it
    (20, False, False, True, "stopped (no finish)"),  # its agents were seen, none is live: stopped past WINDOW
    (5 * 60, False, False, False, "quiet 5h"),  # no agent to see (a resolve, a Cursor review): quiet up to 6 h
    (7 * 60, False, False, False, "stopped (no finish)"),  # then stopped
    (7 * 60, True, False, False, "done"),
    (7 * 60, True, True, True, "done"),
])
def test_a_run_is_running_quiet_stopped_or_done(runs_ledger: Path, tmp: Path, quiet_minutes: int, ended: bool, live: bool, seen: bool,
                                                state: str) -> None:
    """A run with no end is running while an agent of it is live or its review directory moved within WINDOW; past that
    it is stopped at once when its agents were seen, else quiet up to LOCK_STALE_SECONDS, then stopped."""
    review = tmp / "reviews" / "widgets" / "1"
    review.mkdir(parents=True)
    (review / "adversarial.out.md").write_text("reply\n")
    os.utime(review / "adversarial.out.md", (NOW - quiet_minutes * 60,) * 2)
    append_run(str(review), "start", kind="review", mode="self", target="widgets", task="")
    if ended:
        append_run(str(review), "end", outcome="PASS", report=str(review / "REVIEW.md"))
    restamp(runs_ledger, {str(review): stamp(8)})
    assert tui_runs.run_state(read_runs()[0], NOW, live, seen) == state


def test_runs_lists_the_present_and_history_every_run(runs_ledger: Path, tmp: Path) -> None:
    """Running runs stay; per kind and target the newest done run kept beside a newer stopped run, never an older stopped
    one, and none settled past a day, so a resolve does not hide the review of its PR; `history` keeps all."""
    reviews = tmp / "reviews"
    for name, target, hours, end in (("a", "acme/x#1", 30, "PASS"), ("b", "acme/x#1", 3, "PASS"), ("h", "acme/z#3", 2.5, "-"),
                                     ("i", "acme/z#3", 2, "PASS"), ("c", "acme/x#1", 2, "BLOCK"),
                                     ("d", "acme/y#2", 26, ""), ("e", "acme/y#2", 0, ""), ("f", "acme/x#1", 1.5, "-"),
                                     ("g", "acme/x#1", 1, "-")):
        append_run(str(reviews / name), "start", kind="review", mode="pr", target=target, task="")
        if end == "-":  # stopped: a Claude Code persona replied, nothing runs and no end line came
            (reviews / name).mkdir(parents=True)
            record = reviews / name / "adversarial.provenance.json"
            record.write_text(json.dumps({"harness": "claude-code"}))
            os.utime(record, (NOW - hours * HOUR,) * 2)
        elif end:
            append_run(str(reviews / name), "end", outcome=end)
        restamp(runs_ledger, {str(reviews / name): stamp(hours)})
    append_run("resolve acme/x#1@1", "start", kind="resolve", target="acme/x#1")
    append_run("resolve acme/x#1@1", "end", outcome="done")
    restamp(runs_ledger, {"resolve acme/x#1@1": stamp(1)})
    seen = tui_views.Snapshot({}, [], NOW, runs=read_runs())
    assert [(row[0], row[1], row[2], row[4]) for row in tui_views.runs_view([], seen).rows] == [
        ("resolve pr", "acme/x#1", "done", "done · https://github.com/acme/x/pull/1"),
        ("review pr", "acme/x#1", "stopped (no finish)", "https://github.com/acme/x/pull/1"),
        ("review pr", "acme/y#2", "running", "https://github.com/acme/y/pull/2"),
        ("review pr", "acme/x#1", "done", "BLOCK · https://github.com/acme/x/pull/1"),
        ("review pr", "acme/z#3", "done", "PASS · https://github.com/acme/z/pull/3")]
    assert [key[-1] for key in tui_views.history_view(seen).keys] == ["1", "g", "f", "e", "d", "c", "i", "h", "b", "a"]


def test_a_standalone_reviews_persona_keeps_its_run_running(runs_ledger: Path, home: Path) -> None:
    """A persona transcript whose prompt names the review directory by its marker is that run's live agent; the header's
    live total counts the tasks' agents only. Once its `<persona>.out.md` is saved it is not live; past WINDOW the run,
    whose Claude Code provenance record shows its agents are seen, is stopped at once, and `--once` (fresh caches)
    agrees with the running app."""
    review = home / "reviews" / "widgets" / "1"
    review.mkdir(parents=True)
    append_run(str(review), "start", kind="review", mode="pr", target="acme/widgets#3", task="")
    restamp(runs_ledger, {str(review): stamp(2)})
    path = transcript(home, "p1", "", 2)
    path.write_text(path.read_text().replace("crew-task: \\nGo.", f"crew-review-out: {review} adversarial {'0' * 32}\\nGo."))
    os.utime(path, (NOW - 60,) * 2)
    caches, tasks = Caches(), home / ".agent" / "tasks"
    found, watch = collect(tasks, Filters(), here=lambda: {}, now=NOW, caches=caches)
    rows = found["runs"].rows
    assert ("review pr", "acme/widgets#3", "running") in [row[:3] for row in rows]
    assert ("agent", "acme/widgets#3", "agent-p1") in [row[:3] for row in rows]
    assert live_tick(watch, Caches(), [home / ".claude"], NOW)[1] == "-"
    (review / "adversarial.out.md").write_text("reply\n")
    (review / "adversarial.provenance.json").write_text(json.dumps({"harness": "claude-code", "sha256": "0"}))
    for saved in review.iterdir():
        os.utime(saved, (NOW,) * 2)
    replied = [row[:3] for row in collect(tasks, Filters(), here=lambda: {}, now=NOW, caches=caches)[0]["runs"].rows]
    assert ("review pr", "acme/widgets#3", "running") in replied and not [row for row in replied if row[0] == "agent"]
    for kept in (caches, Caches()):  # the long-open app's caches, and `--once`'s fresh ones
        later = collect(tasks, Filters(), here=lambda: {}, now=NOW + 20 * 60, caches=kept)[0]["runs"].rows
        assert ("review pr", "acme/widgets#3", "stopped (no finish)") in [row[:3] for row in later]


CALL = {"input_tokens": 1000, "output_tokens": 1000, "cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0}


def iso(minutes_ago: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - minutes_ago * 60))


def transcript(home: Path, agent_id: str, task: str, calls: int, minutes_ago: float = 1, session: str = "s1",
               said_minutes_ago: float | None = None) -> Path:
    """A subagent transcript under the temp `~/.claude`: the dispatch prompt naming `task`, then `calls` assistant
    calls of 2k new tokens each (the first repeated, as one message per content block is), stamped
    `said_minutes_ago` (default: when the file was last modified)."""
    folder = home / ".claude" / "projects" / "-repo" / session / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    text = {"type": "text", "text": f"crew-task: {task}\nGo."}
    prompt = {"type": "user", "message": {"role": "user", "content": [text]}}
    said = iso(minutes_ago if said_minutes_ago is None else said_minutes_ago)
    calls_made = [1, *range(1, calls + 1)]
    turns = [prompt] + [{"type": "assistant", "timestamp": said, "message": {"id": f"m{n}", "usage": CALL}}
                        for n in calls_made]
    path = folder / f"agent-{agent_id}.jsonl"
    path.write_text("".join(json.dumps(turn) + "\n" for turn in turns))
    os.utime(path, (NOW - minutes_ago * 60,) * 2)
    return path


def test_live_tokens_of_running_agents(home: Path) -> None:
    """One running agent shows in LIVE and the workers view; two add up; TOKENS and the total never change."""
    tasks = home / ".agent" / "tasks"
    transcript(home, "b1", str(tasks / "T1"), 46)
    before = views(home, Filters())
    running = before["ongoing"].rows[1]
    assert running[1] == "running" and running[6:9] == ("running implement", "92k", "259k"), running
    assert ("agent", "running", "agent-b1", "1m", "new 92k, cache reads 2.3M") in before["runs"].rows
    transcript(home, "b2", str(tasks / "T1"), 44, session="s2")
    after = views(home, Filters())
    assert after["ongoing"].rows[1][6:9] == ("running implement", "2 · 180k", "259k")
    assert before["ongoing"].notes == after["ongoing"].notes, "live figures never reach the total"


def test_the_fast_tick_reads_appended_lines_and_the_orchestrator_session(home: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """`stage_start` records the orchestrator's session; its own transcript counts from that start, beside the
    subagents', toward the task whose open stage named it last (T3's older one gets nothing). The next fast tick reads
    only the lines appended since and changes the LIVE cell and the total."""
    tasks = home / ".agent" / "tasks"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s9")
    (home / "bare").mkdir()
    append_metric(home / "bare", "stage_start stage=review")
    assert (home / "bare" / "PROGRESS.md").read_text().endswith('METRIC: {"schema_version":1,"event":"stage_start","stage":"review","session":"s9"}\n')
    for task, hours in (("T3", 3), ("T1", 1)):
        progress = tasks / task / "PROGRESS.md"
        progress.write_text(progress.read_text() + f"[{stamp(hours)}] METRIC: stage_start stage=review session=s9\n")
    agent = transcript(home, "b1", str(tasks / "T1"), 3)
    main = home / ".claude" / "projects" / "-repo" / "s9.jsonl"

    def said(path: Path, message: str, minutes_ago: float) -> None:
        line = {"type": "assistant", "timestamp": iso(minutes_ago), "message": {"id": message, "usage": CALL}}
        with path.open("a") as handle:
            handle.write(json.dumps(line) + "\n")

    said(main, "before the stage", 90)
    said(main, "x1", 30)
    found, watch = collect(tasks, Filters(), here=lambda: {}, now=NOW)
    assert list(watch.sessions) == [tasks / "T1"] and "session" not in str(found["runs"].rows), "nor in NOTE"
    caches = Caches()
    assert live_tick(watch, caches, [home / ".claude"], NOW) == ({str(tasks / "T1"): "2 · 8k"}, "2 · 8k")
    said(agent, "m9", 0)
    said(main, "x2", 0)
    assert live_tick(watch, caches, [home / ".claude"], NOW)[0] == {str(tasks / "T1"): "2 · 12k"}


@pytest.mark.parametrize("case,minutes_ago,said,shown", [
    ("resumed", 1, 1, True),  # an agent_end 6 minutes ago, a message since
    ("finished", 10, 10, False),  # the agent_end is newer than the transcript
    ("finished, written after its agent_end", 5.9, 6.2, False),  # mtime just after the hook, last message before it
    ("idle", 20, 20, False),  # a transcript quiet for more than 15 minutes
    ("unreadable", 1, 1, False),
])
def test_live_running_agent_rules(home: Path, case: str, minutes_ago: float, said: float, shown: bool) -> None:
    """A running agent makes its task `running`, never naming the 8-hour-old stage it left open."""
    tasks = home / ".agent" / "tasks"
    path = transcript(home, "a1", str(tasks / "T2"), 5, minutes_ago=minutes_ago, said_minutes_ago=said)
    if case.startswith(("resumed", "finished")):
        progress = tasks / "T2" / "PROGRESS.md"
        end = "METRIC: agent_end agent=x agent_id=a1 tokens=1 input=1 output=1 cache_read=1 cache_write=1"
        progress.write_text(progress.read_text() + f"[{stamp(0.1)}] {end}\n")
    if case == "unreadable":
        path.chmod(0)
    try:
        cells = [row for row in views(home, Filters())["ongoing"].rows if row[1] == "blocked"][0][6:8]
    finally:
        path.chmod(0o644)
    assert cells == (("running", "10k") if shown else ("idle 0d", "-")), cells


def test_ls_json_activity_counts_a_running_agent(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`crew ls --json` reads the running agents too: `blocked`, with an agent at work, is `running`, not idle."""
    from crew.core.task.task_report import print_listing

    tasks = home / ".agent" / "tasks"
    transcript(home, "a1", str(tasks / "T2"), 1)
    rows = tui_model.load(tasks, Filters(repo="all"), here=lambda: {})[0]
    print_listing(rows, argparse.Namespace(json=True, all=False, limit=50, max_chars=100_000), home)
    assert {item["slug"]: item["activity"] for item in json.loads(capsys.readouterr().out)["items"]}["blocked"] == "running"


def test_live_reading_is_bounded_and_cached(home: Path) -> None:
    """A transcript naming another task is read to its first user line and no further. Freshness is the file's own:
    a fresh file in a session whose directories are an hour old is listed (a long-running agent), a file quiet past
    15 minutes is not, and a `subagents` dir unchanged past 6 hours is not listed at all. A config dir reached twice
    (a symlink) counts each transcript once. The cache carries a matching file's offset, so a refresh reads only the
    lines added since, and drops a file once it is quiet past 15 minutes."""
    from crew.core.task.task_live import running_agents

    tasks = home / ".agent" / "tasks"
    other = transcript(home, "x1", str(home / "elsewhere"), 30, minutes_ago=2)
    quiet = transcript(home, "q1", str(tasks / "T1"), 3, minutes_ago=20)
    long = transcript(home, "l1", str(tasks / "T1"), 3, session="long")
    ancient = transcript(home, "a1", str(tasks / "T1"), 3, session="ancient")
    for path, hours in ((long, 1), (ancient, 7)):
        for folder in (path.parent, path.parent.parent):
            os.utime(folder, (NOW - hours * HOUR,) * 2)
    mine = transcript(home, "m1", str(tasks / "T1"), 3)
    (home / "link").symlink_to(home / ".claude")
    cache: dict = {}
    found = running_agents([tasks / "T1"], [home / ".claude", home / "link"], {}, NOW, cache)
    assert sorted(agent.agent_id for agent in found[tasks / "T1"]) == ["l1", "m1"], found
    key = os.path.realpath
    assert cache[key(other)].offset == len(other.read_bytes().splitlines(keepends=True)[0]), "only the first user line"
    assert key(quiet) not in cache and key(ancient) not in cache
    partial = '{"type": "assi'
    with mine.open("a") as handle:
        handle.write(json.dumps({"type": "assistant", "message": {"id": "m9", "usage": CALL}}) + "\n" + partial)
    os.utime(mine, (NOW - 30,) * 2)
    os.utime(other, (NOW - 20 * 60,) * 2)
    again = running_agents([tasks / "T1"], [home / ".claude"], {}, NOW, cache)
    assert [agent.new for agent in again[tasks / "T1"] if agent.agent_id == "m1"] == [8000]
    assert cache[key(mine)].offset == len(mine.read_bytes()) - len(partial)
    assert key(other) not in cache, "a quiet file leaves the cache, a non-matching one included"


@pytest.mark.parametrize("later,fraction,running", [(0, ".700Z", False), (1, ".000Z", True)])
def test_live_agent_end_in_the_same_second_as_the_last_message(home: Path, later: int, fraction: str,
                                                                running: bool) -> None:
    """`agent_end` is stamped to the second and the transcript to the millisecond: a last message in the very second
    the hook stamped is finished; one in the next second is a resumed agent, running."""
    from crew.core.task.task_live import running_agents

    tasks = home / ".agent" / "tasks"
    path = transcript(home, "s1", str(tasks / "T1"), 2, minutes_ago=0.5)
    ended = int(NOW - 60)
    said = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ended + later)) + fraction
    path.write_text(path.read_text().replace(iso(0.5), said))
    os.utime(path, (NOW - 30,) * 2)
    found = running_agents([tasks / "T1"], [home / ".claude"], {"s1": float(ended)}, NOW)
    assert bool(found) is running, found


@pytest.mark.parametrize(
    "manifest,expected",
    [(None, [".claude"]), ("{not json", [".claude"]), (json.dumps({"config_dirs": ["~/other", "~/.claude"]}), [".claude", "other"])],
    ids=["no manifest", "unreadable manifest", "recorded second dir"],
)
def test_live_scan_and_memory_read_one_config_dir_list(home: Path, monkeypatch: pytest.MonkeyPatch, manifest: str | None, expected: list[str]) -> None:
    """The live scan and `import-claude`'s default read one list: the default dir first whatever the manifest, each
    recorded one (`~/` expanded), then `$CLAUDE_CONFIG_DIR` (here a symlink to the default): each real directory once."""
    (home / ".claude").mkdir()
    (home / "other").mkdir()
    (home / "alias").symlink_to(home / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "alias"))
    if manifest is not None:
        (home / ".agent" / "install-manifest.json").write_text(manifest)
    assert config_dirs(home) == default_config_dirs() == [home / name for name in expected]


@pytest.mark.parametrize("hours_ago,activity", [(None, "idle 0d"), (0.1, "running review"), (1, "quiet review")])
def test_an_open_stage_is_running_quiet_or_gone(home: Path, hours_ago: float | None, activity: str) -> None:
    """`blocked`'s review stage, left open 8 hours ago, is gone; restarted, it is running, then quiet past `WINDOW`."""
    if hours_ago is not None:
        with (home / ".agent" / "tasks" / "T2" / "PROGRESS.md").open("a") as progress:
            progress.write(f"[{stamp(hours_ago)}] METRIC: stage_start stage=review\n")
    found = views(home, Filters())
    assert [row[6] for row in found["ongoing"].rows if row[1] == "blocked"] == [activity]
    assert [row[2] for row in found["runs"].rows if row[1] == "blocked"] == ([activity] if hours_ago else [])


@pytest.mark.parametrize("started,expected", [("tasks=T1.1,T1.2", "tasks 1/2"), ("", "spec tasks 2/3")], ids=["recorded", "whole-spec"])
def test_progress_counts_saved_lenses_and_spec_ticks_while_a_run_works(home: Path, runs_ledger: Path, started: str, expected: str) -> None:
    """A running review counts a lens done once its reply is saved, a task-bound one on its task's review stage row;
    an implement stage counts SPEC.md's ticks over the tasks its `implement_start` recorded, else over the whole spec."""
    tasks = home / ".agent" / "tasks"
    standalone, bound = home / "reviews" / "widgets" / "1", tasks / "T2" / "review" / "1"
    for review, task in ((standalone, ""), (bound, str(tasks / "T2"))):
        review.mkdir(parents=True)
        append_run(str(review), "start", kind="review", mode="self", target="widgets", task=task)
        append_run(str(review), "steps", steps=["adversarial", "architecture"])
        (review / "adversarial.out.md").write_text("reply\n")
    (tasks / "T1" / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# running\n\n## Tasks\n- [x] T1.1: a\n- [ ] T1.2: b\n- [x] T1.3: c\n")
    with (tasks / "T1" / "PROGRESS.md").open("a") as progress:
        progress.write(f"[{stamp(0.1)}] METRIC: implement_start {started}\n")
    with (tasks / "T2" / "PROGRESS.md").open("a") as progress:
        progress.write(f"[{stamp(0)}] METRIC: stage_start stage=review\n")
    runs = views(home, Filters())["runs"]
    shown = {(row[0], row[1]): (row[2], runs.details.get(key)) for row, key in zip(runs.rows, runs.keys, strict=True)}
    lenses = ["done  adversarial", "open  architecture"]
    assert shown[("review self", "widgets")] == ("running · lenses 1/2", lenses)
    assert shown[("stage", "blocked")] == ("running review · lenses 1/2", lenses)
    assert shown[("stage", "running")][0] == f"running implement · {expected}"


def test_runs_view_lists_running_stages_and_locks(home: Path) -> None:
    """A running stage shows with its fields; a task's lock alone adds no stage row."""
    rows = views(home, Filters())["runs"].rows
    assert [row[:3] + row[4:] for row in rows] == [
        ("stage", "running", "running implement", "workers=2"),
        ("lock", "shipped", "~/old", "stale: the guard ignores it"),
        ("lock", "idle", "~/fresh", "live"),
    ]
    assert tui_views.LOCK_STALE_SECONDS == WORKER_STALE_SECONDS, "the stale age follows the controller's"


def test_locks_come_from_each_task_repository(home: Path) -> None:
    """Run outside any repository, the workers view still reads the worker a task's record holds in its checkout."""
    hold(home)
    repo = home / "elsewhere"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    meta = home / ".agent" / "tasks" / "T1" / ".task-id"
    worker = {"scope": {"status": "running", "tasks": ["T1"]}, "worker": {"tree": str(repo), "started": int(NOW - 60)}}
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "worktree": str(repo), **worker}))
    found, watch = collect(home / ".agent" / "tasks", Filters(), here=lambda: {}, now=NOW)
    rows = found["runs"].rows
    assert watch.clones == {"acme/widgets": repo}, "a task's recorded worktree is its repository's clone"
    assert [(row[1], Path(row[2].replace("~", str(home))).resolve(), row[4]) for row in rows if row[0] == "lock" and row[1] == "running"] == [
        ("running", repo.resolve(), "live")]


BLOCK, CLOSE = ("blocked", "{t}", "why"), ("mark-done", "{t}", "--force", "--pr-url", STALE_NOTE)
NO_PR = "IMPLEMENTING → DONE [d] Mark done with its PR (unavailable: no PR recorded)"
NOT_CLOSABLE = "ABANDONED → DONE [c] Close as done (--force), with a note (unavailable: crew-task.py does not close ABANDONED)"


@pytest.mark.parametrize("state,prs,expected,unavailable", [
    ("DRAFTING", [], [("mark-approved", "{t}"), BLOCK, CLOSE], []),
    ("APPROVED", [], [("mark-implementing", "{t}", "--branch", "feat/x"), BLOCK, CLOSE], []),
    ("IMPLEMENTING", [PR.format(7), PR.format(8)], [("mark-done", "{t}", "--pr-url", PR.format(8)), BLOCK, (*CLOSE[:-1], PR.format(8))], []),
    ("IMPLEMENTING", [], [BLOCK, (*CLOSE[:-1], SHIPPED_NOTE)], [NO_PR]),
    ("ON-HOLD", [], [BLOCK, CLOSE], []),
    ("ABANDONED", [], [BLOCK], [NOT_CLOSABLE]),
    ("DONE", [PR.format(8)], [], []),
])
def test_moves_per_state(tmp: Path, state: str, prs: list[str], expected: list[tuple], unavailable: list[str]) -> None:
    """The gate the state allows (mark done with the newest PR), then `blocked` for every task not DONE and close as
    done (`--force`, the note: an IMPLEMENTING task's newest PR or `none (committed to main)`, else `closed: stale`) for a
    closable state; a gate not passable yet, and close for ABANDONED, say why. Every move is a subcommand crew-task.py has."""
    found = moves(state, tmp, prs, "feat/x")
    wanted = [[arg.format(t=tmp) for arg in args] for args in expected]
    assert [move.argv(move.default or "why")[3:] for move in found if not move.why] == wanted
    assert [move.title() for move in found if move.why] == unavailable
    choices = crew_task.make_parser()._subparsers._group_actions[0].choices
    assert all(move.args[0] in choices for move in found)


def test_a_move_runs_crew_task_for_real(home: Path) -> None:
    """The app's default runner on a temp task: APPROVED to IMPLEMENTING in SPEC.md through crew-task.py, the spec's
    `branch:` recorded and, run outside any checkout of the task, no `worktree`."""
    from crew_tui.tui_widgets import run_command

    task = home / ".agent" / "tasks" / "T2"
    start = moves("APPROVED", task, [], "feat/gadgets")[0]
    code, _, err = run_command(start.argv())
    assert code == 0, err
    meta = json.loads((task / ".task-id").read_text())
    assert "status: IMPLEMENTING\n" in (task / "SPEC.md").read_text()
    assert meta["branch"] == "feat/gadgets" and "worktree" not in meta, meta


def test_a_tampered_task_offers_only_restore_moves(home: Path) -> None:
    """A Status written outside crew-task shows as TAMPERED in STATE, and the only moves are restore-status and its
    `--accept` with a note; the restore move, run for real, writes the recorded status back."""
    from crew_tui.tui_widgets import run_command

    spec = home / ".agent" / "tasks" / "T2" / "SPEC.md"
    spec.write_text(spec.read_text().replace("status: APPROVED", "status: IMPLEMENTING"))
    view = views(home, Filters(repo="all"))["ongoing"]
    row = next(i for i, cells in enumerate(view.rows) if cells[1].startswith("blocked"))
    assert view.rows[row][0] == "! TAMPERED (spec says IMPLEMENTING, crew-task recorded APPROVED)", view.rows[row]
    assert [(move.args[0], *move.args[2:], move.ask) for move in view.moves[row]] == [
        ("restore-status", ""), ("restore-status", "--accept", "note")], view.moves[row]
    code, _, err = run_command(view.moves[row][0].argv())
    assert code == 0 and "status: APPROVED\n" in spec.read_text(), err


@pytest.mark.parametrize(("spec_line", "why"), [
    ("", "names no `branch:`"),
    ("branch: '[type/short-description, e.g. feat/x]'\n", "names no `branch:`"),
    ("branch: 12\n", "`branch` must be a string"),
])
def test_no_start_move_without_a_spec_branch(home: Path, spec_line: str, why: str) -> None:
    """An APPROVED task whose SPEC.md has no `branch:`, only the template's placeholder, or one its frontmatter cannot
    read, gets its start move unavailable, naming why and saying to start it from its checkout (only `blocked` and close
    as done run); the invalid frontmatter is the row's state note."""
    spec = home / ".agent" / "tasks" / "T2" / "SPEC.md"
    spec.write_text(spec.read_text().replace("branch: feat/gadgets\n", spec_line))
    view = views(home, Filters(repo="all"))["ongoing"]
    row = next(i for i, cells in enumerate(view.rows) if cells[1].startswith("blocked"))
    found = [(move.args[0], *move.args[2:3]) for move in view.moves[row] if not move.why]
    assert found == [("blocked",), ("mark-done", "--force")], view.moves[row]
    assert why in view.moves[row][0].why and "from its checkout" in view.moves[row][0].why, view.moves[row]
    assert ("INVALID FRONTMATTER" in view.rows[row][0]) == spec_line.startswith("branch: 12"), view.rows[row]


@pytest.mark.parametrize("text,base,expected", [
    ("repo:acme/w status:implementing status:done Widgets", None, Filters("acme/w", ("IMPLEMENTING", "DONE"), ("widgets",))),
    ("status:approved", Filters("all", ("DONE",), ("x",), 7), Filters("all", ("APPROVED",), (), 7)),
    ("status:bogus", None, ValueError),
    ("colour:red", None, ValueError),
])
def test_parse_filter(text: str, base: Filters | None, expected: object) -> None:
    if expected is ValueError:
        with pytest.raises(ValueError):
            parse_filter(text, base)
    else:
        assert parse_filter(text, base) == expected


@pytest.mark.timeout(300)  # a nested run allowed 60 s
def test_once_prints_every_view_without_textual(home: Path) -> None:
    """`-S` leaves site-packages off the path, so Textual cannot be imported even where it is installed; the runtime
    markdown and frontmatter parsers (markdown-it-py, mdurl, python-frontmatter, PyYAML) are linked in on their own."""
    import frontmatter
    import markdown_it
    import mdurl
    import yaml

    runtime = home / "runtime"
    runtime.mkdir()
    for module in (markdown_it, mdurl, frontmatter, yaml):
        (runtime / module.__name__).symlink_to(Path(module.__file__).parent)
    argv = [sys.executable, "-S", "-m", "crew_tui.crew_tui", "--once", "--repo", "all", "--tasks-dir", str(home / ".agent" / "tasks")]
    path = os.pathsep.join(map(str, (SRC, TUI_SRC, runtime)))
    done = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, "TERM": "dumb", "PYTHONPATH": path}, cwd=home, timeout=60)
    assert done.returncode == 0, done.stderr
    titles = ("1 Ongoing", "2 Tasks · PRs · Issues", "3 Runs", "cost")
    assert all(f"== {name} ==" in done.stdout for name in titles) and "running" in done.stdout
    assert " #12 " in done.stdout and "[link" not in done.stdout, "--once prints the issue as plain text"
    assert " TOKENS " in done.stdout and "tokens: new ~518k, cache reads 401k across 3 tasks shown" in done.stdout


@pytest.mark.timeout(300)  # nested runs, each allowed 60 s
def test_once_fits_120_columns_keeping_the_task_readable(home: Path) -> None:
    """At COLUMNS=120 every table line fits; when NOTE alone can absorb the excess, every TASK is printed in full and
    the cut NOTE ends with `…`; an ON-HOLD task's STATE is `ON-HOLD` and `was APPROVED` starts its NOTE; REPO drops
    the owner every row shares. `fitted` cuts TASK only once NOTE is down to its header's width."""
    from crew.core.task.task_report import fitted

    tasks = home / ".agent" / "tasks"
    progress = tasks / "T2" / "PROGRESS.md"
    progress.write_text(progress.read_text() + f"[{stamp(0.5)}] BLOCKED: {'waiting for the keys ' * 12}\n")
    held = tasks / "T5"
    held.mkdir()
    (held / "SPEC.md").write_text(spec_doc("held", "ON-HOLD (auto-hold: idle 15d; was APPROVED)"))
    (held / ".task-id").write_text(json.dumps({"slug": "tokens-of-running-agents",
                                               "repo_remote_url": "git@github.com:acme/el-capitan.git"}))
    (held / "PROGRESS.md").write_text(f"[{stamp(1)}] TRANSITION: APPROVED → ON-HOLD\n")

    def table(columns: str) -> list[str]:
        argv = [sys.executable, "-m", "crew_tui.crew_tui", "--once", "--repo", "all", "--tasks-dir", str(tasks)]
        done = subprocess.run(argv, capture_output=True, text=True, cwd=home, timeout=60,
                              env={**os.environ, "TERM": "dumb", "COLUMNS": columns})
        assert done.returncode == 0, done.stderr
        return done.stdout.split("\n\n")[0].splitlines()[1:-2]  # the header and the rows, without the note lines

    wide, narrow = table("1000"), table("120")
    note = wide[0].index("NOTE")
    assert max(len(line) for line in wide) - 120 <= max(len(line) for line in wide) - note - len("NOTE"), \
        "the fixture's NOTE alone can absorb the excess"
    assert max(len(line) for line in narrow) <= 120, narrow
    for full, cut in zip(wide[1:], narrow[1:]):
        assert cut[:note].rstrip() == full[:note].rstrip(), "every column before NOTE, TASK included, is untouched"
        assert full[note:].startswith("was APPROVED") == full.startswith("ON-HOLD ") and "(was" not in full
        assert cut == full or cut.endswith("…"), (full, cut)
    assert any(cut.endswith("…") for cut in narrow) and "acme/" not in "\n".join(wide)
    assert any(line.startswith("ON-HOLD ") for line in wide)
    assert fitted([("TASK", "NOTE"), ("abcdefgh", "xxxxxxxx")], 12) == [("TASK", "NOTE"), ("abcde…", "xxx…")]


async def settle(app: App, pilot: Pilot, since: object = None) -> None:
    """Poll until the views are loaded (newer than `since`, the views before a key that reads) and no worker runs on
    two passes in a row; fail when that never holds. Without `since`, a pass before the key's read starts looks idle."""
    idle = 0
    for _ in range(400):
        await pilot.pause(0.05)
        views = getattr(app, "views", None)
        idle = idle + 1 if views and views is not since and all(worker.is_finished for worker in app.workers) else 0
        if idle == 2:
            return
    raise AssertionError(f"the app never settled: {[worker.name for worker in app.workers if not worker.is_finished]}")


def test_app_rows_keep_their_place_tabs_and_children(home: Path) -> None:
    """Textual is in the `evals/test.sh` environment, so a missing one fails here rather than skipping. One GitHub
    read after the first local read. A refresh that reorders the rows keeps the cursor on its task and updates a
    changed cell in place; `o` and `O` open the selected task's PR and issue; the tabs carry counts and switch with
    1 2 3; `/` filters; in the summary `enter` expands a task into PR rows, `o` on a child opens its PR, `s` there does
    nothing, `←` folds back to the task. Nothing under the tasks dir is written."""
    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import Lines

    tasks = home / ".agent" / "tasks"
    before = {path: path.stat().st_mtime for path in tasks.rglob("*")}
    opened: list[str] = []
    calls: list[str] = []
    linked: list[str] = []

    async def drive() -> list:
        app = CrewApp(tasks, Filters(repo="all"), interval=60, gh=github(SEEDED, calls), opener=opened.append, clock=lambda: NOW)
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            table = app.query_one("#table")
            assert str(table.get_cell_at((1, 3))) == f"[underline][link={ISSUE}]#12 [#FEA62B]●open[/][/link][/underline]", "a link, underlined"
            await pilot.press("down", "down")  # T3, the third row
            view = app.views["ongoing"]
            flipped = replace(view, rows=view.rows[::-1], links=view.links[::-1], moves=view.moves[::-1], keys=view.keys[::-1])
            flipped.rows[0] = (*flipped.rows[0][:9], "moved")  # NOTE: a cell the LIVE tick never rewrites
            app.loaded({**app.views, "ongoing": flipped}, app.watched)
            await pilot.pause()
            seen = [([row.key.value for row in table.ordered_rows], table.cursor_row, str(table.get_cell(view.keys[2], "NOTE")))]
            await pilot.press("down", "o", "O")
            labels = [str(tab.label) for tab in app.query("Tab")]
            for keys in (["2"], ["3"], ["c"], ["escape", "1", "slash", *"status:approved", "enter"]):
                await pilot.press(*keys)
                await settle(app, pilot)
                seen.append((app.view_name, table.row_count, isinstance(app.screen, Lines)))
            await pilot.press("escape")  # clears the filter: a reload, awaited before the keys that read its rows
            await settle(app, pilot)
            await pilot.press("2", "down", "down", "enter")
            await settle(app, pilot)
            rows = table.row_count
            header = app.shown_view.header
            linked.extend(str(table.get_row(key)[header.index(column)]) for key, column in
                          ((str(tasks / "T1"), "ISSUE"), (str(tasks / "T1"), "PRS"), (f"{tasks / 'T4'}::0", "PRS")))
            await pilot.press("down", "o", "s")
            await pilot.pause()
            child = (app.screen is app.default_screen, app.selected_key())
            await pilot.press("left")
            await pilot.pause()
            folded = (app.selected_key(), table.row_count)
        return [*seen, labels, rows, child, *folded]

    seen = asyncio.run(drive())
    assert seen[0] == ([str(tasks / name) for name in ("T3", "T1", "T2")], 0, "moved"), "the cursor stays on T3, now first"
    assert opened == [PR.format(9), ISSUE, PR.format(8)], "o opens the PR, O the issue; o on a child its own PR"
    assert seen[1:5] == [("summary", 4, False), ("runs", 1, False), ("runs", 1, True), ("ongoing", 1, False)]
    assert seen[5] == ["1 Ongoing (3)", "2 Tasks · PRs · Issues (4)", "3 Runs (1)"]
    assert seen[6:] == [6, (True, f"{tasks / 'T4'}::0"), str(tasks / "T4"), 4], "enter expands, s on a child is nothing, ← folds"
    assert linked == [f"[underline][link={ISSUE}]#12 [#FEA62B]●open[/][/link][/underline]",
                      f"[underline][link={PR.format(9)}]#9 [#FEA62B]●open[/] [#B93C5B]CI✗[/] approved[/link][/underline]",
                      f"[underline][link={PR.format(8)}]#8 [#4EBF71]✓merged[/] landed[/link][/underline]"], "tab 2 links ISSUE and PRS"
    assert len(calls) == 1, "one GitHub read for every PR and issue"
    assert {path: path.stat().st_mtime for path in tasks.rglob("*")} == before


def test_h_shows_the_run_history_on_runs_only(home: Path, runs_ledger: Path) -> None:
    """`h` on Runs opens the history with its table header first; on another tab it does nothing."""
    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import Lines

    append_run("resolve acme/widgets#6", "start", kind="resolve", target="acme/widgets#6")

    async def drive() -> tuple[bool, list[str]]:
        app = CrewApp(home / ".agent" / "tasks", Filters(repo="all"), interval=600, gh=github(SEEDED, []), clock=lambda: NOW)
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            await pilot.press("h")
            elsewhere = isinstance(app.screen, Lines)
            await pilot.press("3", "h")
            await pilot.pause()
            screen = app.screen
            return elsewhere, screen.lines if isinstance(screen, Lines) else []

    elsewhere, lines = asyncio.run(drive())
    assert not elsewhere, "h does nothing on Ongoing"
    assert lines[0].split() == ["KIND", "TARGET", "WHAT", "AGE", "NOTE"] and "acme/widgets#6" in lines[1]


def test_brackets_cycle_tabs_and_a_click_on_a_pr_or_branch_cell_acts(home: Path) -> None:
    """`]` and `[` cycle the tabs, wrapping; a click on a task's PR cell calls the opener with that PR, as `o` does; a
    click on an expanded phase's REPO cell copies every branch it lists."""
    from textual.coordinate import Coordinate

    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import Table

    opened: list[str] = []
    copied: list[str] = []
    phased = str(program(home))

    async def click(app: CrewApp, pilot: Pilot, key: str, column: str) -> None:
        cell = app.query_one(Table)._get_cell_region(Coordinate(app.shown_view.keys.index(key), app.shown_view.header.index(column)))
        await pilot.click(Table, offset=(cell.x + 1, cell.y))  # the region counts the header row
        await pilot.pause()

    async def drive() -> list[str]:
        gh = github({**SEEDED, **PROGRAM_PRS}, [])
        app = CrewApp(home / ".agent" / "tasks", Filters(repo="all"), interval=600, gh=gh, opener=opened.append, clock=lambda: NOW)
        app.copy_to_clipboard = copied.append  # type: ignore[method-assign]
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            names = []
            for key in ("right_square_bracket", "right_square_bracket", "right_square_bracket", "left_square_bracket"):
                await pilot.press(key)
                names.append(app.view_name)
            await pilot.press("1")
            await settle(app, pilot)
            await click(app, pilot, str(home / ".agent" / "tasks" / "T1"), "PR")
            app.query_one(Table).move_cursor(row=app.shown_view.keys.index(phased))
            await pilot.press("right")
            await click(app, pilot, f"{phased}::3", "REPO")  # Phase 3b
            return names

    assert asyncio.run(drive()) == ["summary", "runs", "ongoing", "runs"]
    assert (opened, copied) == ([PR.format(9)], ["fix/live, feat/everywhere"])


def test_a_hovered_child_row_keeps_the_column_widths(home: Path) -> None:
    """On tab 2, a refresh that widens TASK (a longer child title) and is painted before the table re-measures leaves
    every row at the new widths: hovering the child then redraws no cell elsewhere (Textual 8.2 kept the old ones)."""
    from textual.coordinate import Coordinate

    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import Table

    tasks = home / ".agent" / "tasks"
    parent = str(tasks / "T4")

    async def drive() -> tuple[list[str], list[str]]:
        app = CrewApp(tasks, Filters(repo="all"), interval=600, gh=github(SEEDED, []), clock=lambda: NOW)
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            await pilot.press("2")
            table = app.query_one(Table)
            table.move_cursor(row=app.shown_view.keys.index(parent))
            await pilot.press("right")
            await settle(app, pilot)
            kids = app.views["summary"].children[parent]
            kids[0] = replace(kids[0], cells=("  └ fix(review): dispatch takes the lens questions as arguments", *kids[0].cells[1:]))
            app.loaded(dict(app.views), app.watched)
            [table.render_line(y) for y in range(table.row_count + 1)]  # a terminal paint before the idle re-measure
            await pilot.pause(0.2)
            before = [table.render_line(y).text for y in range(table.row_count + 1)]
            cell = table._get_cell_region(Coordinate(app.shown_view.keys.index(f"{parent}::0"), 0))
            await pilot.hover(Table, offset=(cell.x + 1, cell.y))
            await pilot.pause()
            return before, [table.render_line(y).text for y in range(table.row_count + 1)]

    before, hovered = asyncio.run(drive())
    assert hovered == before and "arguments  fix/b" in before[4], before


def test_a_live_tick_draws_the_main_screen_under_a_dialog(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tick's result while a dialog is on top updates the dashboard beneath it."""
    from crew_tui import tui_app
    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import Lines

    tasks = home / ".agent" / "tasks"
    key = str(tasks / "T1")
    monkeypatch.setattr(tui_app, "LIVE_TICK", 3600)  # no real tick lands during the test; only the explicit show_live writes LIVE
    app = CrewApp(tasks, Filters(repo="all"), interval=600, gh=github(SEEDED, []), clock=lambda: NOW)

    async def drive() -> tuple[bool, str]:
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            await pilot.press("c")
            app.show_live({key: "9 · 9k"}, "9 · 9k")
            await pilot.pause()
            table = app.query_one("#table")
            return isinstance(app.screen, Lines), str(table.get_row(key)[app.shown_view.header.index("LIVE")])

    assert asyncio.run(drive()) == (True, "9 · 9k")


def test_a_worker_result_while_closing_or_closed_changes_nothing(home: Path) -> None:
    """A tick that lands while the main screen is torn down raises nothing; after close, a tick, a read and a GitHub
    read leave the views and facts as they were and start no worker."""
    from textual.widgets import Static

    from crew_tui.tui_app import CrewApp

    tasks = home / ".agent" / "tasks"
    key = str(tasks / "T1")
    app = CrewApp(tasks, Filters(repo="all"), interval=600, gh=github(SEEDED, []), clock=lambda: NOW)

    class Ticker(Static):
        def on_unmount(self) -> None:  # the main screen is being torn down
            app.show_live({key: "7 · 7k"}, "7 · 7k")

    async def drive() -> None:
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            await app.mount(Ticker())

    asyncio.run(drive())
    views, facts = dict(app.views), app.facts
    app.loaded({}, app.watched)
    app.github_read(replace(facts))
    assert (app.views, app.facts is facts, len(app.workers)) == (views, True, 0)


def test_a_reload_shows_a_task_changed_on_disk(home: Path) -> None:
    """A stage and a PR written while the app runs show after the next read (`r`), and the new PR starts a GitHub read."""
    from crew_tui.tui_app import CrewApp

    tasks, calls = home / ".agent" / "tasks", []
    key = str(tasks / "T2")

    def cells(app: CrewApp) -> tuple:
        ongoing, summary = app.views["ongoing"], app.views["summary"]
        row = dict(zip(ongoing.header, ongoing.rows[ongoing.keys.index(key)], strict=True))
        shown = str(app.query_one("#table").get_row(key)[ongoing.header.index("ACTIVITY")])
        return row["PR"], row["ACTIVITY"], shown, summary.rows[summary.keys.index(key)][summary.header.index("PRS")], len(calls)

    async def drive() -> list:
        app = CrewApp(tasks, Filters(repo="all"), interval=600, gh=github(SEEDED, calls), clock=lambda: NOW)
        async with app.run_test(size=(160, 48)) as pilot:
            await settle(app, pilot)
            seen = [cells(app)]
            with (tasks / "T2" / "PROGRESS.md").open("a") as progress:
                progress.write(f"[{stamp(0)}] METRIC: stage_start stage=review\n[{stamp(0)}] PR: {PR.format(10)}\n")
            stale = app.views
            await pilot.press("r")
            await settle(app, pilot, since=stale)
            seen.append(cells(app))
        return seen

    before, (pr, activity, shown, prs, read) = asyncio.run(drive())
    assert before == ("-", "idle 0d", "idle 0d", "-", 1)
    assert (pr.split()[0], activity, shown, prs.split()[0], read) == ("#10", "running review", "running review", "#10", 2)


def test_a_move_runs_in_a_worker_while_input_still_works(home: Path) -> None:
    """`s` on the APPROVED task lists its transitions, the command muted with `~` for home and how to confirm; `esc`
    runs nothing; `enter` runs the move in a worker, the row marked pending and a second `s` refused, and the app still
    switches views while the runner waits; the output goes to the command log (`L`), never the notes. `b` takes its
    reason inline, an empty one refused."""
    from textual.widgets import OptionList

    from crew_tui.tui_app import CrewApp
    from crew_tui.tui_widgets import PENDING, Lines, Status

    tasks = home / ".agent" / "tasks"
    gate, ran = threading.Event(), []

    def runner(argv: list[str]) -> tuple[int, str, str]:
        ran.append(argv)
        gate.wait(10)
        return 1, "", "error: blocked is APPROVED, not DRAFTING; nothing written\nnote: review read from REVIEW.md"

    notified: list[str] = []

    async def drive() -> list:
        app = CrewApp(tasks, Filters(repo="all"), interval=60, gh=github(SEEDED, []), runner=runner)
        shown = app.notify
        app.notify = lambda message, **kw: (notified.append(message), shown(message, **kw))[1]  # type: ignore[method-assign]
        async with app.run_test() as pilot:
            await settle(app, pilot)
            await pilot.press("s")
            seen = [str(app.screen.query_one(OptionList).get_option_at_index(0).prompt),
                    str(app.screen.query_one("#command").render())]
            await pilot.press("escape")
            seen.append(list(ran))
            await pilot.press("s", "enter")
            await pilot.pause()
            seen.append(str(app.query_one("#table").get_row(str(tasks / "T2"))[0]))
            await pilot.press("s", "3")  # refused while the move runs; the view still switches
            seen.append((isinstance(app.screen, Status), app.view_name))
            await pilot.press("1")
            gate.set()
            await settle(app, pilot)
            seen.append((app.pending, str(app.query_one("#notes").render())))
            await pilot.press("L")
            seen.append(isinstance(app.screen, Lines))
            await pilot.press("escape", "s", "b", "enter", *"no keys", "enter")
            await settle(app, pilot)
        return [*seen, app.command_log]

    option, command, cancelled, state, (again, view), (pending, notes), logged, lines = asyncio.run(drive())
    assert option == "APPROVED → IMPLEMENTING [i] Start on feat/gadgets"
    assert "mark-implementing ~/.agent/tasks/T2 --branch feat/gadgets\nenter runs this · esc cancels" in command, command
    assert cancelled == [] and state == f"{PENDING}[#FEA62B]! [/]APPROVED" and (again, view) == (False, "runs")
    assert pending == set() and "exit" not in notes and logged
    start = [*CREW_TASK, "mark-implementing", str(tasks / "T2"), "--branch", "feat/gadgets"]
    assert ran == [start, [*CREW_TASK, "blocked", str(tasks / "T2"), "no keys"]]
    assert "error: blocked is APPROVED, not DRAFTING; nothing written" in lines and lines.count("exit 1") == 2, lines
    assert [m for m in notified if "exit 1" in m][0].endswith("exit 1 error: blocked is APPROVED, not DRAFTING; nothing written"), notified


@pytest.mark.parametrize("size", [(80, 24), (160, 48)])
@pytest.mark.parametrize("tab", ["1", "2", "3"])
def test_snapshot_per_tab(
    home: Path, runs_ledger: Path, snap_compare: Callable[..., bool], monkeypatch: pytest.MonkeyPatch, tab: str, size: tuple[int, int]
) -> None:
    """Each tab at 80×24 and 160×48, GitHub from the stub, every time from the app's clock; Ongoing with the phased
    task expanded, its bar and its phases' bars."""
    monkeypatch.delenv("NO_COLOR", raising=False)  # the caller's color environment must not change the render
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    from crew_tui.tui_app import CrewApp

    async def ready(pilot: Pilot) -> None:
        await settle(pilot.app, pilot)
        await pilot.press(tab)
        if tab == "1":
            pilot.app.query_one("#table").move_cursor(row=pilot.app.shown_view.keys.index(str(task)))
            await pilot.press("right")
        await settle(pilot.app, pilot)

    task = program(home)
    append_run("resolve acme/widgets#6", "start", kind="resolve", target="acme/widgets#6")
    append_run("resolve acme/widgets#6", "steps", steps=["T_1", "T_2", "T_3"], completed=["T_1"])  # a step-progress row
    restamp(runs_ledger, {"resolve acme/widgets#6": stamp(0.5)})
    app = CrewApp(home / ".agent" / "tasks", Filters(repo="all"), interval=600, gh=github({**SEEDED, **PROGRAM_PRS}, []), clock=lambda: NOW)
    assert snap_compare(app, terminal_size=size, run_before=ready)
