#!/usr/bin/env python3
"""Building the reviewer packages and writing them: the diff, the per-persona tail, the prompt tier,
the optional slice, and the size and skip record merged into `manifest.json`.

Order is the cost model: the shared header and the whole diff come first, byte-identical for every
persona, so a cached prefix is paid once per run. Every package is built before any is written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.replies import Layer
from core.repo.guidance import SKILLS_HEADING, SkillTable, run_skills, skill_repos, skills_section
from core.review import review_personas as registry
from core.review.assemble_inputs import (
    CONSUMER_LENSES,
    PERSONAS,
    PRIMARY_KINDS,
    SOURCE_FILE,
    SOURCE_MODES,
    RunConfig,
    changed_paths,
    common,
    decide,
    guidance_block,
    lenses_block,
    prior_section,
    questions_block,
    read_artifact,
    reading_map,
)
from core.review.line_checks import SOURCES, line_hits
from core.review.review_context import context_lines
from core.review.review_coverage import spec_for
from core.review.review_hunks import numbered
from core.review.review_layers import read_layers
from core.review.review_parse import HUNK_HEADER
from core.review.review_personas import SkillRule
from core.review.review_pieces import pieces
from core.review.review_vocabulary import Mode
from core.review.review_workspace import MANIFEST_FILE
from lib.cli import ToolError
from lib.git import GitError, blob_at, rev_parse
from lib.markdown import Section, fence, fill, render_document, render_section

SLICED = tuple(lens.name for lens in registry.ALL if lens.sliced)
DEFINES = re.compile(
    r"\b(?:def|class|function|const|let|var|interface|type|enum|fn|func|struct|trait)"
    r"\s+([A-Za-z_]\w{3,})"
)
MIN_NAME = 4
CONTEXT_HEADING = "## Unchanged files at the PR head"  # what prepare fetched beyond the diff, and what it skipped
LINE_CHECKS_HEADING = "## Line checks"
PR_READS_HEADING = "## What a PR review reads"  # the read rule the `pr-review-reads` hook enforces
SCHEMA_VERSION = 1  # of the `personas` record in manifest.json


@dataclass
class Narrowed:
    """What a persona's package left out or sent whole: the guidance report, the prompt files no elision was safe for."""

    guidance: dict
    whole: list[str] = field(default_factory=list)


def text_of(path: Path, end: str = "") -> str:
    return path.read_text(encoding="utf-8") + end if path.is_file() else ""


def prompt_tier(repo: Path, files: list[str], diff: str, hunks_json: dict | None, narrowed: Narrowed) -> str:
    """The changed prompt files with what the diff already quotes elided; one sent whole is recorded."""
    blocks = []
    for path in files:
        block, elided = full_file(repo, path, diff, hunks_json)
        blocks.append(block)
        narrowed.whole += [] if elided else [path]
    return fill(__name__, "prompt-tier.md") + "\n\n" + "".join(blocks) if blocks else ""


@dataclass
class SkillRun:
    """What a lens's `skills.when` rules are matched against: the changed `paths`, the lenses `selected`, and the
    reviewed checkout's paths `repos` (as configured and resolved, so a symlinked checkout matches as the edit gate's
    cwd does)."""

    paths: list[str]
    selected: list[str]
    repos: tuple[Path, ...]


def rule_names(rule: SkillRule, table: SkillTable) -> list[str]:
    """The skills of `table` one rule names: its `skill`, or each skill declaring `skill_paths` less its `exclude`."""
    if rule.skill:
        return [rule.skill] if rule.skill in table else []
    return [name for name, (pattern, _) in table.items() if pattern is not None and name not in rule.exclude]


def rule_holds(rule: SkillRule, name: str, table: SkillTable, run: SkillRun) -> bool:
    """Whether `rule` carries skill `name` in `run`: its lens `absent` is not selected, and a changed path matches its
    `paths` (the skill's own `skill_paths` by default)."""
    if rule.absent and rule.absent in run.selected:
        return False
    pattern = rule.paths or table[name][0]
    return pattern is not None and any(pattern.search(path) for path in run.paths)


def package_skills(persona: str, table: SkillTable, run: SkillRun | None = None) -> list[str]:
    """The skills a lens's package carries, in table order, by its `skills.when` rules (`review_personas.SkillRule`),
    less any the edit gate limits to other repositories (`skill_repos`). Without `run`, every skill a rule can name."""
    rules = registry.BY_NAME[persona].skill_rules
    if run is None:
        return [name for name in table if any(name in rule_names(rule, table) for rule in rules)]
    gates = skill_repos()
    carried = {name for rule in rules for name in rule_names(rule, table) if rule_holds(rule, name, table, run)}
    return [name for name in table if name in carried and (name not in gates or any(gates[name].search(str(path)) for path in run.repos))]


def sections(persona: str, review_dir: Path, config: RunConfig, diff: str, hunks_json: dict | None, narrowed: Narrowed) -> list[Section]:
    """Everything after the diff, in the order a lens reads it: what the run decided, then what it read from the repo."""
    configured = Path(config.repo or ".")
    repo, prior = configured.resolve(), config.prior_review_dir
    spec = Path(config.spec) if config.spec else None
    consumers = [excerpt(repo, *consumer) for consumer in config.consumers] if persona in CONSUMER_LENSES else []
    prompts = config.prompt_files if registry.BY_NAME[persona].prompt_files else []
    table = run_skills()
    run = SkillRun(changed_paths(diff), list(config.selected), (configured, repo))
    guidance, narrowed.guidance = guidance_block(review_dir, persona, config)
    return [
        Section("# Size gate", config.size_gate.rstrip() + "\n" if config.size_gate else ""),
        Section("## Spec", spec_for(persona, spec.read_text(encoding="utf-8")) + "\n" if spec and spec.is_file() else ""),
        *reading_map(persona, layers_of(review_dir)),
        Section("# Repository guidance", guidance),
        *([prior_section(Path(prior))] if prior else []),
        Section("# Consumers of the changed contracts (unchanged files)", "".join(consumers)),
        Section("# Prompt tier: complete changed prompt and contract files", prompt_tier(repo, prompts, diff, hunks_json, narrowed)),
        Section(SKILLS_HEADING, skills + "\n" if (skills := skills_section(table, package_skills(persona, table, run))) else ""),
        lenses_block(persona, config),
        questions_block(persona, config),
    ]


def build(persona: str, review_dir: Path, config: RunConfig, shared: str, hunks_json: dict | None, sliced: dict | None = None) -> tuple[str, Narrowed]:
    """One persona's package and what was narrowed or elided; `sliced` narrows this lens's diff, `rest` naming who reads
    the other files. The diff is read once, so the prompt tier decides elision on the same bytes the package quotes."""
    diff = (review_dir / "package.diff").read_text(encoding="utf-8")
    deleted_scope = fill(__name__, "deleted-scope.md")
    scope = f"every non-generated hunk; {deleted_scope}"
    if sliced is not None:
        scope = f"sliced to {sliced['files']} of {sliced['of']} files for this lens; the rest are with {sliced['rest']}; {deleted_scope}"
    shown, narrowed = diff if sliced is None else sliced["text"], Narrowed({})
    after = sections(persona, review_dir, config, diff, hunks_json, narrowed)
    checks = line_checks_block(persona, config, shown, changed_paths(diff))
    diff_section = Section(f"# Diff (package.diff — {scope})", fence(numbered(shown), "diff") + "\n")
    return shared + render_document([diff_section, checks, *after]), narrowed


def line_checks_block(persona: str, config: RunConfig, shown: str, paths: list[str]) -> Section:
    """What `line_hits` finds on the added lines this package shows, one line per rule, for the lens that checks them; a
    rule only when the run carries the skill stating it. Empty for every other lens."""
    checking = [name for name in config.selected if registry.BY_NAME[name].line_checks]
    if persona not in (checking or [registry.LIGHT]):
        return Section(LINE_CHECKS_HEADING, "")
    configured = Path(config.repo or ".")
    carried = package_skills(persona, run_skills(), SkillRun(paths, list(config.selected), (configured, configured.resolve())))
    places: dict[str, list[str]] = {}
    for hit in line_hits(shown):
        if not (skill := SOURCES[hit.rule]) or skill in carried:
            places.setdefault(hit.rule, []).append(f"`{hit.file}:{hit.line}`")
    listed = "\n".join(f"- {rule} ({SOURCES[rule] or 'compare with the sibling tests'}): {', '.join(found)}" for rule, found in places.items())
    return Section(LINE_CHECKS_HEADING, fill(__name__, "line-checks.md", hits=listed) + "\n" if listed else "")


def write_packages(review_dir: Path, assembled: list[tuple]) -> list[str]:
    """Write each package; one line each with its size plus whatever the run narrowed or sent whole."""
    lines = []
    for persona, content, report in assembled:
        (review_dir / f"{persona}.in.md").write_text(content, encoding="utf-8")
        dropped = report.guidance["dropped"]
        count = sum(len(v) for v in dropped.values())
        sections_dropped = "; ".join(f"{p.split('/')[-1]}: {', '.join(v)}" for p, v in dropped.items() if v)
        notes = [
            f"guidance narrowed, {count} section(s) dropped: {sections_dropped}" if count else "",
            report.guidance.get("note") or "",
            "prompt files sent whole (elision unsafe): " + ", ".join(p.split("/")[-1] for p in report.whole) if report.whole else "",
        ]
        notes = [note for note in notes if note]
        lines.append(f"{persona:<15} {len(content):>7} bytes" + (f"  [{' | '.join(notes)}]" if notes else ""))
    return lines


def staged_text(repo: Path, path: str) -> str:
    """The staged content of a tracked file (what a staged review judges), else the working tree.

    Outside a repository or for an untracked file the working tree is the source, and the label says so.
    """
    try:
        return blob_at(repo, f":{path}")
    except GitError:
        return (repo / path).read_text(encoding="utf-8")


def is_staged(repo: Path, path: str) -> bool:
    """True when `path` has an index entry; the index is the only place `blob_at` reads."""
    try:
        rev_parse(repo, f":{path}")
    except GitError:
        return False
    return True


def subsection(heading: str, fenced: str) -> str:
    """One quoted file or excerpt: its heading, then its fence and a blank line."""
    return render_section(Section(heading, fenced + "\n\n"))


def excerpt(repo: Path, path: str, start: int, end: int, label: str) -> str:
    """A numbered slice of a file, for the consumer excerpts a code lens receives."""
    lines = staged_text(repo, path).splitlines()[start - 1 : end]
    body = "\n".join(f"{start + index}: {line}" for index, line in enumerate(lines))
    language = Path(path).suffix.lstrip(".") or "text"
    return subsection(f"### `{path}:{start}-{end}` ({label})", fence(body, language))


def covered_lines(diff: str, hunks_json: dict | None, path: str) -> tuple[set[int], bool]:
    """New-side lines of `path` that the diff quotes, and whether elision is safe for this file."""
    in_file = False
    new_no = 0
    lines: set[int] = set()
    hunks_seen = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            in_file = line.endswith(f" b/{path}")
            continue
        if not in_file:
            continue
        header = HUNK_HEADER.match(line)
        if header:
            new_no = int(header.group(3))
            hunks_seen += 1
            continue
        if line.startswith("+") and not line.startswith("+++") or line.startswith(" "):
            lines.add(new_no)
            new_no += 1
    if hunks_json is None:
        return lines, False
    expected = next((len(f["hunkIds"]) for f in hunks_json.get("files", []) if f.get("path") == path), 0)
    return lines, expected > 0 and hunks_seen == expected


def full_file(repo: Path, path: str, diff: str, hunks_json: dict | None) -> tuple[str, bool]:
    """A complete file, eliding the lines the diff already carries when that is provably safe."""
    text = staged_text(repo, path)
    source = "staged content" if is_staged(repo, path) else "working tree, not staged"
    covered, safe = covered_lines(diff, hunks_json, path)
    if not safe or not covered:
        return subsection(f"### `{path}` (complete file, {source}; sent whole, so no line lives only in the diff)", fence(text, "text")), False
    out: list[str] = []
    run_start = 0
    index = 0
    for line in text.splitlines():
        index += 1
        if index not in covered:
            if run_start:
                # One marker per contiguous run, named by its real bounds, so the reader knows
                # exactly which lines to look up above rather than guessing at a span.
                out.append(f"… (lines {run_start}-{index - 1} are in the diff above)")
                run_start = 0
            out.append(f"{index}: {line}")
        elif not run_start:
            run_start = index
    if run_start:
        out.append(f"… (lines {run_start}-{index} are in the diff above)")
    body = "\n".join(out)
    return subsection(f"### `{path}` (complete file, {source}; changed lines elided — they are in the diff above)", fence(body, "text")), True


def split_diff(diff: str) -> dict[str, str]:
    """`{path: that file's diff text}` in diff order."""
    blocks = re.split(r"(?m)^(?=diff --git )", diff)
    blocks = [b for b in blocks if b.startswith("diff --git ")]
    return dict(zip(changed_paths(diff), blocks))


def names_defined(path: str, text: str) -> set[str]:
    """Symbols a file's changed lines define, plus its module stem."""
    changed = "\n".join(line[1:] for line in text.splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---"))
    found = set(DEFINES.findall(changed))
    stem = Path(path).stem
    if len(stem) >= MIN_NAME:
        found.add(stem)
    return found


def mentions(text: str, names: set[str]) -> bool:
    return any(re.search(rf"\b{re.escape(name)}\b", text) for name in names)


def closure(seed: set[str], files: dict[str, str]) -> set[str]:
    """`seed` plus every file linked to it by a changed name, to a fixpoint."""
    chosen = set(seed)
    defined = {path: names_defined(path, text) for path, text in files.items()}
    grown = True
    while grown:
        grown = False
        for path, text in files.items():
            if path in chosen:
                continue
            callers = any(mentions(text, defined[s]) for s in chosen)
            callees = mentions("\n".join(files[s] for s in chosen), defined[path])
            if callers or callees:
                chosen.add(path)
                grown = True
    return chosen


def seed_files(persona: str, layers: list[Layer], hunk_file: dict[str, str]) -> set[str]:
    kinds = PRIMARY_KINDS[persona]
    return {hunk_file[h] for layer in layers if layer.kind in kinds for h in layer.hunks if h in hunk_file}


def plan(layers: list[Layer], hunks_json: dict | None, diff: str, packaged: list[str]) -> tuple[dict[str, dict], str]:
    """`({persona: {files, of, closure, paths}}, note)`; empty plan with a note when nothing is sliced."""
    files = split_diff(diff)
    hunks = (hunks_json or {}).get("hunks") or []
    if not layers or not hunks or not files:
        return {}, "slicing needs a layer map and a hunk index; every lens gets the whole diff"
    hunk_file = {h["id"]: h["file"] for h in hunks if isinstance(h, dict) and "id" in h and "file" in h}
    sliced: dict[str, dict] = {}
    for persona in SLICED:
        if persona not in packaged:
            continue
        seed = seed_files(persona, layers, hunk_file) & set(files)
        chosen = closure(seed, files) if seed else set()
        if not chosen or chosen >= set(files):
            continue
        sliced[persona] = {"files": len(chosen), "of": len(files), "closure": sorted(chosen - seed), "paths": [p for p in files if p in chosen]}
    full = [p for p in packaged if p not in sliced]
    covered = set(hunk_file) if full else {h for n in sliced.values() for h, f in hunk_file.items() if f in n["paths"]}
    if covered != set(hunk_file):
        return {}, "coverage gate: a hunk would reach no persona; every lens gets the whole diff"
    return sliced, ""


def slice_text(diff: str, paths: list[str]) -> str:
    """The diff restricted to `paths`, in diff order."""
    files = split_diff(diff)
    return "".join(files[p] for p in files if p in set(paths))


def layers_of(review_dir: Path) -> list[Layer] | None:
    """The run's layer map, or None when it has none."""
    path = review_dir / "layers.json"
    return read_layers(path) if path.is_file() else None


def source_package(persona: str, review_dir: Path, config: RunConfig, shared: str) -> tuple[str, Narrowed]:
    """A spec or idea review's package: the shared header, the reviewed text, the guidance and the questions."""
    narrowed = Narrowed({})
    guidance, narrowed.guidance = guidance_block(review_dir, persona, config)
    source = Section(f"# The {config.mode_kind} under review", text_of(review_dir / SOURCE_FILE))
    parts = [source, Section("# Repository guidance", guidance), lenses_block(persona, config), questions_block(persona, config)]
    return shared + render_document(parts), narrowed


def assemble_run(review_dir: Path, config: RunConfig, hunks_json: dict | None) -> tuple[list[tuple], dict, dict, str]:
    """`(assembled, skipped, sliced, note)`; nothing is written."""
    if config.mode_kind in SOURCE_MODES:  # no diff and no hunks: one package per lens asked
        head = common(review_dir, config)
        return [(p, *source_package(p, review_dir, config, head)) for p in PERSONAS if p in config.selected], {}, {}, ""
    diff = (review_dir / "package.diff").read_text(encoding="utf-8")
    packaged, skipped = decide(config)
    sliced, note = ({}, "")
    if config.slice:
        sliced, note = plan(layers_of(review_dir) or [], hunks_json, diff, packaged)
    head = common(review_dir, config)
    assembled = []
    for persona in packaged:
        for name, cut in cuts(persona, diff, sliced):
            content, report = build(persona, review_dir, config, head, hunks_json, cut)
            assembled.append((name, content, report))
    return assembled, skipped, sliced, note


def cuts(persona: str, diff: str, sliced: dict[str, dict]) -> list[tuple[str, dict | None]]:
    """Each package a lens gets: its name and the part of the diff it shows (None: all of it). One, unless the lens is
    `split` and the diff is over its size."""
    if persona in sliced:
        return [(persona, {**sliced[persona], "text": slice_text(diff, sliced[persona]["paths"]), "rest": "the lenses that read the whole diff"})]
    limit = registry.BY_NAME[persona].split
    files = split_diff(diff) if limit else {}
    parts = pieces(files, limit) if files else []
    if len(parts) < 2:  # noqa: PLR2004 - one piece is the whole diff
        return [(persona, None)]
    rest = f"the other {len(parts) - 1} reviewers of this lens" if len(parts) > 2 else "another reviewer of this lens"  # noqa: PLR2004
    return [
        (registry.piece_name(persona, number), {"files": len(paths), "of": len(files), "text": slice_text(diff, paths), "rest": rest})
        for number, paths in enumerate(parts, 1)
    ]


def assemble(review_dir: Path, config: RunConfig, excerpts: str = "") -> tuple[list, list[str]]:
    """Every persona's package written, with the PR-head excerpts dispatch rendered appended, and the size, skip and
    slice lines; `ToolError` when an input is unreadable."""
    try:
        hunks_path = review_dir / "hunks.json"
        assembled, skipped, sliced, note = assemble_run(review_dir, config, read_artifact(hunks_path, "the hunk index") if hunks_path.is_file() else None)
    except ValueError as error:
        raise ToolError("review", str(error), "assemble", hint="run review_prepare again for a fresh review_dir", exit=2) from error
    reads = fill(__name__, "pr-reads.md", head=f"{review_dir}/head/") if config.mode_kind == Mode.PR else ""
    extra = render_document([Section(PR_READS_HEADING, reads), Section("## PR-head excerpts", excerpts), Section(CONTEXT_HEADING, context_lines(review_dir))])
    assembled = [(persona, content + extra, rest) for persona, content, rest in assembled]
    lines = write_packages(review_dir, assembled)
    sizes = {persona: len(content) for persona, content, _ in assembled}
    lines += size_report(sizes, max(sizes.values(), default=0), skipped, sliced) + ([f"slice: {note}"] if note else [])
    record(review_dir, sizes, skipped, sliced)
    return assembled, lines


def size_report(sizes: dict[str, int], full: int, skipped: dict[str, str], sliced: dict[str, dict]) -> list[str]:
    """The lines printed after the packages: bytes per persona against the full-diff package size."""
    lines = []
    for persona, size in sizes.items():
        share = f"{round(100 * size / full)}% of the largest" if full else "n/a"
        note = sliced.get(persona)
        lines.append(
            f"size: {persona:<15} {size:>7} bytes ({share})"
            + (f"; sliced {note['files']} of {note['of']} files, +{len(note['closure'])} by closure" if note else "")
        )
    lines += [f"skipped: {persona}: {reason}" for persona, reason in skipped.items()]
    return lines


def record(review_dir: Path, sizes: dict[str, int], skipped: dict[str, str], sliced: dict[str, dict]) -> Path:
    """Merge the decisions and sizes into `manifest.json`, keeping whatever the manifest already holds."""
    target = review_dir / MANIFEST_FILE
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload["personas"] = {
        "schema_version": SCHEMA_VERSION,
        "packaged": sorted(sizes),
        "bytes": sizes,
        "skipped": [{"persona": p, "reason": r} for p, r in sorted(skipped.items())],
        "sliced": {p: {"files": n["files"], "of": n["of"], "closure": n["closure"]} for p, n in sliced.items()},
    }
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
