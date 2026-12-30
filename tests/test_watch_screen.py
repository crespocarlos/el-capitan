"""The screen of `elcap watch`: what it shows when empty, full and narrow, and that a refresh never moves the reader."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable, Static

from harness.sessions.log import Log
from scripts.watch.focus import DONE, OPEN, RUNNING, YOURS, group, grouped, says
from scripts.watch.screen import WIDE, WatchScreen
from scripts.watch.snapshot import Cost, Need, Row, Snapshot, Watch
from scripts.watch.tasks import Share

NOW = 1_000_000.0


def row(branch: str, ago: float = 60.0) -> Row:
    log = Log(Path("/x"), "claude-code", branch, Path("/a"), title="[red]a title[/red]")
    used = Counter(output=1500, input=10)
    shares = [Share(log, used, used)]
    return Row(("/r/shop", branch), f"shop · {branch}", shares, {branch: "working"}, used, used, NOW - ago,Cost(1.5), "#7 draft", "https://x/7", [])


def seen(rows: list[Row], needs: list[Need] | None = None, notes: list[str] | None = None) -> Snapshot:
    return Snapshot(NOW, needs or [], rows, Counter(), sum((one.main + one.agents for one in rows), Counter()), Cost(1.5), notes or [])


class Given(Watch):
    """A watch that answers with what a test gives it."""

    def __init__(self, tmp: Path, snapshot: Snapshot) -> None:
        super().__init__(tmp)
        self.snapshot = snapshot

    def look(self, wait: bool = False) -> Snapshot:
        return self.snapshot

    def reopen(self, session: str) -> str:
        return f"claude --resume {session}"


def drive(watch: Watch, size: tuple[int, int], act: Callable[[WatchScreen, Pilot], Awaitable[None]]) -> None:
    async def run() -> None:
        app = WatchScreen(watch)
        async with app.run_test(size=size) as pilot:
            await settled(app, pilot)
            await act(app, pilot)

    asyncio.run(run())


async def settled(app: WatchScreen, pilot: Pilot) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()


def text(app: WatchScreen, name: str) -> str:
    return str(app.query_one(name, Static).render())


def table(app: WatchScreen, name: str) -> tuple[list[str], list[list[str]]]:
    found = app.query_one(name, DataTable)
    return [str(column.label) for column in found.ordered_columns], [[str(cell) for cell in found.get_row_at(index)] for index in range(found.row_count)]


def test_an_empty_screen_says_what_it_cannot_see(tmp: Path) -> None:
    async def act(app: WatchScreen, pilot: Pilot) -> None:
        assert table(app, "#needs")[1] == [["", "nothing that can be seen from here"]]
        assert "none in the last 14 days" in text(app, "#tasks-head")
        assert "Not seen here: Cursor: no approvals" in text(app, "#notes")
        await pilot.press("enter")  # nothing to open

    drive(Given(tmp, seen([], notes=["Cursor: no approvals"])), (120, 40), act)


@pytest.mark.parametrize(("width", "heads"), [(140, 5), (90, 5), (60, 4)])
def test_the_table_fits_the_terminal(width: int, heads: int, tmp: Path) -> None:
    async def act(app: WatchScreen, pilot: Pilot) -> None:
        columns, rows = table(app, "#tasks")
        assert (len(columns), rows[0][0], len(rows)) == (heads, "Running", 2)
        assert app.query_one("#tasks", DataTable).virtual_size.width <= width
        assert "[red]a title[/red]" in text(app, "#detail"), "a log's text is never read as markup"

    drive(Given(tmp, seen([row("feat/a-branch-with-quite-a-long-name-for-any-column")])), (width, 30), act)


def test_the_widest_values_leave_the_last_columns_on_the_narrowest_wide_terminal(tmp: Path) -> None:
    branch = "feat/a-branch-with-quite-a-long-name-for-any-column"
    widest = row(branch, ago=13 * 86400)
    widest.states, widest.pull, widest.cost = {branch: "not available"}, "#312818 changes requested", Cost(999.99, ("some-model",))

    async def act(app: WatchScreen, pilot: Pilot) -> None:
        assert table(app, "#tasks")[1][1][1:] == ["not available", "#312818 changes requested", "$999.99+", "13d"]
        assert app.query_one("#tasks", DataTable).virtual_size.width <= WIDE

    drive(Given(tmp, seen([widest])), (WIDE, 30), act)


def test_tasks_wait_for_the_first_read_of_their_pull_requests(tmp: Path) -> None:
    task = row("a")
    task.states, task.pending = {"a": "closed"}, True
    watch = Given(tmp, seen([task]))

    async def act(app: WatchScreen, pilot: Pilot) -> None:
        assert (table(app, "#tasks")[1], text(app, "#hidden")) == ([], "Reading pull requests…")
        task.pending = False
        await pilot.press("r")
        await settled(app, pilot)
        assert ([line[0] for line in table(app, "#tasks")[1]], text(app, "#hidden")) == (["Open", "shop · a"], "")

    drive(watch, (140, 30), act)


def test_a_refresh_keeps_the_cursor_on_its_task(tmp: Path) -> None:
    watch = Given(tmp, seen([row("a"), row("b"), row("c")]))

    async def act(app: WatchScreen, pilot: Pilot) -> None:
        await pilot.press("down", "enter")
        await settled(app, pilot)
        assert ": claude --resume b" in text(app, "#detail")
        watch.snapshot = seen([row("new"), row("c"), row("a"), row("b")])
        await pilot.press("r")
        await settled(app, pilot)
        assert app.query_one("#tasks", DataTable).cursor_row == 4
        assert ": claude --resume b" in text(app, "#detail")

    drive(watch, (140, 30), act)


def test_the_cursor_passes_over_the_names_of_groups_and_a_shows_the_finished(tmp: Path) -> None:
    failed, merged = row("failed"), row("merged")
    failed.states, merged.states, merged.pull = {"failed": "turn failed"}, {"merged": "closed"}, "#8 merged"

    async def act(app: WatchScreen, pilot: Pilot) -> None:
        async def on(key: str) -> str:
            await pilot.press(key)
            await pilot.pause()
            return text(app, "#detail").split("  ")[0]

        assert [line[0] for line in table(app, "#tasks")[1]] == ["Your move", "shop · failed", "Running", "shop · runs"]
        assert "1 finished or idle" in text(app, "#hidden")
        assert [await on(key) for key in ("up", "down", "up", "down")] == ["shop · failed", "shop · runs", "shop · failed", "shop · runs"]
        assert await on("a") == "shop · runs", "the cursor stays on its task"
        assert [await on("down"), await on("a")] == ["shop · merged", "shop · runs"]

    drive(Given(tmp, seen([row("runs"), merged, failed])), (140, 30), act)


@pytest.mark.parametrize(
    ("state", "pull", "days", "found"),
    [
        ("needs you", "#7 merged", 9, YOURS),
        ("working", "#7 merged", 0, RUNNING),  # an agent at work is ongoing whatever its pull request says
        ("turn failed", "#7 draft", 9, YOURS),
        ("turn failed", "#7 merged", 0, DONE),
        ("asked you", "", 9, DONE),  # Claude Code keeps an old question for weeks
        ("asked you", "", 1, YOURS),
        ("closed", "#7 changes requested", 9, YOURS),
        ("closed", "#7 approved", 9, YOURS),
        ("closed", "#7 open", 9, OPEN),
        ("closed", "", 1, OPEN),
        ("closed", "", 4, DONE),
        ("closed", "#7 closed", 0, DONE),
    ],
)
def test_a_task_is_in_the_group_of_whose_move_it_is(state: str, pull: str, days: float, found: str) -> None:
    task = row("a", ago=days * 86400)
    task.states, task.pull = {"a": state}, pull
    assert group(task, NOW) == found


def test_an_agent_that_waits_comes_before_a_newer_task_that_is_your_move_too() -> None:
    approved, waits = row("approved", ago=10), row("waits", ago=900)
    approved.states, approved.pull, waits.states = {"approved": "closed"}, "#7 approved", {"waits": "needs you"}
    assert grouped([approved, waits], NOW) == [(YOURS, [waits, approved])]


def test_undecided_findings_are_your_move_and_a_pull_request_not_read_yet_hides_the_task() -> None:
    task = row("a")
    task.states, task.findings = {"a": "closed"}, ["[blocking] x", "[nit] y"]
    assert (group(task, NOW), says(task)) == (YOURS, "2 open findings")
    task.pending = True
    assert group(task, NOW) == DONE, "it may be merged: showing it now would make it vanish a moment later"


def test_files_changed_since_the_review_are_named_and_move_the_task_nowhere() -> None:
    task = row("a")
    task.states, task.unreviewed = {"a": "closed"}, 1
    assert (group(task, NOW), says(task)) == (OPEN, "1 file unreviewed")
    task.states = {"a": "working"}
    assert says(task) == "working"


def test_enter_opens_the_session_the_row_speaks_of(tmp: Path) -> None:
    both, waits = row("newest"), row("waits")
    both.shares += waits.shares
    both.states = {"newest": "turn ended", "waits": "needs you"}

    async def act(app: WatchScreen, pilot: Pilot) -> None:
        await pilot.press("enter")
        await settled(app, pilot)
        assert ": claude --resume waits" in text(app, "#detail")

    drive(Given(tmp, seen([both])), (140, 30), act)


def test_the_details_stay_while_they_are_scrolled(tmp: Path) -> None:
    async def act(app: WatchScreen, pilot: Pilot) -> None:
        await pilot.press("shift+tab")
        app.query_one("#detail-box").focus()
        await pilot.press("down")
        await pilot.pause()
        assert "make all" in text(app, "#detail")
        assert "or it was approved and still runs" in text(app, "#detail")

    drive(Given(tmp, seen([row("a")], [Need("codex", "s9", "shop · a", "wants to run:\nmake all", NOW - 5)])), (140, 30), act)


def test_a_question_can_be_opened_from_the_list_above(tmp: Path) -> None:
    async def act(app: WatchScreen, pilot: Pilot) -> None:
        await pilot.press("shift+tab", "enter")
        await settled(app, pilot)
        assert "make all" in text(app, "#detail")
        assert "→ claude --resume s9" in text(app, "#detail")

    drive(Given(tmp, seen([row("a")], [Need("codex", "s9", "shop · a", "wants to run:\nmake all", NOW - 5)])), (140, 30), act)


def test_two_looks_never_run_at_once(tmp: Path) -> None:
    most, now, held = 0, 0, threading.Event()

    class Slow(Given):
        def look(self, wait: bool = False) -> Snapshot:
            nonlocal most, now
            now += 1
            most = max(most, now)
            held.wait(5)
            now -= 1
            return self.snapshot

    async def run() -> None:
        app = WatchScreen(Slow(tmp, seen([])))
        async with app.run_test() as pilot:
            await pilot.press("r", "r", "r")
            held.set()
            await settled(app, pilot)

    asyncio.run(run())
    assert most == 1


def test_only_the_screen_loads_textual() -> None:
    """No other command pays for it, and `--once` neither."""
    loads = "[importlib.import_module(name) for name in COMMANDS.values()]"
    code = f"import sys, importlib; from scripts.elcap import COMMANDS; {loads}; print('textual' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=dict(os.environ))
    assert done.stdout.strip() == "False"
