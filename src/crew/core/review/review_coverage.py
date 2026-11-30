"""What a review covered: persona selection and coverage, the package rules, and the persist gates.

Coverage: each dispatched persona produced output. A `<persona>.in.md` carries no builder sections of
the spec (Product Flow excepted) and no generated-file hunks. Persist
checks persona evidence; `--strict` adds the diff gates (layer map, hunk references, package rules). An absent
input is skipped.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from crew.core.review.review_layers import check_coverage, check_hunk_refs, hunk_ids, layer_coverage
from crew.core.review.review_vocabulary import CODE_MODES, AssessmentWord, Lens, canonical_personas, persona_outcome
from crew.lib.files import read_json_object
from crew.lib.markdown import render_round_trip, sections

HUNKS_FILE = "hunks.json"
LAYERS_FILE = "layers.json"

# Implementation steps in a spec: Product Flow checks them against the diff; to every other lens they are cost.
SPEC_BUILDER_SECTION = re.compile(r"^## (Tasks|Hints)\b")
SPEC_FULL_PERSONAS = frozenset({"product-flow"})
# A copied task line is long (a shorter one could match the diff by accident), and one such line can recur in
# guidance or memory, so two are the proof the builder sections were copied.
SPEC_LINE_MIN = 40
SPEC_COPIED_LINES = 2
# reviewer-reads.md's heading: a spec or idea package without it has no tool budget or lookups pointer.
CONTRACT_READS_HEADING = "## Finding things in the codebase"
BUILDER_OMITTED = "\n_Tasks and Hints omitted: implementation steps are Product Flow's to check._\n"


def check_persona_coverage(review_dir: Path, personas: list[str]) -> None:
    """A review where no persona actually ran proves nothing about the change."""
    if all(persona_outcome(review_dir / f"{persona}.out.md") != "ok" for persona in canonical_personas(personas, split_commas=False)):
        raise ValueError("no dispatched persona answered with a valid crew-reply block; there is no review to persist")


def package_violations(review_dir: Path, personas: list[str], mode: str, spec_path: Path | None, hunks_path: Path | None) -> tuple[list[str], dict]:
    """Packaging rules a persona package must meet before it is worth dispatching.

    Returns the violations and a report of what the check could not do: a check whose input is
    absent is skipped, and the caller must be able to say so rather than report a clean pass.
    """
    errors: list[str] = []
    report: dict = {"read": [], "skipped": {}}
    copied_lines: set[str] = set()
    if mode not in CODE_MODES:
        report["skipped"]["spec"] = f"not applied in {mode} mode"
    elif spec_path and spec_path.is_file():
        copied_lines = {line.strip() for line in builder_lines(spec_path.read_text(encoding="utf-8")) if len(line.strip()) >= SPEC_LINE_MIN}
    else:
        report["skipped"]["spec"] = "no SPEC.md"
    generated: set[str] = set()
    if hunks_path and hunks_path.is_file():
        # Only a filename match is collapsed into package.diff; older hunks.json lacks `byName`.
        generated = {entry["path"] for entry in read_json_object(hunks_path, "files")["files"] if entry.get("byName", entry.get("generated"))}
    else:
        report["skipped"]["hunks"] = "no hunks.json"
    for persona in canonical_personas(personas, split_commas=False):
        package = review_dir / f"{persona}.in.md"
        if not package.is_file():
            continue
        report["read"].append(package.name)
        lines = package.read_text(encoding="utf-8", errors="replace").splitlines()
        if persona not in SPEC_FULL_PERSONAS and copied_lines:
            copied = copied_lines.intersection(line.strip() for line in lines)
            if len(copied) >= SPEC_COPIED_LINES:
                errors.append(
                    f"{package.name} carries the spec's Tasks/Hints ({len(copied)} lines); build its spec with `crew-review-findings.py spec-context`"
                )
        current = ""
        for line in lines:
            if line.startswith("diff --git "):
                # git quotes a header whose path has spaces or non-ASCII characters.
                current = next((path for path in generated if line.endswith((f" b/{path}", f' "b/{path}"'))), "")
            elif current and line.startswith("@@"):
                errors.append(f"{package.name} embeds hunks of generated file {current}; embed package.diff instead of diff.patch")
                current = ""
    return errors, report


def builder_lines(spec: str) -> list[str]:
    """The lines of the spec's builder sections (Tasks, Hints), headings excluded."""
    return [line for part in sections(spec) if SPEC_BUILDER_SECTION.match(part.heading) for line in part.body.splitlines()]


def spec_for(persona: str, spec: str) -> str:
    """The spec in a persona's package: all of it for Product Flow; without the builder sections for every other lens."""
    if persona in SPEC_FULL_PERSONAS:
        return spec
    found = sections(spec)
    kept = [part for part in found if not SPEC_BUILDER_SECTION.match(part.heading)]
    return render_round_trip(kept).rstrip() + "\n" + (BUILDER_OMITTED if len(kept) < len(found) else "")


def spec_context(args: argparse.Namespace) -> int:
    """Print the part of SPEC.md one persona's package carries."""
    persona = canonical_personas([args.persona], split_commas=False)[0]
    sys.stdout.write(spec_for(persona, args.spec.read_text(encoding="utf-8")))
    return 0


def package_problems(review_dir: Path, personas: list[str], mode: str, spec: Path | None = None) -> list[str]:
    """Every rule the written `<persona>.in.md` packages break, checked before dispatch (`review_dispatch`)."""
    violations, report = package_violations(review_dir, personas, mode, spec or review_dir.parent.parent / "SPEC.md", review_dir / HUNKS_FILE)
    violations += [
        f"{name} has no `{CONTRACT_READS_HEADING}` section: append reviewer-reads.md to reviewer-contract.md"
        for name in report["read"]
        if mode not in CODE_MODES and CONTRACT_READS_HEADING not in (review_dir / name).read_text(encoding="utf-8", errors="replace").splitlines()
    ]
    return violations + ([] if report["read"] else [f"no <persona>.in.md found in {review_dir} for {', '.join(personas)}"])


def check_personas_present(review_dir: Path, personas: list[str]) -> None:
    """Require a persona list and each one's package, then prove at least one answered."""
    if not personas:
        raise ValueError("--personas is required: a persisted review must name the personas that produced it")
    missing = [f"{persona}.in.md" for persona in canonical_personas(personas, split_commas=False) if not (review_dir / f"{persona}.in.md").is_file()]
    if missing:
        raise ValueError(f"missing persona packages in {review_dir}: {', '.join(missing)}")
    check_persona_coverage(review_dir, personas)


def check_assessments(review_dir: Path, personas: list[str]) -> dict:
    """`{"assessed": {persona: (word, clause)}, "unavailable": {persona: outcome}}`: each answered lens's judgement on
    the change from its block; a lens with no valid reply is named, never gated (the report says it is missing)."""
    from crew.core.replies import parse

    assessed: dict[str, tuple[str, str]] = {}
    unavailable: dict[str, str] = {}
    for persona in canonical_personas(personas, split_commas=False):
        reply = review_dir / f"{persona}.out.md"
        outcome = persona_outcome(reply)
        if outcome != "ok":
            unavailable[persona] = outcome
        elif persona != "explorer":
            found = parse(reply.read_text(encoding="utf-8"), persona).assessment
            assessed[persona] = (found.word, found.clause)
    return {"assessed": assessed, "unavailable": unavailable}


def requesting(assessments: dict) -> list[str]:
    """The lenses of `check_assessments` whose judgement is `request-changes`."""
    return [lens for lens, (word, _) in (assessments.get("assessed") or {}).items() if word == AssessmentWord.REQUEST_CHANGES]


def assessment_fingerprint(lens: str) -> str:
    """The fingerprint an outcome is recorded against to answer `lens`'s `request-changes` (no finding carries it)."""
    return f"assessment:{lens}"


def requested_changes(review_dir: Path) -> dict[str, str]:
    """Each lens of a finished review whose saved reply requests changes, with its clause."""
    lenses = [name for name in (path.name.removesuffix(".out.md") for path in sorted(review_dir.glob("*.out.md"))) if name in set(Lens)]
    assessed = check_assessments(review_dir, lenses)["assessed"]
    return {lens: clause for lens, (word, clause) in assessed.items() if word == AssessmentWord.REQUEST_CHANGES}


def strict_gates(review_dir: Path, mode: str, personas: list[str], owner: Path, findings: list) -> tuple[str, str]:
    """The layer, hunk and package gates; `(coverage section, coverage gap)` for the report."""
    layers_path = review_dir / LAYERS_FILE
    hunks_path = review_dir / HUNKS_FILE
    coverage_section = coverage_gap = ""
    if layers_path.is_file():
        if not hunks_path.is_file():
            raise ValueError(f"{layers_path} has no sibling {HUNKS_FILE}; a layer map without a hunk index cannot be checked")
        coverage_section = layer_coverage(check_coverage(hunks_path, layers_path), findings)
    elif hunks_path.is_file():
        coverage_gap = f"{HUNKS_FILE} has no {LAYERS_FILE}: hunk coverage was not enforced, so no layer of this diff is proven to have been read"
    if hunks_path.is_file():
        check_hunk_refs(findings, hunk_ids(hunks_path))
    if (review_dir / "package.diff").is_file():  # the package rules hold for a review packaged under them
        violations, _ = package_violations(review_dir, personas, mode, owner / "SPEC.md", hunks_path)
        if violations:
            raise ValueError("; ".join(violations))
    return coverage_section, coverage_gap
