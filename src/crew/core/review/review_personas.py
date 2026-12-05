"""The reviewer lenses as data: `personas.json` beside this module is the one place a lens is named and described.
Every review module reads its facts from here, so adding or renaming a lens is that file plus its `agents/reviewer-<name>.md`.

Per lens: `layers`, the layer kinds it reads first; `guidance`, its topics in priority order and byte cap; `select`, when
it is required (`code` and `plan`: the reason in a code or a spec/idea review; `paths`: a regex over a changed path;
`structural`, `compat`, `contract`: a structural change, `--compat`, `--contract`; `full`: a full code review, from
`--full`, a `full_review` path or an AGENTS.md change); and the flags `consumers` (its package carries the changed
contracts' consumers), `uncapped_attention`, `light` (the light tier's one lens), `sliced`, `whole_spec`,
`prompt_files` (its package carries prompt files whole) and `path_skills_left_out`; and `aliases`, the earlier names
that recorded history still uses for it (`current`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

REGISTRY = Path(__file__).with_name("personas.json")
SCHEMA_VERSION = 1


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
    light: bool = False
    sliced: bool = False
    whole_spec: bool = False
    prompt_files: bool = False
    path_skills_left_out: tuple[str, ...] = field(default=())
    aliases: tuple[str, ...] = ()


FLAGS = ("consumers", "uncapped_attention", "light", "sliced", "whole_spec", "prompt_files")
SELECT_KEYS = {"code", "plan", "paths", "structural", "compat", "contract", "full"}


def persona(name: str, entry: dict) -> Persona:
    """One registry entry; ValueError naming the lens and key for anything the schema does not have."""
    unknown = set(entry) - {"layers", "guidance", "select", "path_skills_left_out", "aliases", *FLAGS}
    if unknown:
        raise ValueError(f"{REGISTRY}: {name} has no key {sorted(unknown)[0]!r}")
    select, guidance = entry.get("select") or {}, entry.get("guidance") or {}
    if set(select) - SELECT_KEYS:
        raise ValueError(f"{REGISTRY}: {name}.select has no key {sorted(set(select) - SELECT_KEYS)[0]!r}")
    if not entry.get("layers") or not guidance.get("topics") or not isinstance(guidance.get("cap"), int):
        raise ValueError(f"{REGISTRY}: {name} needs layers and guidance.topics and guidance.cap")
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
        path_skills_left_out=tuple(entry.get("path_skills_left_out") or ()),
        aliases=tuple(entry.get("aliases") or ()),
        **{flag: bool(entry.get(flag)) for flag in FLAGS},
    )


def load(path: Path = REGISTRY) -> tuple[Persona, ...]:
    """The lenses in file order; ValueError for another schema version, no lens, or not exactly one `light` lens."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: schema_version {data.get('schema_version')!r} is not {SCHEMA_VERSION}")
    found = tuple(persona(name, entry) for name, entry in (data.get("personas") or {}).items())
    if not found:
        raise ValueError(f"{path} names no lens")
    if sum(entry.light for entry in found) != 1:
        raise ValueError(f"{path}: exactly one lens is `light`")
    return found


ALL = load()
NAMES = tuple(entry.name for entry in ALL)
BY_NAME = {entry.name: entry for entry in ALL}
LIGHT = next(entry.name for entry in ALL if entry.light)
CODE_BASE = frozenset(entry.name for entry in ALL if entry.code)  # the lenses every code review runs
FULL = tuple(entry.name for entry in ALL if entry.full)  # the lenses a full code review adds to them
ALIASES = {alias: entry.name for entry in ALL for alias in entry.aliases}


def current(name: str) -> str:
    """The lens `name` is called now; any other name unchanged."""
    return ALIASES.get(name, name)
