"""The live screen of `elcap watch`: the list's own data, read again every few seconds. The only module that loads Textual.

Everything a log or a session says is drawn as `Text`, never as markup, so it cannot style or hide anything.
"""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.widgets import DataTable, Footer, Static
from textual.worker import get_current_worker

from harness.runtime.questions import plain
from harness.sessions.log import Log
from scripts.watch.focus import counted, grouped, state_of
from scripts.watch.listing import HEADS, caveats, cells, cut, hidden, money, share, written_and_read
from scripts.watch.snapshot import Need, Row, Snapshot, Watch, ago, cost_of, title

EVERY = 3.0  # seconds between two looks
WIDE = 90  # columns below which only the essential ones are shown
ESSENTIAL = ("TASK", "STATE", "PR", "LAST")
LONGEST = 60  # characters of a task's name on a wide screen
OTHERS = 64  # columns the rest of a row takes there at most
SHORT = {"claude-code": "claude", "codex": "codex", "cursor": "cursor"}
STYLES = {"needs you": "bold yellow", "working": "green", "turn failed": "bold red"}
NEEDS, TASKS = "needs", "tasks"


class WatchScreen(App[None]):
    TITLE = "elcap watch"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    .head { padding: 0 1; text-style: bold; color: $accent; }
    #needs { height: auto; max-height: 30%; }
    #tasks { height: 1fr; }
    #hidden { padding: 0 1; color: $text-muted; }
    #detail-box { height: auto; max-height: 35%; border-top: solid $accent; padding: 0 1; }
    #notes-box { height: auto; max-height: 6; border-top: solid $panel; padding: 0 1; color: $text-muted; }
    #detail-box:focus, #notes-box:focus { border-top: solid $warning; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("q", "quit", "Quit"),
        Binding("r", "look", "Refresh"),
        Binding("a", "everything", "Ongoing / all"),
        Binding("tab", "focus_next", "Next part", priority=True),
        Binding("enter", "open", "How to open it", priority=True),
    ]

    def __init__(self, watch: Watch) -> None:
        super().__init__()
        self.source = watch  # `watch` is a method of every Textual app
        self.snapshot: Snapshot | None = None
        self.looking = False  # one look at a time: a slow one is never overtaken by the next
        self.answer = ("", "")  # a session, and how to open it
        self.everything = False  # whether the finished and idle tasks are shown too
        self.lines: list[str | Row] = []  # the task table: a group's name, then its tasks
        self.at = 0  # the task table's line the cursor was on last
        self.used = TASKS  # the table the cursor was in last: scrolling the details keeps showing its row

    def compose(self) -> ComposeResult:
        yield Static("Needs you", classes="head")
        yield DataTable(id=NEEDS, cursor_type="row", show_header=False)
        yield Static("Tasks", classes="head", id="tasks-head")
        yield DataTable(id=TASKS, cursor_type="row")
        yield Static("", id="hidden", markup=False)
        with VerticalScroll(id="detail-box"):
            yield Static("Reading the sessions of the last 14 days…", id="detail", markup=False)
        with VerticalScroll(id="notes-box"):
            yield Static("", id="notes", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.table(TASKS).focus()
        self.action_look()
        self.set_interval(EVERY, self.action_look)

    def on_unmount(self) -> None:
        self.source.pulls.close()

    def table(self, name: str) -> DataTable:
        return self.query_one(f"#{name}", DataTable)

    def action_look(self) -> None:
        if not self.looking:
            self.looking = True
            self.look()

    @work(thread=True)
    def look(self) -> None:
        snapshot = self.source.look()
        if not get_current_worker().is_cancelled:
            self.call_from_thread(self.show, snapshot)

    def show(self, snapshot: Snapshot) -> None:
        chosen = {name: self.chosen(name) for name in (NEEDS, TASKS)}
        self.looking, self.snapshot = False, snapshot
        self.draw(chosen)

    def on_resize(self) -> None:
        self.draw({name: self.chosen(name) for name in (NEEDS, TASKS)})

    def action_everything(self) -> None:
        self.everything = not self.everything
        self.draw({name: self.chosen(name) for name in (NEEDS, TASKS)})

    def draw(self, chosen: dict[str, object]) -> None:
        """Both tables, with each cursor kept on what it was on (`chosen`), also when that has moved."""
        if (found := self.snapshot) is None:
            return
        width = self.size.width
        needs = [(Text(ago(found.at - need.since)), Text(self.line(need, width))) for need in found.needs]
        self.fill(NEEDS, chosen, ("WAITS", "WHAT"), needs or [(Text(""), Text("nothing that can be seen from here", style="dim"))])
        shown = HEADS if width >= WIDE else ESSENTIAL
        longest = min(LONGEST, width - OTHERS) if width >= WIDE else max(12, width - 42)
        self.lines = [line for name, rows in grouped(found.rows, found.at, self.everything) for line in (name, *rows)]
        self.fill(TASKS, chosen, shown, [self.columns(line, found.at, shown, longest) for line in self.lines])
        self.query_one("#hidden", Static).update(Text(self.left_out(found)))
        self.query_one("#tasks-head", Static).update(Text(f"Tasks  {share(found)}" if found.rows else "Tasks  none in the last 14 days"))
        self.query_one("#notes", Static).update(Text("\n".join(f"Not seen here: {note}" for note in found.notes)))
        self.detail()

    def line(self, need: Need, width: int) -> str:
        return cut(f"{title(need.harness)} in {need.where} {need.text}".replace("\n", " "), max(12, width - 10))

    def left_out(self, found: Snapshot) -> str:
        """The line under the table: how many tasks it does not show, and what is still being read."""
        if any(row.pending for row in found.rows):
            return "Reading pull requests…"
        left = hidden(found)
        if not left:
            return ""
        return "Press a for the ongoing ones only" if self.everything else f"{left} finished or idle: press a to show them"

    def columns(self, row: str | Row, now: float, shown: tuple[str, ...], longest: int) -> tuple[Text, ...]:
        if isinstance(row, str):
            return (Text(row, style="bold"), *(Text("") for _ in shown[1:]))
        named = dict(zip(HEADS, cells(row, now), strict=True))
        named["TASK"] = cut(named["TASK"], longest)
        return tuple(Text(named[head], style=STYLES.get(named[head], "") if head == "STATE" else "") for head in shown)

    def fill(self, name: str, chosen: dict[str, object], heads: tuple[str, ...], lines: list[tuple[Text, ...]]) -> None:
        table, keys = self.table(name), self.keys(name)
        row, top = table.cursor_row, table.scroll_y
        table.clear(columns=True)
        table.add_columns(*heads)
        table.add_rows(lines)
        line = keys.index(chosen[name]) if chosen[name] in keys else min(row, len(lines) - 1)
        line += 0 <= line < len(keys) and isinstance(keys[line], str)  # a group's name is no task; one always follows it
        table.move_cursor(row=line, scroll=False)
        table.scroll_to(y=top, animate=False)

    def keys(self, name: str) -> list[object]:
        if self.snapshot is None:
            return []
        if name == NEEDS:
            return [(need.session, need.since) for need in self.snapshot.needs]
        return [line if isinstance(line, str) else line.key for line in self.lines]

    def chosen(self, name: str) -> object:
        keys, row = self.keys(name), self.table(name).cursor_row
        return keys[row] if 0 <= row < len(keys) else None

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Show the row's details; on a group's name, go on to the next task in the direction the cursor moves."""
        row = event.data_table.cursor_row
        if event.data_table.id == TASKS and 0 <= row < len(self.lines):
            if isinstance(self.lines[row], str):
                event.data_table.move_cursor(row=row - 1 if 0 < row < self.at else row + 1)
                return
            self.at = row
        self.detail()

    def on_descendant_focus(self) -> None:
        self.used = next((name for name in (NEEDS, TASKS) if self.table(name).has_focus), self.used)
        self.detail()

    def current(self) -> Need | Row | None:
        """What the cursor of the table used last is on."""
        if self.snapshot is None:
            return None
        found = self.snapshot.needs if self.used == NEEDS else self.lines
        index = self.table(self.used).cursor_row
        line = found[index] if 0 <= index < len(found) else None
        return None if isinstance(line, str) else line

    def detail(self) -> None:
        chosen = self.current()
        if chosen is None:
            lines = ["" if self.snapshot else "Reading the sessions of the last 14 days…"]
        elif isinstance(chosen, Need):
            lines = [f"{title(chosen.harness)} in {chosen.where}", *chosen.text.split("\n"), *caveats(chosen)]
        else:
            lines = self.described(chosen)
        if chosen is not None and self.answer[0] == (session := session_of(chosen)):
            whose = (
                next((f"{SHORT[part.log.harness]} {named(part.log)}: " for part in chosen.shares if part.log.session == session), "")
                if isinstance(chosen, Row)
                else ""
            )
            lines.insert(1, f"→ {whose}{self.answer[1]}")
        self.query_one("#detail", Static).update(Text("\n".join(lines)))

    def described(self, row: Row) -> list[str]:
        wrote, read = written_and_read(row.main + row.agents, any(part.log.harness != "cursor" for part in row.shares))
        lines = [f"{row.name}  {row.pull} {row.url}".rstrip(), f"  {money(row.cost)}, wrote {wrote} tokens, read {read}"]
        for part in row.shares:
            measured = part.log.harness != "cursor"
            (own, _), (agents, _) = written_and_read(part.main, measured), written_and_read(part.agents, measured)
            spent = f"{money(cost_of([part])):>8}  wrote {own}, its subagents {agents}"
            lines.append(f"  {SHORT[part.log.harness]:<6} {row.states[part.log.session]:<13} {spent}  {named(part.log)}")
        if row.cost.missing:
            lines.append(f"  No price known for: {plain(', '.join(row.cost.missing))}")
        if row.findings:
            lines += ["  Findings of the last review, not fixed or rejected yet:", *(f"    {finding}" for finding in row.findings)]
        if row.unreviewed:
            lines.append(f"  Changed since the last review: {counted(row.unreviewed, 'file')}")
        return lines

    def action_open(self) -> None:
        if chosen := self.current():
            self.ask(session_of(chosen))

    @work(thread=True)
    def ask(self, session: str) -> None:
        found = plain(self.source.reopen(session))
        if not get_current_worker().is_cancelled:
            self.call_from_thread(self.told, session, found)

    def told(self, session: str, found: str) -> None:
        self.answer = session, found
        self.detail()


def named(log: Log) -> str:
    return cut(plain(log.title).replace("\n", " ") or log.session[:8], 60)


def session_of(chosen: Need | Row) -> str:
    """The session `Enter` opens: of a task, the newest of those in the state its row shows."""
    if isinstance(chosen, Need):
        return chosen.session
    return next(session for session, state in chosen.states.items() if state == state_of(chosen))
