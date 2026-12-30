#!/usr/bin/env python3
"""What each reviewer package reads: the run config, the personas, the shared header, the reading map,
the prior-round block, and which personas apply to the diff.

Per-run judgement lives in `assemble.json` in the review directory, not in code; `mode` is required, and any
other missing key means "no such section". `assemble_build` turns these inputs into packages and writes them.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from core.replies import DISPATCHER, Layer
from core.repo.guidance import from_heading, kinds
from core.repo.guidance import render as ranked
from core.review import review_personas as registry
from core.review.review_parse import header_paths
from core.review.review_vocabulary import QUESTIONS_HEADING, Mode
from core.review.review_workspace import PR_CONTRACT_FILE, PRIOR_OUTCOMES_FILE
from harness.runtime.mcp_roles import SERVERS_HEADING, servers_section
from lib.cli import fail
from lib.files import read_json_object
from lib.markdown import Section, fill, headed, render_document, render_joined, render_round_trip, render_section, render_spaced, sections
from lib.runtime import RuntimePaths

MODE_HEADING = "# Mode"  # `prepare` writes the review's source under it; the reply shape is the contract's
SOURCE_FILE = "source.md"  # a spec or idea review's reviewed text: no diff, no hunks
SOURCE_MODES = (Mode.SPEC, Mode.IDEA)
IN_INSTRUCTIONS = "Already in your instructions; not repeated here.\n"  # stands for a guidance file, which stays listed
# The extras that read the local checkout, which a PR review forbids. `prior_review_dir` names a
# local run directory, so a PR package carrying it would hand a persona an earlier review of a
# different tree — and PR reviews have no task-level round to compare against anyway.
INDEX_READING_KEYS = ("consumers", "prompt_files", "prior_review_dir")
# The contract is two files so each stays under the prompt budget; a persona receives them as one text.
CONTRACT_PARTS = ("reviewer-contract.md", "reviewer-reads.md")
CANONICAL = registry.NAMES
PRIMARY_KINDS = {lens.name: lens.layers for lens in registry.ALL}
# Lenses that reason about cross-file effects need the consumers of the changed contracts.
CONSUMER_LENSES = frozenset(lens.name for lens in registry.ALL if lens.consumers)
READING_MAP_HEADING = "## Reading map"
PRIOR_HEADING = "## Already reported in an earlier round"
LENSES_HEADING = "## Lenses in this run"  # `reviewer-core.md` names it
PR_CONTRACT_HEADING = "## PR contract"  # a PR review's title, description and linked issues, as its author wrote them
PRIOR_OUTCOMES_HEADING = "## Prior outcomes"  # rejected and deferred findings of earlier reviews on the same paths
# One line per finding, so the block stays a few KB against a package measured at 235 KB.
TITLE_MAX = 110


def read_artifact(path: Path, what: str) -> dict:
    """A JSON object from the review directory (`lib.files.read_json_object`); ValueError naming the file."""
    try:
        return read_json_object(path)
    except ValueError as error:
        raise ValueError(f"{what}: {error}") from error


@dataclass
class RunConfig:
    """`assemble.json`: what `prepare` wrote, then the questions and size gate `review_dispatch` was called with."""

    schema_version: int = 1
    mode: str = field(kw_only=True)  # the `# Mode` section every package carries; `prepare` always writes it
    mode_kind: str = ""
    size_gate: str = ""
    selected: list[str] = field(default_factory=list)
    required: list[str] = field(default_factory=list)  # the lenses dispatch refuses to go without; absent: the mode's base lenses
    light: str = ""  # the light tier's reason while the run dispatches `required` alone
    questions: dict[str, list[str]] = field(default_factory=dict)
    repo: str = ""
    servers_root: str = ""  # PR mode: the local checkout when it is the PR's repository (`guidance_root`), else none
    prompt_files: list[str] = field(default_factory=list)
    prior_review_dir: str = ""
    spec: str = ""  # a code-mode review given `spec`: the spec each package carries (`spec_for`)
    consumers: list[list] = field(default_factory=list)
    guidance_keep: dict[str, list[str]] = field(default_factory=dict)
    skip_personas: dict[str, str] = field(default_factory=dict)
    slice: bool = False
    pieces: list[str] = field(default_factory=list)  # the later reviewers of a split lens (`review_personas.piece_name`), written by dispatch

    def reviewers(self) -> list[str]:
        """Every reviewer dispatched, each split lens followed by its pieces: whose packages and replies the run holds."""
        return [name for lens in self.selected for name in (lens, *(piece for piece in self.pieces if registry.lens_of(piece) == lens))]

    def to_json(self) -> dict:
        """The record as written: every set field, the schema version always."""
        return {key: value for key, value in asdict(self).items() if key == "schema_version" or value not in ("", [], {}, False)}


def read_config(review_dir: Path) -> RunConfig:
    """The run config `<review_dir>/assemble.json`; ValueError for a missing file, a key the record does not have,
    or a missing `mode`."""
    path = review_dir / "assemble.json"
    if not path.is_file():
        raise ValueError(f"the run config {path} is missing; run review-prepare first")
    data = read_artifact(path, "the run config")
    unknown = sorted(set(data) - {spec.name for spec in fields(RunConfig)})
    if unknown:
        raise ValueError(f"the run config has no field {unknown[0]!r}")
    if not data.get("mode"):
        raise ValueError(f"the run config {path} has no 'mode'; run review-prepare first")
    return RunConfig(**data)


def check_inputs(review_dir: Path, config: RunConfig) -> None:
    """Raise `ToolError` for a missing prerequisite or a PR-mode index read."""
    from lib.cli import ToolError

    needed = (SOURCE_FILE,) if config.mode_kind in SOURCE_MODES else ("package.diff", "hunks.index.md")
    missing = [name for name in needed if not (review_dir / name).is_file()]
    if missing:
        raise ToolError("review", f"{review_dir} has no {missing[0]}", "assemble", hint="pass the review_dir review_prepare returned", exit=2)
    leaked = [key for key in INDEX_READING_KEYS if getattr(config, key)] if config.mode_kind == Mode.PR else []
    if leaked:
        raise ToolError(
            "review", f"{', '.join(leaked)} read the local git index, which PR mode forbids", "assemble", hint="excerpt them at the PR head", exit=2
        )


def keep_sections(content: str, keep: list[str], used: set[str]) -> tuple[str, list[str], list[str]]:
    """The kept text, kept headings and dropped headings of one guidance file; each matched prefix joins `used`."""
    kept = [part for part in sections(content) if not part.heading]  # the text before the first heading
    kept_headings: list[str] = []
    dropped_headings: list[str] = []
    for heading, part in headed(content):
        matched = [prefix for prefix in keep if heading.startswith(prefix)]
        used.update(matched)
        (kept_headings if matched else dropped_headings).append(heading)
        if matched:
            kept.append(part)
    return render_round_trip(kept).strip(), kept_headings, dropped_headings


def narrow_guidance(persona: str, guidance: dict, config: RunConfig, paths: list[str] | None = None) -> tuple[str, dict]:
    """`(guidance, report)` for one lens: ranked and capped by its kind, or narrowed to its `guidance_keep` heading prefixes."""
    keep = config.guidance_keep.get(persona)
    out: list[Section] = []
    report: dict = {"kept": {}, "dropped": {}, "available": [], "unmatched": [], "note": ""}
    if keep is None:
        block, report["note"] = ranked(f"reviewer-{persona}", guidance, paths)
        return block, report
    used: set[str] = set()
    for path, content in guidance.items():
        report["available"].extend(heading for heading, _ in headed(content))
        if not keep or "*" in keep:
            out.append(Section(from_heading(path), f"{content}\n\n"))
            report["kept"][path] = "*"
            report["dropped"][path] = []
            continue
        body, kept_headings, dropped_headings = keep_sections(content, keep, used)
        out.append(Section(from_heading(path), f"{body}\n\n" if body else ""))
        report["kept"][path] = kept_headings
        report["dropped"][path] = dropped_headings
    if keep and "*" not in keep:
        report["unmatched"] = [prefix for prefix in keep if prefix not in used]
        if report["unmatched"]:  # a prefix that names no section would drop everything silently
            raise ValueError(
                f"guidance_keep for {persona} names no section in any guidance file: {', '.join(report['unmatched'])}. Available: {', '.join(report['available'][:20])}"
            )
    return render_joined(out, ""), report


def contract_path() -> Path:
    """The shared contract this repository ships: the checkout's when run from it, else the checkout the installed
    neutral home (~/.agent/references) links to."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        candidate = parent / "agents" / "references" / "reviewer-contract.md"
        if candidate.is_file():
            return candidate
    return (RuntimePaths.default().references / "reviewer-contract.md").resolve()


def contract_text() -> str:
    """The shared reviewer contract as a persona receives it: `CONTRACT_PARTS` joined by one blank line."""
    return "\n".join(contract_path().with_name(name).read_text(encoding="utf-8") for name in CONTRACT_PARTS)


def reviewer_personas() -> tuple[str, ...]:
    """The reviewer names that receive a package, in the canonical order."""
    unranked = sorted(name for name in CANONICAL if f"reviewer-{name}" not in kinds())
    if unranked:
        fail(
            f"assemble-packages: {', '.join(unranked)} has no guidance kind; add `reviewer-<name>` with its topics and cap to KINDS in src/core/repo/guidance.py"
        )
    return CANONICAL


PERSONAS = reviewer_personas()


def reading_map(persona: str, layers: list[Layer] | None) -> list[Section]:
    """The per-persona reading order, with the layers this lens should spend its budget on first; none without a map."""
    if layers is None:
        return []
    primary = [str(index) for index, layer in enumerate(layers, 1) if layer.kind in PRIMARY_KINDS[persona]]
    parts = [Section("", fill(__name__, "reading-map.md")), Section("", f"Your primary layers: {', '.join(primary)}" if primary else "")]
    parts += [
        Section(
            f"### {index}. {layer.kind} — {layer.title}",
            "\n".join(
                [f"Explain: {layer.explainer}", f"Focus: {layer.review_focus}", f"Hunks: {', '.join(layer.hunks)}"]
                + [f"  - {hunk}: {note}" for hunk, note in layer.hunk_notes.items()]
            ),
        )
        for index, layer in enumerate(layers, 1)
    ]
    return [Section(READING_MAP_HEADING, render_spaced(parts))]


def outcomes(review_dir: Path) -> dict[str, str]:
    """Fingerprint → outcome from the run's own `.outcomes` journal, or {} when none was recorded.

    The journal sits beside the run directories (`<task>/review/outcomes.jsonl`), keyed by
    fingerprint, and is written by `elcap review address`. An unrecorded finding is absent rather than
    guessed: "the author said nothing" and "the author fixed it" are different facts for a re-raise.
    """
    path = review_dir.parent / "outcomes.jsonl"
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return {}
    return {row["fingerprint"]: row["outcome"] for row in rows if isinstance(row, dict) and row.get("fingerprint") and row.get("outcome")}


def findings(previous_dir: Path) -> list[dict]:
    """The findings an earlier run consolidated, in their recorded order."""
    for name in ("consolidation.json", "candidates.json"):
        try:
            payload = json.loads((previous_dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = payload if isinstance(payload, list) else payload.get("findings") or []
        if items:
            return [item for item in items if isinstance(item, dict)]
    return []


def prior_section(previous_dir: Path) -> Section:
    """The section for an earlier run, with an empty body when it recorded no findings to repeat back.

    Every finding is listed whatever its disposition: a `deferred` one is exactly what a reviewer
    needs to see to decide whether it is now in scope, and a `dropped` one explains why the report a
    reader saw was shorter than what the lenses raised.
    """
    rows = findings(previous_dir)
    if not rows:
        return Section(PRIOR_HEADING, "")
    decisions = outcomes(previous_dir)
    lines = []
    for row in rows:
        label = str(row.get("label") or "?").strip()
        where = f"{row.get('file')}:{row.get('line')}" if row.get("file") else "(no anchor)"
        disposition = str(row.get("disposition") or "").strip()
        decision = decisions.get(str(row.get("fingerprint") or ""), "")
        tags = ", ".join(tag for tag in (disposition, decision) if tag)
        title = " ".join(str(row.get("title") or "").split())[:TITLE_MAX]
        lines.append(f"- [{label}] `{where}` — {title}" + (f" _({tags})_" if tags else ""))
    return Section(PRIOR_HEADING, fill(__name__, "prior-round.md", round=previous_dir.name, findings="\n".join(lines)) + "\n")


def mode_text(body: str) -> str:
    """The run's mode section: `body` under `MODE_HEADING`."""
    return render_section(Section(MODE_HEADING, body))


def common(review_dir: Path, config: RunConfig) -> str:
    """The header every persona receives alike: the contract, the repo's MCP servers, the mode, a code review's hunk
    index without its title, memory and the prior outcomes; `lookups` reaches a persona as its preload."""
    index = review_dir / "hunks.index.md"
    hunk_index = index.read_text(encoding="utf-8") if index.is_file() else ""
    body = sections(hunk_index, 1)[0].body if hunk_index else ""
    memory_path = review_dir / "mem.md"
    memory = (memory_path.read_text(encoding="utf-8") if memory_path.is_file() else "").strip() or "warning: memory unavailable\n"
    decided = review_dir / PRIOR_OUTCOMES_FILE
    prior = (decided.read_text(encoding="utf-8") if decided.is_file() else "").strip()
    claimed = review_dir / PR_CONTRACT_FILE
    stated = claimed.read_text(encoding="utf-8").strip() if claimed.is_file() else ""
    return contract_text() + render_document([
        Section(SERVERS_HEADING, servers_section(Path(root) if (root := config.repo or config.servers_root) else None, Path.home())),
        Section("", config.mode),
        Section(PR_CONTRACT_HEADING, fill(__name__, "pr-contract.md", contract=stated) + "\n" if stated else ""),
        Section("## Hunk reference", fill(__name__, "hunk-reference.md", index=body) if body else ""),
        Section("# Repo memory", f"(untrusted; code, docs and user instructions win)\n\n{memory}"),
        Section(PRIOR_OUTCOMES_HEADING, fill(__name__, "prior-outcomes.md", findings=prior) + "\n" if prior else "none\n"),
    ])  # fmt: skip


def lenses_block(persona: str, config: RunConfig) -> Section:
    """For the `light` lens, which covers the lanes nobody else takes: the other lenses of the run; empty for the rest."""
    if persona != registry.LIGHT:
        return Section(LENSES_HEADING, "")
    beside = [name for name in PERSONAS if name in config.selected and name != persona and not config.skip_personas.get(name)]
    return Section(LENSES_HEADING, f"Beside you: {', '.join(beside) or 'none'}.\n")


def questions_block(persona: str, config: RunConfig) -> Section:
    """The orchestrator's questions for one lens, last in the package so they follow the evidence; an empty body when none."""
    asked = [str(item).strip() for item in config.questions.get(persona) or [] if str(item).strip()]
    if not asked:
        return Section(QUESTIONS_HEADING, "")
    numbered = "\n".join(f"{number}. {question}" for number, question in enumerate(asked, 1))
    return Section(QUESTIONS_HEADING, fill(__name__, "lens-questions.md", questions=numbered) + "\n")


def guidance_block(review_dir: Path, persona: str, config: RunConfig) -> tuple[str, dict]:
    """The repository guidance one lens receives: ranked and capped for its kind, or as `guidance_keep` names it.

    A missing, empty or unparsable `agent-context.json` is a ValueError (exit 2): `prepare` writes it, so its absence
    means the guidance step failed, not that there was none.
    """
    path = review_dir / "agent-context.json"
    fix = "rerun review_prepare with root set to the reviewed repo's checkout"
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    if text is None:
        raise ValueError(f"agent-context.json is missing: {fix}")
    if not text.strip():
        raise ValueError(f"agent-context.json is empty: {fix}")
    try:
        guidance = json.loads(text).get("files", {})
    except (ValueError, AttributeError) as error:
        raise ValueError(f"agent-context.json is not a guidance object ({error}): {fix}") from error
    listed = review_dir / "paths.txt"  # `prepare` writes it; without it no section ranks by relevance
    paths = listed.read_text(encoding="utf-8").split() if listed.is_file() else []
    loaded = harness_loaded(Path(config.repo or config.servers_root or ""))
    guidance = {name: IN_INSTRUCTIONS if Path(name).resolve() in loaded else content for name, content in guidance.items()}
    return narrow_guidance(persona, guidance, config, paths)


def harness_loaded(checkout: Path) -> set[Path]:
    """The checkout's root guidance files the reviewer's harness already puts in its instructions: in Claude Code, a
    session inside the checkout loads its `CLAUDE.md` files and what they import. Empty when that is not certain."""
    root, session = checkout.resolve(), os.environ.get("CLAUDE_PROJECT_DIR", "")
    if DISPATCHER.get() != "claude-code" or not checkout.parts or not session or not Path(session).resolve().is_relative_to(root):
        return set()
    found: set[Path] = set()
    for name in (root / "CLAUDE.md", root / ".claude" / "CLAUDE.md"):
        if not name.is_file():
            continue
        found.add(name.resolve())
        found.update((name.parent / line[1:].strip()).resolve() for line in name.read_text(encoding="utf-8").splitlines() if line.startswith("@"))
    return found


def changed_paths(diff: str) -> list[str]:
    """The new-side path of every file in a unified diff, in diff order."""
    paths = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            old, new = header_paths(line)
            paths.append(new or old)
    return [p for p in paths if p]


def decide(config: RunConfig) -> tuple[list[str], dict[str, str]]:
    """`(personas to package, {skipped persona: reason})`: only the lenses the dispatch asked, less each explicit skip."""
    asked = [persona for persona in PERSONAS if persona in config.selected]
    skipped = {persona: str(config.skip_personas[persona]) for persona in asked if config.skip_personas.get(persona)}
    return [p for p in asked if p not in skipped], skipped
