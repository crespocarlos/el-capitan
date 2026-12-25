"""A subagent's reply: the dispatch marker tying it to the directory that expects it, the transcript holding it, and
its record, the last fenced `crew-reply` block of JSON, validated against its kind (prose around it is for people).

`write_expect` stores a nonce (and the dispatching harness) in `<name>.expect` and returns the marker line a dispatch
prompt opens with (`lib.cli.MARKER` parses it back); `resolve` finds a stopped subagent's transcript among the hook
event's `transcripts`, then by a nonce scan of its `transcript_dirs`. Each kind is a typed record, `parse` built from it.
"""

from __future__ import annotations

import dataclasses
import json
import re
import secrets
import time
import types
import typing
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal

from crew.core.review.review_vocabulary import EXPLORER, LENSES, PROBE, VERIFIER, AssessmentWord, Kind, Label, ProbeOutcome, VerifyResult
from crew.lib.files import atomic_write, first_user_line
from crew.lib.markdown import fences

Score = Literal[1, 2, 3, 4, 5]
LensName = Literal[LENSES]  # type: ignore[valid-type]  # the judging personas, a closed set read from personas.json
BLOCK_INFO = "crew-reply"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
HOOK_LINE = re.compile(r"(capture-(?:reply|continue)):")
QUOTE_MAX = 80
WAIT = 3.0  # seconds `resolve` polls a candidate transcript that has no user line yet
STEP = 0.2
# The harness this call dispatches in: the tool layer sets it from its process environment (`lib.cli.HARNESS_ENV`).
DISPATCHER: ContextVar[str] = ContextVar("dispatcher", default="")


@dataclass
class Assessment:
    """A lens's judgement on the change as a whole, with the evidence for it."""

    word: AssessmentWord
    clause: str


@dataclass
class Finding:
    """One reviewer finding: `file`/`line` its anchor, `evidence` the `path:line[@sha]` read, `validation` what that
    read showed, `excerpt` the 2-3 evidence lines read at an `@sha` the tool cannot re-read, `fix` prose guidance,
    `suggestion` an exact replacement for the anchored lines. `evidence` and `validation` may be empty:
    whether a record needs them is `check_findings`'s per-record rule, which `review-finish` mends or lists, so one
    bad record never refuses the whole reply."""

    label: Label
    title: str
    kind: Kind
    confidence: Score
    file: str
    line: int
    verified: bool
    evidence: str = ""
    validation: str = ""
    excerpt: str = ""
    comment: str = ""
    fix: str = ""
    suggestion: str = ""
    hunks: list[str] = field(default_factory=list)
    preexisting: bool = False


@dataclass
class Handoff:
    """A serious defect in another lens's lane, raised for that lens when it is not in the run: not a finding."""

    lens: LensName  # pyright: ignore[reportInvalidTypeForm]  # Literal built from personas.json; the parser reads it
    file: str
    line: int
    clause: str


@dataclass
class Review:
    """A reviewer persona: its assessment and its findings (`[]` is a complete review that found nothing); the files
    it read beyond its package (`[]` none, None not said), its code-search note, and its handoffs to other lenses."""

    assessment: Assessment
    findings: list[Finding]
    read_beyond: list[str] | None = None
    code_search_note: str = ""
    handoffs: list[Handoff] = field(default_factory=list)


@dataclass
class Exploration:
    """An explorer: its sections by heading, each a list of grounded items (`path:line` first); `{}` found nothing."""

    sections: dict[str, list[str]]


@dataclass
class Layer:
    """One layer of the map: the hunks a reviewer reads together, what they change and what to scrutinise."""

    id: str
    kind: str
    title: str
    explainer: str
    review_focus: str
    hunks: list[str]
    hunk_notes: dict[str, str] = field(default_factory=dict)


@dataclass
class LayerMap:
    """`layers.json`, which prepare builds from the changed paths: every hunk id in exactly one layer, in reading order."""

    layers: list[Layer]


@dataclass
class ProbeResult:
    """One claim probed: its number in the prompt, the command run, what it printed, and the outcome (`unprobed` when
    it could not run: `observed` names what stopped it)."""

    claim: int
    command: str
    observed: str
    outcome: ProbeOutcome


@dataclass
class Probe:
    """`reviewer-probe`: one result per claim, and whether the tree is as it was (`dirty` lists what is left)."""

    results: list[ProbeResult]
    tree: Literal["clean", "did not restore"]
    dirty: list[str] = field(default_factory=list)


@dataclass
class Settled:
    """One finding as the verifier left it, by its number in the prompt: the `result`, why, and what that result
    needs (`review_verify.violations` holds the rules): the `path:line@sha` head read for `confirmed` and `dropped`, the
    `label` and `fix` and whether the fix `ran` for `confirmed`, the finding it merges `into`, or what is `missing`."""

    finding: int
    result: VerifyResult
    reason: str
    evidence: str = ""
    label: str = ""
    fix: str = ""
    suggestion: str = ""
    tradeoffs: str = ""
    depends_on: list[int] = field(default_factory=list)
    ran: str = ""
    into: int = 0
    missing: str = ""


@dataclass
class Verification:
    """`reviewer-verifier`: one result per numbered finding, and every head file it fetched beyond the package."""

    results: list[Settled]
    fetched: list[str] = field(default_factory=list)


@dataclass
class Claim:
    claim: str
    verify: str


@dataclass
class BuildReport:
    """`crew-builder`: the run's `status`, the task ids it `completed`, the acceptance criteria it met (each by the text
    before ` — verify:`), the claims left to check, and one line per check it ran."""

    schema_version: Literal[1]
    status: Literal["passed", "failed"]
    completed: list[str]
    criteria: list[str]
    unverified_claims: list[Claim]
    checks: list[str]


@dataclass
class ThreadPlan:
    """One review thread's decision: the ids to reply with, the verdict and its score, the edit and the exact reply."""

    thread_id: str
    comment_id: int
    file: str
    reviewer: str
    verdict: Literal["apply", "adapt", "decide", "reject", "defer", "already addressed", "ask", "outdated"]
    confidence: Score
    reply: str
    edit: str = ""


@dataclass
class CheckPlan:
    """One failing CI check's decision: the cause its log shows, the verdict and its score, and the edit. No reply:
    a check has no thread to answer."""

    name: str
    cause: str
    verdict: Literal["apply", "adapt", "decide", "reject", "defer", "ask"]
    confidence: Score
    edit: str = ""


@dataclass
class ResolvePlan:
    """`crew-pr-resolver`: one row per unresolved thread, outdated ones included and those awaiting their reviewer
    left out, and one per failing check."""

    repo: str
    pr: int
    worktree: str
    snapshot: list[str]
    threads: list[ThreadPlan]
    checks: list[CheckPlan] = field(default_factory=list)


KINDS: dict[str, type] = {
    **dict.fromkeys(LENSES, Review),
    EXPLORER: Exploration,
    PROBE: Probe,
    VERIFIER: Verification,
    "crew-builder": BuildReport,
    "crew-pr-resolver": ResolvePlan,
}


def describe(violations: list[str], limit: int = 5) -> str:
    """The one-line reason for `violations`: the first `limit` joined by `; `, then `and N more`. Control characters
    become spaces and a `capture-reply:` or `capture-continue:` marker loses its colon, so the text never breaks the
    hook's line protocol."""
    text = "; ".join(violations[:limit]) + (f"; and {len(violations) - limit} more" if len(violations) > limit else "")
    return HOOK_LINE.sub(r"\1", CONTROL.sub(" ", text))


def quote(value: object) -> str:
    """`value` as `repr` shows it, control characters spaces, cut to `QUOTE_MAX` characters."""
    return repr(CONTROL.sub(" ", value) if isinstance(value, str) else value)[:QUOTE_MAX]


class ReplyError(ValueError):
    """A reply with no valid block: `missing`, `malformed` (not JSON) or `invalid` (not its kind's record); `violations`
    lists everything wrong, `str` is `describe` of it."""

    def __init__(self, reason: Literal["missing", "malformed", "invalid"], detail: str | list[str]) -> None:
        self.violations = [detail] if isinstance(detail, str) else detail
        super().__init__(f"{reason}: {describe(self.violations)}")
        self.reason = reason


def kind_of(agent: str) -> type:
    """The record an agent's reply carries, by its name (`reviewer-` and a plugin prefix dropped); KeyError else."""
    name = agent.rsplit(":", 1)[-1].strip().lower()
    return KINDS[name if name in KINDS else name.removeprefix("reviewer-")]


def record(kind: type, value: object, where: str, found: list[str]) -> object:
    """`value` as the dataclass `kind`: no unknown field, every required one present, a required text non-empty. Each
    violation is appended to `found`, and the result is None when this object or anything in it had one."""
    if not isinstance(value, dict):
        found.append(f"{where} must be an object")
        return None
    start = len(found)
    fields, hints = {f.name: f for f in dataclasses.fields(kind)}, typing.get_type_hints(kind)
    found += [f"{where} has no field {quote(name)} (fields: {', '.join(fields)})" for name in sorted(set(value) - set(fields))]
    built = {}
    for name, spec in fields.items():
        required = spec.default is dataclasses.MISSING and spec.default_factory is dataclasses.MISSING
        if name not in value:
            if required:
                found.append(f"{where}.{name} is missing")
            continue
        built[name] = gather(hints[name], value[name], f"{where}.{name}", found)
        if required and hints[name] is str and isinstance(built[name], str) and not built[name].strip():  # type: ignore[union-attr]
            found.append(f"{where}.{name} is empty")
    return kind(**built) if len(found) == start else None


def build(kind: object, value: object, where: str) -> object:
    """`value` as an instance of the type `kind`, or ReplyError listing every field that does not fit."""
    found: list[str] = []
    built = gather(kind, value, where, found)
    if found:
        raise ReplyError("invalid", found)
    return built


def gather(kind: object, value: object, where: str, found: list[str]) -> object:
    """`build` that appends each violation to `found` and goes on, so one pass names them all; None where one was found."""
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if isinstance(kind, type) and dataclasses.is_dataclass(kind):
        return record(kind, value, where, found)
    if kind is Label and isinstance(value, str):
        label = value.strip()
        value = label[1:-1] if label.startswith("[") and label.endswith("]") else label
    if kind == LensName and isinstance(value, str):  # an agent's name or a capitalised lens is still that lens
        value = value.strip().lower().removeprefix("reviewer-")
    if isinstance(kind, type) and issubclass(kind, StrEnum):  # a closed set, checked as a Literal's
        origin, args = Literal, tuple(member.value for member in kind)
    if origin is Literal:
        if value not in args or isinstance(value, bool):
            found.append(f"{where} is {quote(value)}, not one of {', '.join(map(repr, args))}")
            return None
        return value
    if origin in (typing.Union, types.UnionType):
        return None if value is None and type(None) in args else gather(next(a for a in args if a is not type(None)), value, where, found)
    if origin is list:
        if not isinstance(value, list):
            found.append(f"{where} must be a list")
            return None
        return [gather(args[0], item, f"{where}[{index}]", found) for index, item in enumerate(value)]
    if origin is dict:
        if not isinstance(value, dict):
            found.append(f"{where} must be an object")
            return None
        return {str(key): gather(args[1], item, f"{where}.{quote(key)}", found) for key, item in value.items()}
    if kind is int and (isinstance(value, bool) or not isinstance(value, int)):
        found.append(f"{where} must be an integer")
        return None
    if kind in (str, bool) and not isinstance(value, kind):  # type: ignore[arg-type]
        found.append(f"{where} must be a {kind.__name__}")  # type: ignore[union-attr]
        return None
    return value


def parse(text: str, agent: str) -> typing.Any:
    """The agent's record from the last `crew-reply` block in `text`, or ReplyError."""
    last = next((fence for fence in reversed(fences(text)) if fence.info == BLOCK_INFO), None)
    if last is None:
        raise ReplyError("missing", f"the reply has no ```{BLOCK_INFO} block")
    try:
        value = json.loads(last.body)
    except ValueError as error:
        raise ReplyError("malformed", f"the crew-reply block is not JSON ({error})") from None
    kind = kind_of(agent)
    return build(kind, value, kind.__name__)


def problem(text: str, agent: str) -> str:
    """Empty when `text` ends with a valid block for `agent`, else what is wrong."""
    try:
        parse(text, agent)
    except ReplyError as error:
        return str(error)
    return ""


def write_expect(directory: Path, name: str, harness: str | None = None) -> str:
    """Write a fresh nonce to `<directory>/<name>.expect`, then the dispatching `harness` when one is known (by default
    `DISPATCHER`, which the tool layer sets), and return the marker line for the dispatch prompt; the subagent-stop hook
    saves a reply only when the nonce in its marker equals that one."""
    if not directory.is_dir():
        raise ValueError(f"no such review directory: {directory}")
    nonce, harness = secrets.token_hex(16), DISPATCHER.get() if harness is None else harness
    atomic_write(directory / f"{name}.expect", nonce + "\n" + (harness + "\n" if harness else ""))
    return f"crew-review-out: {directory.resolve()} {name} {nonce}"


def expected(directory: Path, name: str) -> tuple[str, str]:
    """The nonce `<directory>/<name>.expect` holds and the harness that dispatched it, each "" when absent."""
    path = directory / f"{name}.expect"
    words = path.read_text(encoding="utf-8").split() if path.is_file() else []
    return (words[0] if words else "", words[1] if len(words) > 1 else "")


def candidates(event: dict) -> tuple[list[Path], list[Path]]:
    """The named candidates in order, and the folders a nonce scan may search."""
    named, folders = event.get("transcripts"), event.get("transcript_dirs")
    return [Path(path) for path in named if isinstance(path, str)] if isinstance(named, list) else [], [
        Path(path) for path in folders if isinstance(path, str)
    ] if isinstance(folders, list) else []


def scan(folders: list[Path], needle: str, tried: set[Path]) -> Path | None:
    """The newest file in `folders` not tried yet whose first user line holds `needle`."""
    found = []
    for folder in folders:
        try:
            found.extend(path for path in folder.glob("*.jsonl") if path not in tried)
        except OSError:
            continue
    for path in sorted(found, key=lambda item: item.stat().st_mtime if item.exists() else 0, reverse=True):
        if needle in (first_user_line(path) or ""):
            return path
    return None


def resolve(event: dict, wants: Callable[[str], bool], needle: str = "", wait: float = WAIT) -> tuple[Path | None, list[Path]]:
    """The first candidate whose first user line `wants` accepts (with `needle`, a nonce scan of the folders comes
    last), and every candidate tried. Polls while a candidate exists with no user line, up to `wait` seconds."""
    named, folders = candidates(event)
    deadline = time.monotonic() + wait
    while True:
        pending = False
        for path in named:
            line = first_user_line(path) if path.is_file() else None
            if line and wants(line):
                return path, named
            pending = pending or line == ""
        hit = scan(folders, needle, set(named)) if needle else None
        if hit:
            return hit, [*named, hit]
        if not pending or time.monotonic() >= deadline:
            return None, named
        time.sleep(STEP)


def file_facts(path: Path) -> str:
    """`<path> exists=<0|1> bytes=<n> lines=<n>`: never content."""
    try:
        data = path.read_bytes()
    except OSError:
        return f"{path} exists=0"
    lines = data.count(b"\n")
    return f"{path} exists=1 bytes={len(data)} lines={lines}"


def diagnostic(event: dict, tried: list[Path]) -> str:
    """One line on why nothing was found: the harness payload's key names (`keys`), the ids and folders (values, never
    content) and each candidate's size."""
    keys = ",".join(event.get("keys") or []) or "none"
    ids = " ".join(f"{name}={event.get(name) or '-'}" for name in ("harness", "agent_id", "session"))
    folders = ",".join(event.get("transcript_dirs") or []) or "-"
    paths = "; ".join(file_facts(path) for path in tried) or "none"
    return f"keys={keys} {ids} folders={folders} status={event.get('status') or '-'} candidates: {paths}"
