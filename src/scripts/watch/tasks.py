"""Tasks: every session's steps put under the branch they worked on. A task is a repository and a branch; el-capitan
stores none.

Tokens are counted message by message, for the checkout in use at that point, so a session that moves between two
branches is split between them. A subagent starts where its parent was. What no branch can be named for stays apart, as
`unassigned`, and never under the main branch.
"""

from __future__ import annotations

from bisect import bisect
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from core.usage import price_key, tokens_of
from harness.sessions.log import Log, Step
from scripts.watch.places import Places

Key = tuple[str, str]  # the repository's main checkout, and the branch
NOWHERE: Key = ("", "")


@dataclass
class Share:
    """What one session did for one task."""

    log: Log
    main: Counter[str] = field(default_factory=Counter)
    agents: Counter[str] = field(default_factory=Counter)
    models: dict[str, Counter[str]] = field(default_factory=dict)  # both, per price (`core.usage.price_key`)
    last: float = 0.0
    agents_last: float = 0.0  # when a subagent of it last worked here


@dataclass
class Task:
    repo: str
    branch: str
    shares: dict[str, Share] = field(default_factory=dict)  # per session id

    @property
    def last(self) -> float:
        return max((share.last for share in self.shares.values()), default=0.0)

    def tokens(self) -> Counter[str]:
        return sum((share.main + share.agents for share in self.shares.values()), Counter())


@dataclass
class Walk:
    """Where a session is while its steps are read: the checkout it works in, and the branch it last changed there."""

    root: str = ""
    changed: str = ""


@dataclass
class Joined:
    tasks: dict[Key, Task]
    unassigned: Task
    current: dict[str, Key]  # per session id, the task it worked on last


def models_of(shares: Iterable[Share]) -> dict[str, Counter[str]]:
    found: dict[str, Counter[str]] = {}
    for share in shares:
        for model, tokens in share.models.items():
            found.setdefault(model, Counter()).update(tokens)
    return found


def step_on(walk: Walk, step: Step, at: float, places: Places) -> str:
    """Move to where this step worked, and answer the branch its command made there, if any. Reading the main checkout
    moves nothing, since a session on a branch reads it too; nor does reading another repository."""
    named = ""
    for touch in step.touches:
        root = places.root(touch.path)
        if not root or places.for_one_agent(root):
            continue
        here = walk.root or (places.root(step.cwd) if step.cwd else "")
        if touch.changes:
            named = touch.branch  # git records the switch only after the step's own time
            walk.root, walk.changed = root, named or places.branch(root, at)
        elif places.linked(root) and (not here or places.main(here) == places.main(root)):
            named = named if root == walk.root else ""
            walk.root, walk.changed = root, ""
    return named


def key_of(walk: Walk, step: Step, at: float, places: Places, named: str) -> Key:
    """The task of one step, or `NOWHERE` when no branch can be named, or it only read the main branch."""
    own = places.root(step.cwd) if step.cwd else ""
    root = walk.root or own
    if not root:
        return NOWHERE
    branch = named or places.branch(root, at) or (step.branch if root == own and step.branch != "HEAD" else "")
    repo = places.main(root)
    if not branch or places.for_one_agent(root) or (places.default(repo, branch) and walk.changed != branch):
        return NOWHERE
    return repo, branch


def join(logs: list[Log], places: Places) -> Joined:
    ordered = sorted(logs, key=lambda log: (log.agent, log.steps[0].at if log.steps else log.changed))
    for log in ordered:
        for step in log.steps:
            for touch in step.touches:
                places.learn(touch, step.at or log.changed)
    result = Joined({}, Task("", ""), {})
    trails: dict[str, list[tuple[float, Walk]]] = {}
    seen: set[str] = set()  # messages counted in an earlier log: a resumed session copies them into its new one
    parents = {log.session: log for log in ordered if not log.agent}
    for log in ordered:
        walk = beginning(log, trails)
        spent: dict[str, tuple[Key, float, Step]] = {}
        trail = [] if log.agent else trails.setdefault(log.session, [])
        for step in log.steps:
            at = step.at or log.changed  # Cursor's steps have no time of their own
            named = step_on(walk, step, at, places)
            trail.append((step.at, Walk(walk.root, walk.changed)))
            key = key_of(walk, step, at, places, named)
            if step.usage is not None and step.key not in seen:
                spent[step.key] = key, at, step  # a repeated message: its last entry holds the final count
            elif step.usage is None and key != NOWHERE:
                share_of(result, key, parents.get(log.session, log), at, log.agent)
            if not log.agent and key != NOWHERE:
                result.current[log.session] = key
        seen |= spent.keys()
        for key, at, step in spent.values():
            count(share_of(result, key, parents.get(log.session, log), at, log.agent), step, log.agent)
    return result


def count(share: Share, step: Step, agent: bool) -> None:
    tokens = tokens_of(step.usage or {})
    (share.agents if agent else share.main).update(tokens)
    if any(tokens.values()):  # a message the harness wrote itself names no real model, and used nothing
        share.models.setdefault(price_key(step.model, tokens), Counter()).update(tokens)


def beginning(log: Log, trails: dict[str, list[tuple[float, Walk]]]) -> Walk:
    """A subagent starts where its parent was when it began; a session starts nowhere."""
    trail = trails.get(log.session, []) if log.agent and log.steps else []
    index = bisect([at for at, _ in trail], log.steps[0].at) - 1 if trail else -1
    return Walk(trail[index][1].root, trail[index][1].changed) if index >= 0 else Walk()


def share_of(result: Joined, key: Key, log: Log, at: float, agent: bool) -> Share:
    task = result.unassigned if key == NOWHERE else result.tasks.setdefault(key, Task(*key))
    share = task.shares.setdefault(log.session, Share(log))
    share.last = max(share.last, at)
    if agent:
        share.agents_last = max(share.agents_last, at)
    return share
