"""The reviewer lenses as data: `personas.json` beside this module is the one place a lens is named and described.
Every review module reads its facts from here, so adding or renaming a lens is that file plus its `agents/reviewer-<name>.md`.

Per lens: `layers`, the layer kinds it reads first; `guidance`, its topics in priority order and byte cap; `select`, when
it is required (`code` and `plan`: the reason in a code or a spec/idea review; `paths`: a regex over a changed path;
`structural`, `compat`, `contract`: a structural change, `--compat`, `--contract`; `full`: a full code review, from
`--full`, a `full_review` path or an AGENTS.md change); and the flags `consumers` (its package carries the changed
contracts' consumers), `uncapped_attention`, `uncapped_nits` (in a self review only), `light`(the light tier's one lens), `sliced`, `whole_spec`,
`prompt_files` (its package carries prompt files whole), `line_checks` (its package lists what `line_checks` finds on
the added lines; the `light` lens's does when no such lens is in the run); `split`, the added lines one reviewer of this lens takes, so a
larger diff goes to several, each a piece (`lens_of`); and `skills`: `preload`, the skills its agent file preloads
(`elcap lint` holds the two equal), and `when`, the rules by which its package carries a skill for this run (`SkillRule`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

REGISTRY = Path(__file__).with_name("personas.json")
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class SkillRule:
    """When a lens's code-review package carries skills: `skill`, one by name, or `declared`, every skill declaring
    `skill_paths` less `except`; when a changed path matches `paths` (a regex), by default each skill's own
    `skill_paths`; and only while lens `absent` is not in the run, when given."""

    skill: str = ""
    declared: bool = False
    exclude: tuple[str, ...] = ()
    paths: re.Pattern[str] | None = None
    absent: str = ""


RULE_KEYS = {"skill", "declared", "except", "paths", "absent"}


def skill_rule(name: str, entry: dict) -> SkillRule:
    """One `skills.when` rule; ValueError naming the lens for a key the schema does not have or a rule that picks no skill."""
    if not isinstance(entry, dict) or set(entry) - RULE_KEYS or bool(entry.get("skill")) == bool(entry.get("declared")):
        raise ValueError(f"{REGISTRY}: {name}.skills.when needs objects with one of skill or declared, keys among {sorted(RULE_KEYS)}: {entry!r}")
    return SkillRule(
        str(entry.get("skill") or ""),
        bool(entry.get("declared")),
        tuple(entry.get("except") or ()),
        re.compile(entry["paths"]) if entry.get("paths") else None,
        str(entry.get("absent") or ""),
    )


@dataclass(frozen=True)
class Persona:
    name: str
    layers: frozenset[str]
    topics: tuple[str, ...]
    cap: int
    code: str = ""
    plan: str = ""
    paths: re.Pattern[str] | None = None
    structural: bool = False
    compat: bool = False
    contract: bool = False
    full: bool = False
    consumers: bool = False
    uncapped_attention: bool = False
    uncapped_nits: bool = False
    light: bool = False
    sliced: bool = False
    whole_spec: bool = False
    prompt_files: bool = False
    line_checks: bool = False
    split: int = 0
    preload: tuple[str, ...] = field(default=())
    skill_rules: tuple[SkillRule, ...] = field(default=())


FLAGS = ("consumers", "uncapped_attention", "uncapped_nits", "light", "sliced", "whole_spec", "prompt_files", "line_checks")
SELECT_KEYS = {"code", "plan", "paths", "structural", "compat", "contract", "full"}


def persona(name: str, entry: dict) -> Persona:
    """One registry entry; ValueError naming the lens and key for anything the schema does not have."""
    unknown = set(entry) - {"layers", "guidance", "select", "skills", "split", *FLAGS}
    if unknown:
        raise ValueError(f"{REGISTRY}: {name} has no key {sorted(unknown)[0]!r}")
    select, guidance, skills = entry.get("select") or {}, entry.get("guidance") or {}, entry.get("skills") or {}
    if set(skills) - {"preload", "when"}:
        raise ValueError(f"{REGISTRY}: {name}.skills has no key {sorted(set(skills) - {'preload', 'when'})[0]!r}")
    if set(select) - SELECT_KEYS:
        raise ValueError(f"{REGISTRY}: {name}.select has no key {sorted(set(select) - SELECT_KEYS)[0]!r}")
    if not entry.get("layers") or not guidance.get("topics") or not isinstance(guidance.get("cap"), int):
        raise ValueError(f"{REGISTRY}: {name} needs layers and guidance.topics and guidance.cap")
    split = entry.get("split", 0)
    if isinstance(split, bool) or not isinstance(split, int) or split < 0:
        raise ValueError(f"{REGISTRY}: {name}.split is a number of added lines, got {split!r}")
    return Persona(
        name,
        frozenset(entry["layers"]),
        tuple(guidance["topics"]),
        guidance["cap"],
        code=select.get("code", ""),
        plan=select.get("plan", ""),
        paths=re.compile(select["paths"]) if select.get("paths") else None,
        structural=bool(select.get("structural")),
        compat=bool(select.get("compat")),
        contract=bool(select.get("contract")),
        full=bool(select.get("full")),
        split=split,
        preload=tuple(skills.get("preload") or ()),
        skill_rules=tuple(skill_rule(name, rule) for rule in skills.get("when") or ()),
        **{flag: bool(entry.get(flag)) for flag in FLAGS},
    )


@dataclass(frozen=True)
class Worker:
    """An agent that is not a judging lens (`role: worker`). `name` (the entry's key) is the job the engine looks it up
    by and its guidance kind; `kind`, the name its reply is saved and parsed under; `agent`, its agent file's name;
    `reply`, the class in `core.replies` that parses its reply; `topics` and `cap`, its guidance when it is given any."""

    name: str
    kind: str
    agent: str
    reply: str
    topics: tuple[str, ...] = ()
    cap: int = 0


WORKER_KEYS = {"role", "kind", "agent", "reply", "guidance"}


def worker(name: str, entry: dict) -> Worker:
    """One `role: worker` entry; ValueError naming it and the key for anything the schema does not have."""
    unknown = set(entry) - WORKER_KEYS
    if unknown:
        raise ValueError(f"{REGISTRY}: worker {name} has no key {sorted(unknown)[0]!r}")
    if not entry.get("kind") or not entry.get("agent") or not entry.get("reply"):
        raise ValueError(f"{REGISTRY}: worker {name} needs kind, agent and reply")
    guidance = entry.get("guidance") or {}
    if guidance and (not guidance.get("topics") or not isinstance(guidance.get("cap"), int)):
        raise ValueError(f"{REGISTRY}: worker {name}.guidance needs topics and cap")
    topics, cap = tuple(guidance.get("topics") or ()), guidance.get("cap", 0)
    return Worker(name, entry["kind"], entry["agent"], entry["reply"], topics, cap)


def entries(path: Path, role: str) -> dict[str, dict]:
    """The registry's entries of one `role` (`lens` when an entry names none); ValueError for another schema version or role."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: schema_version {data.get('schema_version')!r} is not {SCHEMA_VERSION}")
    every = data.get("personas") or {}
    for name, entry in every.items():
        if entry.get("role", "lens") not in ("lens", "worker"):
            raise ValueError(f"{path}: {name}.role is {entry['role']!r}, not lens or worker")
    return {name: entry for name, entry in every.items() if entry.get("role", "lens") == role}


def load_workers(path: Path = REGISTRY) -> tuple[Worker, ...]:
    """The workers in file order; ValueError for a kind or agent shared with a lens or another worker."""
    found = tuple(worker(name, entry) for name, entry in entries(path, "worker").items())
    taken = set(entries(path, "lens"))
    kinds = [w.kind for w in found]
    if taken & ({w.name for w in found} | set(kinds)) or len(set(kinds)) != len(kinds) or len({w.agent for w in found}) != len(found):
        raise ValueError(f"{path}: a worker shares its name or kind with a lens, or its kind or agent with another worker")
    return found


def load(path: Path = REGISTRY) -> tuple[Persona, ...]:
    """The lenses in file order; ValueError for another schema version, no lens, or not exactly one `light` lens."""
    found = tuple(persona(name, {k: v for k, v in entry.items() if k != "role"}) for name, entry in entries(path, "lens").items())
    if not found:
        raise ValueError(f"{path} names no lens")
    if sum(entry.light for entry in found) != 1:
        raise ValueError(f"{path}: exactly one lens is `light`")
    return found


ALL = load()
WORKERS = load_workers()
WORKER_BY_NAME = {entry.name: entry for entry in WORKERS}
NAMES = tuple(entry.name for entry in ALL)
BY_NAME = {entry.name: entry for entry in ALL}
LIGHT = next(entry.name for entry in ALL if entry.light)
CODE_BASE = frozenset(entry.name for entry in ALL if entry.code)  # the lenses every code review runs
FULL = tuple(entry.name for entry in ALL if entry.full)  # the lenses a full code review adds to them
PIECE = re.compile(r"(?P<lens>.+)-(?:[2-9]|[1-9]\d+)")


def piece_name(lens: str, number: int) -> str:
    """The name of a split lens's reviewer `number`, from 1: its package, marker and reply carry it. The first keeps the lens's."""
    return lens if number == 1 else f"{lens}-{number}"


def lens_of(name: str) -> str:
    """The lens a reviewer's name belongs to: `name` itself unless it is a later piece of a `split` lens."""
    found = PIECE.fullmatch(name)
    entry = BY_NAME.get(found["lens"]) if found else None
    return entry.name if entry and entry.split else name


def worker_for(job: str) -> Worker:
    """The worker an engine step looks up by its job (`probe`, `verifier`, `resolver`); KeyError when the registry has none."""
    return WORKER_BY_NAME[job]
