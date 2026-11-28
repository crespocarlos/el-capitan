"""The finding vocabulary: the closed sets a finding's fields come from (`label` how bad, `kind` what sort, kept out of
the fingerprint), the persona selection, the verdict, and whether a saved reply answers (`crew.core.replies`).
"""

from __future__ import annotations

import re
from typing import Literal, get_args

Label = Literal["blocking", "attention", "concern", "nit", "needs more info"]
Kind = Literal["security", "correctness", "reliability", "documentation", "testing", "other"]
LABELS = set(get_args(Label))
KINDS = set(get_args(Kind))
# The reviewer's own belief that a finding is real, one point per band. Five points rather than a
# percentage because a percentage implies a calibration nobody can supply, and per finding rather
# than per review because only this form can be joined to whether the finding was fixed.
CONFIDENCE = {5: "confirmed", 4: "strong", 3: "likely", 2: "uncertain", 1: "suspicion"}
# What a probe observed: the claim held, it did not, the run did not settle it (only `refuted` lowers a score), or it
# could not run; a finding records the first three.
ProbeOutcome = Literal["confirmed", "refuted", "inconclusive", "unprobed"]
PROBE_OUTCOMES = set(get_args(ProbeOutcome)) - {"unprobed"}
AssessmentWord = Literal["approve", "request-changes", "comment"]
Verdict = Literal["BLOCK", "WARN", "PASS", "INCOMPLETE"]  # INCOMPLETE: a selected lens never answered
ABSENT = object()  # an optional finding field the persona never wrote, kept apart from an empty one
ASSESSMENT_ORDER = ("request-changes", "comment", "approve")  # worst first, as the report renders them
ACTED_CONFIDENCE = 3  # the least score a finding the review asks the author to act on may carry
Outcome = Literal["fixed", "rejected", "deferred", "skipped"]
OUTCOMES = set(get_args(Outcome))
Lens = Literal["adversarial", "architecture", "code-quality", "product-flow", "prompt-quality"]  # the judging personas
Persona = Literal[Lens, "explorer"]
PERSONAS = set(get_args(Lens)) | {"explorer"}
Disposition = Literal["patch", "decide", "defer", "dropped", "merged"]
# What review-finish asks of a finding by its label; `preexisting` defers, a refusal or the caps drop.
DISPOSITION: dict[str, Disposition] = {"blocking": "patch", "attention": "patch", "nit": "patch", "concern": "decide", "needs more info": "decide"}
PROBE = "probe"  # the reviewer-probe reply: saved with provenance like a persona's, never a lens
# crew-specwriter's subagents: each reply saved as `<name>.out.md` in the spec run's directory, never a lens
SPEC_AGENTS = {"specwriter-explorer", "specwriter-scope", "specwriter-adversarial"}
Mode = Literal["self", "changes", "pr", "spec", "idea"]
CODE_MODES = {"self", "changes", "pr"}
# The orchestrator's per-lens questions, written from the diff and the spec's risks: the assembler renders
# them under this heading and records `QUESTIONS_STAMP` in manifest.json `personas`; `check-packages` refuses a
# stamped package without the section or outside the count.
QUESTIONS_HEADING = "## Questions for this lens"
QUESTIONS_MIN, QUESTIONS_MAX = 2, 5
QUESTIONS_STAMP = "questions_rule"
# Tiered output cap, counted separately so polish cannot evict severity: a nit has a 4-slot budget
# and non-nits a 12-slot one, so a flat cap cannot bind a real finding out to make room for polish.
MAX_FINDINGS = 12
MAX_NITS = 4
EMITTED = {"patch", "decide"}
DISPOSITIONS = set(get_args(Disposition))
EVIDENCE_LOCATION = re.compile(r"^[^:\s][^:]*:\d+(?:@[0-9a-f]{7,40})?$")
SELECT_RULES = {
    "prompt-quality": re.compile(r"(^|/)(agents|skills|evals)/|\.mdc$"),
    "architecture": re.compile(r"router|orchestrator|install|dispatch|tools\.json|(^|/)\.claude/"),
}


def selected(mode: str, paths: list[str], contract: bool, compat: bool) -> dict[str, str]:
    """The lenses a change requires (`select`, `prepare`), each with the reason it was selected."""
    required = {}
    if mode in CODE_MODES:
        required["code-quality"] = required["adversarial"] = "code review"
        for persona, pattern in SELECT_RULES.items():
            hits = [path for path in paths if pattern.search(path)]
            if hits:
                required[persona] = f"paths: {', '.join(hits[:3])}"
        if compat:
            required.setdefault("architecture", "--compat")
    else:
        # Specs and ideas have no diff to review, so the lenses are fixed rather than
        # derived from paths; otherwise the selection is empty and nothing is dispatched.
        required["product-flow"] = "plan coherence"
        required["adversarial"] = "plan failure modes"
        required.setdefault("architecture", "plan boundaries and compatibility")
    if contract:
        required["product-flow"] = "--contract"
    return required


def verdict(findings: list) -> Verdict:
    """The verdict of the emitted findings: a deferred blocking finding does not block the run."""
    emitted = [finding for finding in findings if finding.is_emitted()]
    labels = {str(finding.label).lower() for finding in emitted}
    if "blocking" in labels:
        return "BLOCK"
    if labels & {"attention", "concern"}:
        return "WARN"
    return "PASS"


def mode_arg(value: str) -> str:
    """Normalize a mode before the choices check, so `--mode PR` is accepted.

    The protocol names the mode `PR` while the CLI enumerates lowercase values, which made a
    correct review fail on an argparse error before any persona was dispatched. Accept the
    documented casing and the `auto`/`auto-loop` modifiers instead of failing the run.
    """
    normalized = value.strip().lower()
    for modifier in (" auto-loop", " auto", "-auto-loop", "-auto"):
        normalized = normalized.replace(modifier, "")
    return normalized


def confidence_scale() -> str:
    """The five bands as one clause, so every rejection and every document states them alike."""
    return ", ".join(f"{score} {name}" for score, name in sorted(CONFIDENCE.items(), reverse=True))


def confidence_value(raw: object) -> int:
    """The score a caller wrote, or ValueError naming the 1-5 scale it violated.

    Absence is not a value: `require_confidence` refuses it at persist, because `normalize` has to
    keep reading the reviews recorded before the field existed.
    """
    if isinstance(raw, bool) or not isinstance(raw, int) or raw not in CONFIDENCE:
        raise ValueError(f"invalid confidence: {raw!r} (expected an integer 1-5: {confidence_scale()})")
    return raw


def normalized_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def canonical_personas(value: object, *, split_commas: bool = True) -> list[str]:
    """The persona names a caller named, normalized and validated against the vocabulary."""
    if not split_commas and isinstance(value, str) and "," in value:
        raise ValueError("comma-separated personas are invalid; pass each persona as a separate argument")
    raw = value if isinstance(value, list) else str(value or "").split(",")
    result = []
    for item in raw:
        name = re.sub(r"\s+", "-", str(item).strip().lower()).removeprefix("reviewer-")
        if not split_commas and "," in str(item):
            raise ValueError("comma-separated personas are invalid; pass each persona as a separate argument")
        if not name:
            continue
        if name not in PERSONAS:
            raise ValueError(f"unknown persona: {item!r} (expected one of {sorted(PERSONAS)})")
        if name not in result:
            result.append(name)
    return result


def without_fences(text: str) -> str:
    """The text with every fenced block blanked, line breaks kept so line numbers still resolve.

    The contract requires each finding to quote the lines it anchors verbatim, and the templates a
    persona may quote are themselves finding-shaped, so a reader looking for the report's own list or
    verdict has to skip what a finding quotes. Blanking the fence and its contents rather than
    deleting them keeps every line below it on the line it occupied before.
    """
    kept: list[str] = []
    in_fence = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            kept.append("\n")
            continue
        kept.append("\n" if in_fence else line)
    return "".join(kept)


def persona_outcome(path) -> str:
    """A saved reply `<name>.out.md`: `ok` when it ends with a valid `crew-reply` block for its agent, `missing` with
    no file, else `unanswered`."""
    from crew.core.replies import problem

    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return "missing"
    return "unanswered" if problem(text, path.name.removesuffix(".out.md")) else "ok"
