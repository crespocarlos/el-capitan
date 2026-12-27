"""One look at everything: the sessions of every harness, joined into tasks, with their questions, pull requests and
reviews. `Watch` keeps what it read, so the next look reads only what changed."""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.review.review_records import decided
from core.review.review_vocabulary import EMITTED
from harness.runtime.elcap_hook import hooks_seen
from harness.runtime.questions import plain
from harness.runtime.saved_questions import still_open
from harness.sessions import claude_code, codex, cursor
from harness.sessions.log import Log
from harness.targets import adapters
from lib.files import read_json_object
from lib.runtime import RuntimePaths
from scripts.watch.places import Places
from scripts.watch.pulls import Pulls
from scripts.watch.tasks import NOWHERE, Joined, Key, Share, join

DAYS = 14
READERS = {reader.NAME: reader for reader in (claude_code, codex, cursor)}
RENEW = 30.0  # seconds before branches are asked of git again
QUIET = 600.0  # seconds without a new entry after which an open turn reads as quiet, not working
TURNS = {"ended": "turn ended", "failed": "turn failed", "stopped": "stopped"}


@dataclass
class Need:
    """One thing that waits for the user."""

    harness: str
    session: str
    where: str
    text: str
    since: float


@dataclass
class Row:
    """One task as shown."""

    key: Key
    name: str
    shares: list[Share]
    states: dict[str, str]  # per session id
    main: Counter[str]
    agents: Counter[str]
    last: float
    pull: str = ""
    url: str = ""
    findings: list[str] = field(default_factory=list)  # those of the last review that nobody decided on


@dataclass
class Snapshot:
    at: float
    needs: list[Need]
    rows: list[Row]
    unassigned: Counter[str]
    total: Counter[str]
    notes: list[str]


def title(harness: str) -> str:
    return str(adapters.manifest(harness)["name"])


def undecided(reviews: Path, places: Places, since: float) -> dict[Key, list[str]]:
    """Per task, the findings of its last finished review that have no recorded outcome."""
    newest: dict[Key, tuple[float, Path]] = {}
    for path in reviews.glob("*/*/consolidation.json"):
        try:
            at, root = path.stat().st_mtime, str(read_json_object(path.with_name("manifest.json")).get("root") or "")
        except (OSError, ValueError):
            continue
        checkout = places.root(root) if at >= since else ""
        if checkout and (branch := places.branch(checkout, at)):
            key = places.main(checkout), branch
            newest[key] = max(newest.get(key, (0.0, path)), (at, path))
    found = {}
    for key, (_, path) in newest.items():
        try:
            findings = read_json_object(path, "findings")["findings"]
        except ValueError:
            continue
        done = decided(path.parent)
        left = [item for item in findings if item.get("disposition") in EMITTED and item.get("fingerprint") not in done]
        found[key] = [plain(f"[{item.get('label')}] {item.get('title')}").replace("\n", " ") for item in left]
    return found


class Watch:
    def __init__(self, home: Path, clock: Callable[[], float] = time.time) -> None:
        self.home, self.clock = home, clock
        self.paths = RuntimePaths.default(home)
        self.logs: dict[Path, Log] = {}
        self.places, self.renewed = Places(str(home)), 0.0
        self.pulls = Pulls()
        self.joined = Joined({}, join([], self.places).unassigned, {})
        self.sizes: dict[Path, int] = {}
        self.reviews: dict[Key, list[str]] = {}

    def look(self, wait: bool = False) -> Snapshot:
        """`wait` holds the answer until every pull request is read; a screen shows them once they arrive."""
        now = self.clock()
        since = now - DAYS * 86400
        self.read(since, now)
        self.pulls.refresh({repo for repo, _ in self.joined.tasks}, now, wait)
        running, notes = claude_code.running(self.home)
        states = {entry.session: entry for entry in running}
        silent = bool(notes)
        needs, older = self.needs(states, now, since)
        notes += self.notes(older)
        rows = [self.row(key, states, silent, now) for key in self.joined.tasks]
        rows.sort(key=lambda row: row.last, reverse=True)
        unassigned = self.joined.unassigned.tokens()
        total = sum((row.main + row.agents for row in rows), Counter(unassigned))
        return Snapshot(now, needs, rows, unassigned, total, notes)

    def read(self, since: float, now: float) -> None:
        """Read what the logs gained; join again only when one of them did, or branches may have changed."""
        found: dict[Path, Log] = {}
        for reader in READERS.values():
            for log in reader.logs(self.home, since):
                found[log.path] = reader.read(self.logs.get(log.path, log))
        self.logs, sizes = found, {path: log.offset for path, log in found.items()}
        stale = now - self.renewed >= RENEW
        if stale:
            self.places, self.renewed = self.places.renewed(), now
        if stale or sizes != self.sizes:
            self.joined, self.sizes = join(list(found.values()), self.places), sizes
        self.reviews = undecided(self.paths.reviews, self.places, since)

    def where(self, session: str, cwd: str) -> str:
        key = self.joined.current.get(session, NOWHERE)
        return name_of(key) if key != NOWHERE else Path(cwd).name or "an unknown folder"

    def needs(self, states: dict[str, claude_code.Running], now: float, since: float) -> tuple[list[Need], int]:
        """(what waits for the user, longest first; how many sessions wait since before the look back)."""
        saved = still_open(self.paths.questions, now)
        found = [Need(q.harness, q.session, self.where(q.session, q.cwd), plain(q.text), q.asked) for q in saved]
        asked = {question.session for question in saved}
        logs = {log.session: log for log in self.logs.values() if not log.agent}
        older = 0
        for entry in states.values():
            if not entry.needs or entry.session in asked:
                continue
            if log := logs.get(entry.session):
                found.append(Need(claude_code.NAME, entry.session, self.where(entry.session, entry.cwd), f"waits for {plain(entry.needs)}", log.changed))
            else:
                older += 1
        found += [
            Need(log.harness, log.session, self.where(log.session, log.cwd), f"asks: {plain(log.asks)}", log.asked or log.changed)
            for log in logs.values()
            if log.asks
        ]
        return sorted((need for need in found if need.since >= since), key=lambda need: need.since), older

    def row(self, key: Key, states: dict[str, claude_code.Running], silent: bool, now: float) -> Row:
        task = self.joined.tasks[key]
        shares = sorted(task.shares.values(), key=lambda share: share.last, reverse=True)
        pull = self.pulls.of(*key)
        return Row(
            key,
            name_of(key),
            shares,
            {share.log.session: state(share.log, states, silent, now) for share in shares},
            sum((share.main for share in shares), Counter()),
            sum((share.agents for share in shares), Counter()),
            task.last,
            f"#{pull.number} {pull.state}" if pull else "",
            pull.url if pull else "",
            self.reviews.get(key, []),
        )

    def notes(self, older: int) -> list[str]:
        """What this look could not see, so a short list never reads as nothing to do."""
        notes = []
        present = {log.harness for log in self.logs.values()}
        seen = hooks_seen(self.home).get(codex.NAME)
        if codex.NAME in present and not (isinstance(seen, dict) and "needs_you" in seen):
            notes.append("Codex: approvals are not available until its `PermissionRequest` hook has run once; trust it in Codex with /hooks")
        if cursor.NAME in present:
            notes.append("Cursor: it reports neither tokens nor that an approval waits; look in Cursor")
        for harness in READERS:
            unknown = [log for log in self.logs.values() if log.harness == harness and log.unknown()]
            if unknown:
                versions = ", ".join(sorted({log.version or "unknown" for log in unknown}))
                notes.append(f"{title(harness)}: format not recognised in {len(unknown)} session logs (version {versions}); their tokens are missing")
        if older:
            notes.append(f"Claude Code: {older} more sessions wait for you since over {DAYS} days ago; see `claude agents`")
        for slug, answer in self.pulls.failed():
            age = f"shown as of {ago(self.clock() - answer.read)} ago" if answer.read else "not available"
            notes.append(f"Pull requests of {slug}: {age}: {plain(answer.error)}")
        return notes

    def reopen(self, session: str) -> str:
        """Where the session is open now, asked again, or the command that opens it. Nothing is started."""
        log = next((log for log in self.logs.values() if log.session == session and not log.agent), None)
        if log is None:
            return "its log is gone"
        if log.harness == claude_code.NAME:
            running, notes = claude_code.running(self.home)
            for entry in running:
                if entry.session == session:
                    return f"open in the background: claude attach {session[:8]}" if entry.background else f"open in a terminal, in {entry.cwd}"
            if notes:
                return f"it may still be open. {notes[0]}"
        folder = f"cd {log.cwd} && " if log.cwd and os.path.isdir(log.cwd) and log.harness != cursor.NAME else ""  # noqa: PTH112 - a log's text
        return folder + READERS[log.harness].resume(log, self.home)


def state(log: Log, states: dict[str, claude_code.Running], silent: bool, now: float) -> str:
    """What the session does now, in words its harness's own data supports."""
    if log.harness == claude_code.NAME:
        if entry := states.get(log.session):
            return "needs you" if entry.needs else entry.state
        return "not available" if silent else "closed"
    if log.asks:
        return "needs you"
    if log.turn == "open":
        return "working" if now - log.changed < QUIET else "quiet"
    return TURNS.get(log.turn, "not available")


def name_of(key: Key) -> str:
    return f"{Path(key[0]).name} · {plain(key[1])}"


def ago(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return f"{max(0, int(seconds))}s"
