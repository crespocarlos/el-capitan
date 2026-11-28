"""The finding gates and the `normalize`/`validate` work over a findings file.

`check_findings` is per finding; `check_strict` adds the output caps. A finding anchored outside the reviewed files is
kept as `outside_diff`, never refused (in PR mode capped at `needs more info`).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from crew.core.review.review_models import Finding, check_confidence_floor, check_confidence_raise, check_probe_move, to_finding
from crew.core.review.review_vocabulary import ABSENT, EVIDENCE_LOCATION, KINDS, MAX_FINDINGS, MAX_NITS, confidence_scale
from crew.lib.output import bounded_json


def require_kind(finding: Finding) -> None:
    """Reject a finding with no `kind`, naming every value the vocabulary allows.

    Required at persist, because `kind` is the one defect axis independent of severity. A recorded
    review is re-read through `--lenient`, which is where legacy data stays readable.
    """
    if finding.kind is ABSENT:
        raise ValueError(f"finding {finding.title!r} has no kind; state what sort of defect it is, one of: {', '.join(sorted(KINDS))}")


def require_confidence(finding: Finding) -> None:
    """Reject a finding with no `confidence`, naming every band and its anchor.

    Enforced at persist, like `require_kind`, and `--lenient` is how a review written before the
    field existed stays readable. The score is the reviewer's own belief, not a severity: it is
    never summed into a review-level number, because a value no outcome can be joined to cannot be
    checked.
    """
    if finding.confidence is ABSENT:
        raise ValueError(f"finding {finding.title!r} has no confidence; state how sure you are, one of: {confidence_scale()}")


def check_findings(findings: list[Finding]) -> None:
    """Per-finding rules that need no changed-file list."""
    for f in findings:
        require_kind(f)
        require_confidence(f)
        check_confidence_raise(f)
        check_probe_move(f)
        check_confidence_floor(f)
        evidence = None if f.evidence is ABSENT else f.evidence
        if f.label in {"blocking", "attention"} and not (f.verified is True and isinstance(evidence, str) and EVIDENCE_LOCATION.fullmatch(evidence)):
            raise ValueError(
                f"unverified {f.label} finding {f.title!r}: set verified=true with evidence as path:line (or path:line@headSHA), or downgrade to 'needs more info'"
            )
        if evidence is not None and not isinstance(evidence, str):
            # A type error is a caller bug, not an absent location: fail loudly rather than let the
            # file gate below skip a malformed value as though the finding had cited nothing.
            raise ValueError(f"finding {f.title!r}: evidence must be a string path:line, got {type(evidence).__name__}")
        if f.verified is True:
            # `verified: true` asserts a second read happened. Without its conclusion recorded, the
            # next reader has only a boolean and an anchor and cannot tell why the check passed.
            validation = None if f.validation is ABSENT else f.validation
            if not isinstance(validation, str) or not validation.strip():
                raise ValueError(f"finding {f.title!r} is verified but records no validation sentence; state what the verification read and concluded")
            require_excerpt(f)


def require_excerpt(finding: Finding) -> None:
    """A finding verified at a PR head carries the lines it verified, so the record proves itself.

    Scoped to the `path:line@sha` form, because that read cannot be repeated locally: re-checking four
    such findings cost five `gh api` reads and three file reads. A working-tree finding needs none.
    """
    evidence = None if finding.evidence is ABSENT else finding.evidence
    if not (isinstance(evidence, str) and "@" in evidence):
        return
    excerpt = None if finding.excerpt is ABSENT else finding.excerpt
    if finding.label in {"blocking", "attention"} and not (isinstance(excerpt, str) and excerpt.strip()):
        raise ValueError(
            f"{finding.label} finding {finding.title!r} is verified at {evidence} but records no "
            "excerpt; paste the 2-3 verified lines under `excerpt`, or the record cannot be re-read "
            "without the network"
        )


def is_path_prefix(name: str, location: str) -> bool:
    """True when two evidence paths name the same path, allowing one to be a trailing suffix.

    A finding may cite `profile.ts` while the reviewed set names `src/user/profile.ts`, and the
    reverse occasionally happens when a persona anchors on an absolute path. The suffix must land on
    a `/` boundary, so `profile.ts` does not match `myprofile.ts`. This compares already-normalized
    evidence strings rather than joining filesystem paths: `PurePosixPath` would collapse `..` and
    drop a leading separator, changing which evidence is accepted.
    """
    if name == location:
        return True
    shorter, longer = (name, location) if len(name) <= len(location) else (location, name)
    return longer.endswith(f"/{shorter}")


def check_strict(findings: list[Finding]) -> None:
    """The per-finding rules plus the two caps."""
    emitted = [f for f in findings if f.is_emitted()]
    check_findings(emitted)
    nits = [f for f in emitted if f.label == "nit"]
    severity = len(emitted) - len(nits)
    # Counted separately: a nit must never consume a severity slot, so the two budgets do not
    # trade against each other.
    if severity > MAX_FINDINGS:
        raise ValueError(
            f"{severity} emitted non-nit findings exceed the cap of {MAX_FINDINGS}; drop the lowest severity or route pre-existing findings to 'defer'"
        )
    if len(nits) > MAX_NITS:
        raise ValueError(
            f"{len(nits)} emitted nits exceed the cap of {MAX_NITS}; keep the ones with a stated cost and drop the rest, so polish cannot occupy a severity slot"
        )


def strip_markers(findings: list[Finding]) -> None:
    """Clear any incoming `outside_diff`: only `mark_outside` sets it, so a hand-set one skips no rule."""
    for finding in findings:
        finding.outside_diff = False


def evidence_path(finding: Finding) -> str:
    evidence = finding.text("evidence")
    return evidence.split("@", 1)[0].rsplit(":", 1)[0] if evidence else ""


def mark_outside(findings: list[Finding], files: list[str], pr: bool) -> None:
    """Mark each emitted finding anchored outside `files` `outside_diff`, never refused; in PR mode (read from the local
    checkout, not the head) and for a blocking one with no `line_read`, its label is capped at `needs more info`."""
    for finding in findings:
        path = evidence_path(finding)
        if not finding.is_emitted() or not path or any(is_path_prefix(name, path) for name in files):
            continue
        finding.outside_diff = True
        if pr or (finding.label == "blocking" and not finding.line_read):
            why = "read from the local checkout, not the PR head" if pr else "a blocking anchor outside the diff whose line was not read"
            finding.label, finding.reason = "needs more info", f"outside the diff: {why}"


def read_findings(path: Path) -> list[Finding]:
    """Every finding in a JSON list, or in an object carrying a `findings` list."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("findings"), list):
        data = data["findings"]
    if not isinstance(data, list):
        raise ValueError("finding input must be a JSON list or an object with a findings list")
    return [to_finding(finding, index) for index, finding in enumerate(data, 1)]


@dataclass
class Normalized:
    """The findings with exact duplicates merged, and each merge as `{fingerprint, duplicate_of, title}`."""

    findings: list[Finding]
    duplicates: list[dict]

    def to_json(self) -> dict:
        return {"findings": [finding.to_json() for finding in self.findings], "duplicates": self.duplicates}


def normalize_findings(findings: list[Finding], files: list[str], hunks: Path | None = None, lenient: bool = False, pr: bool = False) -> Normalized:
    """The findings deduplicated by fingerprint; unless `lenient`, each outside the diff marked and each hunk id and
    evidence gate checked first."""
    from crew.core.review.review_layers import check_hunk_refs, hunk_ids

    strip_markers(findings)
    if not lenient and files:
        mark_outside(findings, files, pr)
    if not lenient and hunks:
        check_hunk_refs(findings, hunk_ids(hunks))  # before deduplication, so a duplicate's bad attribution is not lost
    kept: dict[str, Finding] = {}
    duplicates = []
    for finding in findings:
        existing = kept.get(finding.fingerprint)
        if existing:
            existing.merge(finding)
            duplicates.append({"fingerprint": finding.fingerprint, "duplicate_of": existing.title, "title": finding.title})
        else:
            kept[finding.fingerprint] = finding
    if not lenient:
        check_strict(list(kept.values()))
    return Normalized(list(kept.values()), duplicates)


def normalize(args: argparse.Namespace) -> int:
    """`normalize`: the CLI adapter over `normalize_findings`; writes `--output`, else prints the bounded JSON."""
    result = normalize_findings(read_findings(args.input), args.files, args.hunks, args.lenient, args.pr).to_json()
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    else:
        print(bounded_json(result, args.max_chars, what="findings"), end="\n")
    return 0
