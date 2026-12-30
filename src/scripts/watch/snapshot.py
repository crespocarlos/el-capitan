"""One look at everything: the sessions of every harness, joined into tasks, with their questions, pull requests and
reviews. `Watch` keeps what it read, so the next look reads only what changed."""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from core.review.review_records import decided
from core.review.review_vocabulary import EMITTED
from core.review.review_workspace import not_reviewed
from core.review.review_workspace import read as read_manifest
from core.usage import priced
from harness.runtime.alert import safe
from harness.runtime.elcap_hook import seen_since
from harness.runtime.questions import plain
from harness.runtime.saved_questions import still_open
from harness.sessions import claude_code, codex, cursor
from harness.sessions.log import Log
from harness.targets import adapters
from lib.files import read_json_object
from lib.git import GitError
from lib.runtime import RuntimePaths
from scripts.watch.places import Places
from scripts.watch.pulls import Pulls
from scripts.watch.tasks import NOWHERE, Joined, Key, Share, join, models_of

DAYS = 14
READERS = {reader.NAME: reader for reader in (claude_code, codex, cursor)}
RENEW = 30.0  # seconds before branches are asked of git again
QUIET = 600.0  # seconds without a new entry after which an open turn reads as quiet, not working
MOVED_ON = "moved on"  # the session works on another branch now
TURNS = {"ended": "turn ended", "failed": "turn failed", "stopped": "stopped"}


@dataclass
class Need:
    """One thing that waits for the user."""

    harness: str
    session: str
    where: str
    text: str
    since: float


@dataclass(frozen=True)
class Cost:
    """What the tokens cost at the providers' API list prices, and whose are not in `dollars` because no price is known."""

    dollars: float
    missing: tuple[str, ...] = ()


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
    cost: Cost
    pull: str = ""
    url: str = ""
    findings: list[str] = field(default_factory=list)  # those of the last review that nobody decided on
    pending: bool = False  # its repository's pull requests are still being read for the first time
    deleted: bool = False  # its branch is gone from the repository
    unreviewed: int = 0  # its files that changed since its last review; 0 also when it had none


@dataclass
class Snapshot:
    at: float
    needs: list[Need]
    rows: list[Row]
    unassigned: Counter[str]
    total: Counter[str]
    cost: Cost
    notes: list[str]


def title(harness: str) -> str:
    return str(adapters.manifest(harness)["name"])


def cost_of(shares: Iterable[Share]) -> Cost:
    shares = list(shares)
    spent, missing = priced(models_of(shares))
    unmeasured = {title(share.log.harness) for share in shares if share.log.harness == cursor.NAME}
    return Cost(spent, (*missing, *unmeasured))


def last_reviews(reviews: Path, places: Places, since: float) -> dict[Key, Path]:
    """Per task, the directory of its last finished review."""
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
    return {key: path.parent for key, (_, path) in newest.items()}


def undecided(run: Path) -> list[str]:
    """The findings of a finished review that have no recorded outcome."""
    try:
        findings = read_json_object(run / "consolidation.json", "findings")["findings"]
    except ValueError:
        return []
    done = decided(run)
    left = [item for item in findings if item.get("disposition") in EMITTED and item.get("fingerprint") not in done]
    return [plain(f"[{item.get('label')}] {item.get('title')}").replace("\n", " ") for item in left]


def changed_after(run: Path, branch: str, places: Places, paths: RuntimePaths) -> int:
    """How many of the branch's files differ from what its reviews in the checkout of `run`, its last one, read
    (`not_reviewed`, as `repo_facts` says it); 0 when that checkout is gone or on another branch."""
    checkout = str((read_manifest(run) or {}).get("root") or "")
    if not Path(checkout).is_dir() or places.branch(checkout, 0) != branch:
        return 0
    try:
        return len(not_reviewed(Path(checkout), branch, paths))
    except GitError:
        return 0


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
        self.last: dict[Key, Path] = {}  # per task, its last review
        self.changed: dict[Path, int] = {}  # per review, the files changed since; asked of git as often as branches are
        self.cleared: dict[str, str] = {}  # per question of a log, its text without secrets: checking one starts a process

    def look(self, wait: bool = False) -> Snapshot:
        """`wait` holds the answer until every pull request is read; a screen shows them once they arrive."""
        now = self.clock()
        since = now - DAYS * 86400
        self.read(since, now)
        self.pulls.refresh({repo for repo, _ in self.joined.tasks}, now, wait)
        running, notes = claude_code.running(self.home)
        states = {entry.session: entry for entry in running}
        silent = bool(notes)
        needs = self.needs(states, now, since)
        notes += self.notes(running)
        waiting = {need.session for need in needs}
        rows = [self.row(key, states, waiting, silent, now) for key in self.joined.tasks]
        rows.sort(key=lambda row: row.last, reverse=True)
        unassigned = self.joined.unassigned.tokens()
        total = sum((row.main + row.agents for row in rows), Counter(unassigned))
        shares = [share for task in (*self.joined.tasks.values(), self.joined.unassigned) for share in task.shares.values()]
        return Snapshot(now, needs, rows, unassigned, total, cost_of(shares), notes)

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
        last = last_reviews(self.paths.reviews, self.places, since)
        self.reviews = {key: undecided(run) for key, run in last.items()}
        known = {} if stale else self.changed
        self.changed = {run: known[run] if run in known else changed_after(run, key[1], self.places, self.paths) for key, run in last.items()}
        self.last = last

    def where(self, session: str, cwd: str) -> str:
        key = self.joined.current.get(session, NOWHERE)
        return name_of(key) if key != NOWHERE else Path(cwd).name or "an unknown folder"

    def masked(self, text: str) -> str:
        if text not in self.cleared:
            self.cleared[text] = plain(safe(text))
        return self.cleared[text]

    def needs(self, states: dict[str, claude_code.Running], now: float, since: float) -> list[Need]:
        """What holds a turn up until the user answers, longest wait first."""
        saved = still_open(self.paths.questions, now)
        found = [Need(q.harness, q.session, self.where(q.session, q.cwd), plain(q.text), q.asked) for q in saved]
        asked = {question.session for question in saved}
        logs = {log.session: log for log in self.logs.values() if not log.agent}
        for entry in states.values():
            if entry.needs and entry.session not in asked:
                log = logs.get(entry.session)
                where, text = self.where(entry.session, entry.cwd), f"waits for {plain(entry.needs)}"
                found.append(Need(claude_code.NAME, entry.session, where, text, log.changed if log else now))
        found += [
            Need(log.harness, log.session, self.where(log.session, log.cwd), f"asks: {self.masked(log.asks)}", log.asked or log.changed)
            for log in logs.values()
            if log.asks
        ]
        return sorted((need for need in found if need.since >= since), key=lambda need: need.since)

    def row(self, key: Key, states: dict[str, claude_code.Running], waiting: set[str], silent: bool, now: float) -> Row:
        task = self.joined.tasks[key]
        shares = sorted(task.shares.values(), key=lambda share: share.last, reverse=True)
        pull = self.pulls.of(*key)

        def state_here(share: Share) -> str:
            """What the session does, unless that is on another branch by now and no subagent of it is busy here."""
            session = share.log.session
            if self.joined.current.get(session, key) != key and now - share.agents_last >= QUIET:
                return MOVED_ON
            return "needs you" if session in waiting else state(share.log, states, silent, now)

        return Row(
            key,
            name_of(key),
            shares,
            {share.log.session: state_here(share) for share in shares},
            sum((share.main for share in shares), Counter()),
            sum((share.agents for share in shares), Counter()),
            task.last,
            cost_of(shares),
            f"#{pull.number} {pull.state}" if pull else "",
            pull.url if pull else "",
            self.reviews.get(key, []),
            self.pulls.pending(key[0]),
            self.places.deleted(*key),
            0 if pull and pull.state in ("merged", "closed") or key not in self.last else self.changed[self.last[key]],
        )

    def notes(self, running: list[claude_code.Running]) -> list[str]:
        """What this look could not see, so a short list never reads as nothing to do."""
        notes = []
        present = {log.harness for log in self.logs.values()}
        manifest = self.paths.install_manifest
        seen = seen_since(self.home, manifest.stat().st_mtime if manifest.is_file() else 0.0)
        if codex.NAME in present and "needs_you" not in seen.get(codex.NAME, []):
            notes.append("Codex: approvals may be missing, its hook has not run since the last install; if /hooks in Codex lists it as new, trust it")
        if cursor.NAME in present:
            notes.append("Cursor: it reports neither tokens nor that an approval waits; look in Cursor")
        for harness in READERS:
            unknown = [log for log in self.logs.values() if log.harness == harness and log.unknown()]
            if unknown:
                versions = ", ".join(sorted({log.version or "unknown" for log in unknown}))
                notes.append(f"{title(harness)}: format not recognised in {len(unknown)} session logs (version {versions}); their tokens are missing")
        apart = Counter(entry.account for entry in running if entry.state == claude_code.ASKED and entry.session not in self.joined.current)
        for account, number in apart.items():
            command = f"{claude_code.program_for(account, self.home)} agents"
            notes.append(f"Claude Code: {number} sessions in no task ended their last turn with a question or on a limit: {command}")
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
        command = folder + READERS[log.harness].resume(log, self.home)
        if log.harness != codex.NAME:
            return command
        if any(saved.session == session and saved.pid for saved in still_open(self.paths.questions, self.clock())):
            return f"still open in Codex, in {log.cwd}: answer it there"
        return f"Codex does not say whether it is still open. If it is not: {command}"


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
