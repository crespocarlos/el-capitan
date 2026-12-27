"""Tasks: every session's steps put under the branch they worked on. A task is a repository and a branch; el-capitan
stores none.

Tokens are counted message by message, for the checkout in use at that point, so a session that moves between two
branches is split between them. A subagent starts where its parent was. What no branch can be named for stays apart, as
`unassigned`, and never under the main branch.
"""

from __future__ import annotations

from bisect import bisect
from collections import Counter
from dataclasses import dataclass, field

from core.usage import tokens_of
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
    last: float = 0.0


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


def step_on(walk: Walk, step: Step, places: Places) -> None:
    """Move to where this step worked. Reading the main checkout moves nothing: a session on a branch reads it too."""
    for touch in step.touches:
        root = places.root(touch.path)
        if not root or places.for_one_agent(root):
            continue
        if places.linked(root) or touch.changes:
            walk.root, walk.changed = root, places.branch(root, step.at) if touch.changes else ""


def key_of(walk: Walk, step: Step, places: Places) -> Key:
    """The task of one step, or `NOWHERE` when no branch can be named, or it only read the main branch."""
    own = places.root(step.cwd) if step.cwd else ""
    root = walk.root or own
    if not root:
        return NOWHERE
    branch = places.branch(root, step.at) or (step.branch if root == own and step.branch != "HEAD" else "")
    repo = places.main(root)
    if not branch or places.for_one_agent(root) or (places.default(repo, branch) and walk.changed != branch):
        return NOWHERE
    return repo, branch


def join(logs: list[Log], places: Places) -> Joined:
    ordered = sorted(logs, key=lambda log: (log.agent, log.steps[0].at if log.steps else log.changed))
    for log in ordered:
        for step in log.steps:
            for touch in step.touches:
                places.learn(touch)
    result = Joined({}, Task("", ""), {})
    trails: dict[str, list[tuple[float, Walk]]] = {}
    seen: set[str] = set()  # messages counted in an earlier log: a resumed session copies them into its new one
    parents = {log.session: log for log in ordered if not log.agent}
    for log in ordered:
        walk = beginning(log, trails)
        spent: dict[str, tuple[Key, float, Counter[str]]] = {}
        trail = [] if log.agent else trails.setdefault(log.session, [])
        for step in log.steps:
            step_on(walk, step, places)
            trail.append((step.at, Walk(walk.root, walk.changed)))
            key, at = key_of(walk, step, places), step.at or log.changed
            if step.usage is not None and step.key not in seen:
                spent[step.key] = key, at, tokens_of(step.usage)  # a repeated message: its last entry holds the final count
            elif step.usage is None and key != NOWHERE:
                share_of(result, key, parents.get(log.session, log), at)
            if not log.agent and key != NOWHERE:
                result.current[log.session] = key
        seen |= spent.keys()
        for key, at, tokens in spent.values():
            share = share_of(result, key, parents.get(log.session, log), at)
            (share.agents if log.agent else share.main).update(tokens)
    return result


def beginning(log: Log, trails: dict[str, list[tuple[float, Walk]]]) -> Walk:
    """A subagent starts where its parent was when it began; a session starts nowhere."""
    trail = trails.get(log.session, []) if log.agent and log.steps else []
    index = bisect([at for at, _ in trail], log.steps[0].at) - 1 if trail else -1
    return Walk(trail[index][1].root, trail[index][1].changed) if index >= 0 else Walk()


def share_of(result: Joined, key: Key, log: Log, at: float) -> Share:
    task = result.unassigned if key == NOWHERE else result.tasks.setdefault(key, Task(*key))
    share = task.shares.setdefault(log.session, Share(log))
    share.last = max(share.last, at)
    return share
