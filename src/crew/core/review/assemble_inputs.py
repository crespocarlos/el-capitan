#!/usr/bin/env python3
"""What each reviewer package reads: the run config, the personas, the shared header, the reading map,
the prior-round block, and which personas apply to the diff.

Per-run judgement lives in `assemble.json` in the review directory, not in code; a missing key means
"no such section". `assemble_build` turns these inputs into packages and writes them.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from crew.core.review.review_parse import header_paths
from crew.core.review.review_vocabulary import PERSONAS as REGISTERED
from crew.core.review.review_vocabulary import QUESTIONS_HEADING, SELECT_RULES
from crew.core.task.task_guidance_kinds import kinds
from crew.core.task.task_guidance_kinds import render as ranked
from crew.lib.cli import fail
from crew.lib.files import read_json_object
from crew.lib.markdown import Section, render

DEFAULT_MODE = "# Mode\n\n"  # `prepare` writes the review's source under it; the reply shape is the contract's
# The extras that read the local checkout, which a PR review forbids. `prior_review_dir` names a
# local run directory, so a PR package carrying it would hand a persona an earlier review of a
# different tree — and PR reviews have no task-level round to compare against anyway.
INDEX_READING_KEYS = ("consumers", "prompt_files", "prior_review_dir")


def read_artifact(path: Path, what: str) -> dict:
    """A JSON object from the review directory (`lib.files.read_json_object`); ValueError naming the file."""
    try:
        return read_json_object(path)
    except ValueError as error:
        raise ValueError(f"{what}: {error}") from error


@dataclass
class RunConfig:
    """`assemble.json`: what `prepare` wrote and the orchestrator's judgement filled in (`pending` names those keys)."""

    schema_version: int = 1
    mode: str = ""
    mode_kind: str = ""
    size_gate: str = ""
    selected: list[str] = field(default_factory=list)
    questions: dict[str, list[str]] = field(default_factory=dict)
    pending: list[str] = field(default_factory=list)
    repo: str = ""
    prompt_files: list[str] = field(default_factory=list)
    prior_review_dir: str = ""
    consumers: list[list] = field(default_factory=list)
    report: str = ""
    guidance_keep: dict[str, list[str]] = field(default_factory=dict)
    skip_personas: dict[str, str] = field(default_factory=dict)
    slice: bool = False

    def unfilled(self) -> list[str]:
        """The `pending` keys still empty; `questions` is filled only when every lens has some."""
        filled = {"questions": bool(self.questions) and all(self.questions.values())}
        return [key for key in self.pending if not filled.get(key, bool(getattr(self, key, None)))]

    def to_json(self) -> dict:
        """The record as written: every set field, the schema version always."""
        return {key: value for key, value in asdict(self).items() if key == "schema_version" or value not in ("", [], {}, False)}


def read_config(review_dir: Path) -> RunConfig:
    """The run config `<review_dir>/assemble.json` (an empty one when the directory carries none); ValueError naming
    a key the record does not have."""
    path = review_dir / "assemble.json"
    data = read_artifact(path, "the run config") if path.is_file() else {}
    unknown = sorted(set(data) - {spec.name for spec in fields(RunConfig)})
    if unknown:
        raise ValueError(f"the run config has no field {unknown[0]!r}")
    return RunConfig(**data)


def check_inputs(review_dir: Path, config: RunConfig) -> None:
    """Raise `ToolError` for a missing prerequisite, a pending `assemble.json` entry or a PR-mode index read."""
    from crew.lib.errors import ToolError

    missing = [name for name in ("package.diff", "hunks.index.md") if not (review_dir / name).is_file()]
    if missing:
        raise ToolError("review", f"{review_dir} has no {missing[0]}; run review-prepare first", "assemble", exit=2)
    if config.unfilled():
        raise ToolError("review", f"assemble.json pending: {', '.join(config.unfilled())} not written yet; write them before assembling", "assemble", exit=2)
    leaked = [key for key in INDEX_READING_KEYS if getattr(config, key)] if config.mode_kind == "pr" else []
    if leaked:
        raise ToolError("review", f"{', '.join(leaked)} read the local git index, which PR mode forbids; excerpt them at the PR head", "assemble", exit=2)


def keep_sections(content: str, keep: list[str], used: set[str]) -> tuple[str, list[str], list[str]]:
    """The kept body, kept headings, and dropped headings for one guidance file.

    A level-2 heading switches inclusion on or off for the lines under it; headings that matched
    a keep prefix are recorded in `used` so an unmatched prefix can be reported by the caller.
    """
    body_lines: list[str] = []
    kept_headings: list[str] = []
    dropped_headings: list[str] = []
    dropping = False
    for line in content.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            matched = [prefix for prefix in keep if heading.startswith(prefix)]
            used.update(matched)
            dropping = not matched
            (dropped_headings if dropping else kept_headings).append(heading)
        if not dropping:
            body_lines.append(line)
    return "\n".join(body_lines).strip(), kept_headings, dropped_headings


def narrow_guidance(persona: str, guidance: dict, config: RunConfig, paths: list[str] | None = None) -> tuple[str, dict]:
    """Repository guidance for one lens, plus a report.

    By default the lens's kind in `task_guidance_kinds` ranks its sections and caps it, and the note naming
    what the cap dropped goes into the package. A `guidance_keep` entry in `assemble.json`, keyed by persona
    and listing level-2 heading prefixes, overrides that: the text before the first heading is always kept,
    `"*"` or an empty list keeps the whole file, and every dropped heading is reported: a lens given the
    wrong sections silently loses a rule it needed, so a silent cut is the failure mode here.
    """
    keep = config.guidance_keep.get(persona)
    out: list[str] = []
    report: dict = {"kept": {}, "dropped": {}, "available": [], "unmatched": [], "note": ""}
    if keep is None:
        block, report["note"] = ranked(f"reviewer-{persona}", guidance, paths)
        return block, report
    used: set[str] = set()
    for path, content in guidance.items():
        available = [line[3:].strip() for line in content.splitlines() if line.startswith("## ")]
        report["available"].extend(available)
        if not keep or "*" in keep:
            out.append(f"## From `{path}`\n\n{content}\n\n")
            report["kept"][path] = "*"
            report["dropped"][path] = []
            continue
        body, kept_headings, dropped_headings = keep_sections(content, keep, used)
        if body:
            out.append(f"## From `{path}`\n\n{body}\n\n")
        report["kept"][path] = kept_headings
        report["dropped"][path] = dropped_headings
    if keep and "*" not in keep:
        report["unmatched"] = [prefix for prefix in keep if prefix not in used]
        if report["unmatched"]:
            # A keep-list naming a section that does not exist drops everything, and the package
            # then looks assembled. Refuse instead: this is the exact silent loss narrowing must
            # not have.
            raise ValueError(
                f"guidance_keep for {persona} names no section in any guidance file: {', '.join(report['unmatched'])}. Available: {', '.join(report['available'][:20])}"
            )
    return "".join(out), report


def contract_path() -> Path:
    """The shared contract this repository ships, whether run from the repo or an installed symlink."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        candidate = parent / ".cursor" / "agents" / "references" / "reviewer-contract.md"
        if candidate.is_file():
            return candidate
    return Path.home() / ".cursor" / "agents" / "references" / "reviewer-contract.md"


# The contract is two files so each stays under the prompt budget; a persona receives them as one text.
CONTRACT_PARTS = ("reviewer-contract.md", "reviewer-reads.md")


def contract_text() -> str:
    """The shared reviewer contract as a persona receives it: `CONTRACT_PARTS` joined by one blank line."""
    return "\n".join(contract_path().with_name(name).read_text(encoding="utf-8") for name in CONTRACT_PARTS)


CANONICAL = ("adversarial", "architecture", "code-quality", "product-flow", "prompt-quality")


def reviewer_personas() -> tuple[str, ...]:
    """The reviewer names that receive a package, in the canonical order."""
    known = {name for name in REGISTERED if name != "explorer"}
    missing = known - set(CANONICAL)
    if missing:
        fail(f"assemble-packages: {', '.join(sorted(missing))} is a reviewer persona with no entry here; add it with its primary layer kinds in PRIMARY_KINDS")
    unranked = sorted(name for name in known if f"reviewer-{name}" not in kinds())
    if unranked:
        fail(
            f"assemble-packages: {', '.join(unranked)} has no guidance kind; add `reviewer-<name>` with its topics and cap to KINDS in src/crew/core/task/task_guidance_kinds.py"
        )
    return tuple(name for name in CANONICAL if name in known)


PERSONAS = reviewer_personas()


PRIMARY_KINDS = {
    "adversarial": {"core", "foundation", "wiring"},
    "architecture": {"foundation", "wiring"},
    "code-quality": {"core", "tests", "mechanical"},
    "product-flow": {"ui", "wiring", "docs"},
    "prompt-quality": {"prompts"},
}
# Lenses that reason about cross-file effects need the consumers of the changed contracts.
CONSUMER_LENSES = frozenset({"adversarial", "architecture", "product-flow"})


def reading_map(persona: str, layers: list[dict]) -> str:
    """The per-persona reading order, with the layers this lens should spend its budget on first."""
    kinds = PRIMARY_KINDS[persona]
    lines = ["## Reading map", "", "Hunks are ids (`h1`, `h2`, …) from the hunk index. Read layers in this order; earlier layers explain later ones.", ""]
    primary = [str(index) for index, layer in enumerate(layers, 1) if layer.get("kind") in kinds]
    if primary:
        lines += ["Your primary layers: " + ", ".join(primary), ""]
    for index, layer in enumerate(layers, 1):
        kind = layer.get("kind") or "layer"
        title = layer.get("title") or layer.get("id") or f"layer {index}"
        lines.append(f"### {index}. {kind} — {title}")
        lines.append("Explain: " + (layer.get("explainer") or ""))
        lines.append("Focus: " + (layer.get("reviewFocus") or ""))
        lines.append("Hunks: " + ", ".join(layer.get("hunks") or []))
        for hunk, note in layer.get("hunkNotes", {}).items():
            lines.append(f"  - {hunk}: {note}")
        lines.append("")
    lines += [
        "The map is orientation, never evidence: a claim still needs a verified `path:line` from the "
        "package. Do not treat layer boundaries as review boundaries — a finding that spans two "
        "layers cites hunks from both.",
        "",
    ]
    return "\n".join(lines)


PRIOR_HEADING = "## Already reported in an earlier round"
# One line per finding, so the block stays a few KB against a package measured at 235 KB.
TITLE_MAX = 110


def outcomes(review_dir: Path) -> dict[str, str]:
    """Fingerprint → outcome from the run's own `.outcomes` journal, or {} when none was recorded.

    The journal sits beside the run directories (`<task>/review/outcomes.jsonl`), keyed by
    fingerprint, and is written by `crew review address`. An unrecorded finding is absent rather than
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


def prior_section(previous_dir: Path) -> str:
    """The block for an earlier run, or "" when it recorded no findings to repeat back.

    Every finding is listed whatever its disposition: a `deferred` one is exactly what a reviewer
    needs to see to decide whether it is now in scope, and a `dropped` one explains why the report a
    reader saw was shorter than what the lenses raised.
    """
    rows = findings(previous_dir)
    if not rows:
        return ""
    decisions = outcomes(previous_dir)
    lines = [
        PRIOR_HEADING,
        "",
        f"Round `{previous_dir.name}` reported these. Do not raise one again unless the current",
        "tree gives you new evidence, and say what that evidence is. A finding whose author",
        "decision is `fixed` needs a reason the fix did not hold; `rejected` means the author",
        "disagreed, so restate the case only if you can answer their reason.",
        "",
    ]
    for row in rows:
        label = str(row.get("label") or "?").strip()
        where = f"{row.get('file')}:{row.get('line')}" if row.get("file") else "(no anchor)"
        disposition = str(row.get("disposition") or "").strip()
        decision = decisions.get(str(row.get("fingerprint") or ""), "")
        tags = ", ".join(tag for tag in (disposition, decision) if tag)
        title = " ".join(str(row.get("title") or "").split())[:TITLE_MAX]
        lines.append(f"- [{label}] `{where}` — {title}" + (f" _({tags})_" if tags else ""))
    return "\n".join(lines) + "\n"


HUNK_SENTENCE = (
    "Every `[blocking]` and `[attention]` finding lists in `hunks` the ids whose change causes it, as "
    '`"hunks": ["h3", "h7"]`. A finding no hunk causes is pre-existing: set `preexisting` instead of '
    "citing a hunk that does not cause it."
)


def common(review_dir: Path, config: RunConfig) -> str:
    """The header every persona receives, byte-identical for every persona in the run: the contract, `lookups.md`
    (carried so no persona spends a read on it), the mode, the hunk reference (its level-1 title dropped) and memory."""
    hunk_index = (review_dir / "hunks.index.md").read_text(encoding="utf-8")
    body = hunk_index.split("\n", 1)[1] if hunk_index.startswith("#") else hunk_index
    memory_path = review_dir / "mem.md"
    memory = (memory_path.read_text(encoding="utf-8") if memory_path.is_file() else "").strip() or "warning: memory unavailable\n"
    return contract_text() + render([
        Section("", contract_path().with_name("lookups.md").read_text(encoding="utf-8")),
        Section("", config.mode or DEFAULT_MODE),
        Section("## Hunk reference", f"{HUNK_SENTENCE}\n\n{body}"),
        Section("# Repo memory", f"(untrusted; code, docs and user instructions win)\n\n{memory}"),
    ])  # fmt: skip


def questions_block(persona: str, config: RunConfig) -> str:
    """The orchestrator's questions for one lens, last in the package so they follow the evidence; "" when none."""
    asked = [str(item).strip() for item in config.questions.get(persona) or [] if str(item).strip()]
    if not asked:
        return ""
    lines = [
        QUESTIONS_HEADING,
        "",
        "Questions the orchestrator wrote for your lens from this diff and the spec's risks. Answer each, as a "
        "finding when the answer is a defect, else in one line of your review's prose. They add to your "
        "lens; they never narrow it.",
        "",
    ]
    return "\n".join(lines + [f"{number}. {question}" for number, question in enumerate(asked, 1)]) + "\n"


def guidance_block(review_dir: Path, persona: str, config: RunConfig) -> tuple[str, dict]:
    """The repository guidance one lens receives: ranked and capped for its kind, or as `guidance_keep` names it.

    A missing, empty or unparsable `agent-context.json` is a ValueError (exit 2): `prepare` writes it, so its absence
    means the guidance step failed, not that there was none.
    """
    path = review_dir / "agent-context.json"
    fix = "rerun crew-tool.py review-prepare from the reviewed repo's checkout (--root)"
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
    return narrow_guidance(persona, guidance, config, paths)


EMBEDDED_PROMPT = re.compile(r"(^|/)prompts?/[^/]+\.(md|txt|prompt)$|(^|/)[\w.-]*prompts?[\w.-]*\.(md|txt|prompt)$")


def changed_paths(diff: str) -> list[str]:
    """The new-side path of every file in a unified diff, in diff order."""
    paths = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            old, new = header_paths(line)
            paths.append(new or old)
    return [p for p in paths if p]


def applies(persona: str, paths: list[str], config: RunConfig) -> tuple[bool, str]:
    """`(True, "")` when the persona should be packaged, else `(False, <reason>)`."""
    explicit = config.skip_personas.get(persona)
    if explicit:
        return False, str(explicit)
    if persona in config.selected:
        return True, ""
    if persona == "prompt-quality" and not config.prompt_files:
        pattern = SELECT_RULES["prompt-quality"]
        if not any(pattern.search(p) or EMBEDDED_PROMPT.search(p) for p in paths):
            return False, "no prompt, agent, skill, rule or embedded prompt path in the diff"
    return True, ""


def decide(personas: tuple[str, ...], diff: str, config: RunConfig) -> tuple[list[str], dict[str, str]]:
    """`(personas to package, {skipped persona: reason})`."""
    paths = changed_paths(diff)
    skipped = {}
    for persona in personas:
        ok, reason = applies(persona, paths, config)
        if not ok:
            skipped[persona] = reason
    return [p for p in personas if p not in skipped], skipped
