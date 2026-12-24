"""crew resolve PR's kept plan (`resolve-<pr>.json` beside the PR's closes, one reader and one writer) and the hold on
its edits: when they touch a `full_review` path or root AGENTS.md, or are over the light tier's limits, the close
commits them only once a `changes` review of exactly their staged bytes passed, or has an outcome for each finding it
emitted; smaller edits commit without one. A missing file is no plan; any other unreadable one refuses, naming the
file."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from crew.core.review.review_close_records import review_findings
from crew.core.review.review_coverage import assessment_fingerprint, requested_changes
from crew.core.review.review_models import to_finding
from crew.core.review.review_records import decided, ledger_target
from crew.core.review.review_status import REVIEW_FILE, verdict_word
from crew.core.review.review_vocabulary import FULL_REVIEW, LIGHT_FILES, LIGHT_LINES, Mode, Verdict, full_review_paths
from crew.core.review.review_workspace import claimed, manifest, read, repo_reviews
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write, read_json_object
from crew.lib.git import GitError, head_sha, output
from crew.lib.runtime import RuntimePaths

PLAN_VERSION = 2
# A held close answers with either a review of the staged bytes or an explicit owner decision.
UNREVIEWED, FINDINGS = "respond.close.unreviewed", "respond.close.findings"


@dataclass(frozen=True)
class KeptPlan:
    """The owner's approved plan for one PR (`target`, `repo#pr`): the worktree and its HEAD when kept (a moved HEAD makes
    it stale), the thread snapshot, the replies, the approved paths and the `--no-review` answer."""

    target: str
    worktree: str
    head: str
    snapshot: tuple[str, ...]
    replies: dict
    paths: tuple[str, ...]
    no_review: bool
    schema_version: int = PLAN_VERSION

    def current(self) -> bool:
        """The worktree's HEAD is still the one the plan was kept at."""
        try:
            return head_sha(Path(self.worktree)) == self.head
        except GitError:
            return False


def plan_file(repo: str, pr: int) -> Path:
    return repo_reviews(repo) / f"resolve-{pr}.json"


def read_plan(path: Path) -> KeptPlan | None:
    """The plan kept at `path`; None when there is none. An unreadable, invalid or other-version file refuses."""
    if not path.exists():
        return None
    try:
        record = read_json_object(path)
        if record.get("schema_version") != PLAN_VERSION:
            raise ValueError(f"schema_version {record.get('schema_version')!r} is not {PLAN_VERSION}")
        plan = KeptPlan(**{**record, "paths": tuple(record.get("paths") or ()), "snapshot": tuple(record.get("snapshot") or ())})
        if not isinstance(plan.replies, dict):
            raise ValueError("replies is not an object")
    except (ValueError, TypeError) as error:
        raise ToolError(
            "failed", f"{path} is not a kept resolve plan: {error}", "plan", f"delete {path}, then resolve the PR's comments again to plan anew"
        ) from error
    return plan


def write_plan(path: Path, plan: KeptPlan) -> None:
    try:
        atomic_write(path, json.dumps(asdict(plan), indent=2) + "\n")
    except OSError as error:
        raise ToolError(
            "failed", f"{path} could not keep the plan: {error}; nothing was posted", "plan", hint="make its directory writable, then retry"
        ) from error


def checks_file(repo: str, pr: int) -> Path:
    """The failing checks a resolve run was handed (`checks-<pr>.json` beside the plan, outside its `resolve-*` glob)."""
    return repo_reviews(repo) / f"checks-{pr}.json"


def keep_checks(repo: str, pr: int, head: str, failing: list[str]) -> None:
    """Remember that the resolver saw `failing` at `head`, so a follow-up at the same head does not dispatch again."""
    path = checks_file(repo, pr)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({"head": head, "failing": sorted(failing)}) + "\n")


def checks_planned(repo: str, pr: int, head: str, failing: list[str]) -> bool:
    """A resolve run already saw exactly `failing` at `head`; a missing or unreadable file is not planned (the cost is
    one more resolver run, never a skipped one at a new head)."""
    try:
        record = read_json_object(checks_file(repo, pr))
    except (OSError, ValueError):
        return False
    return bool(failing) and record.get("head") == head and record.get("failing") == sorted(failing)


def resolving(root: Path) -> KeptPlan | None:
    """The current plan kept for the worktree `root`: a review there is the respond workflow's review of its edits."""
    for path in sorted(RuntimePaths.default().reviews.glob("*/resolve-*.json")):
        plan = read_plan(path)
        if plan is not None and plan.worktree == str(root) and plan.current():
            return plan
    return None


@dataclass
class Held:
    """A close's kept plan at its file: the review hold it runs before committing the plan's edits, the HEAD it
    records after that commit (so a resumed close still finds the plan current), and its removal once the close ends."""

    plan: KeptPlan
    path: Path

    def check(self, tree: Path) -> None:
        """Refuse (`refused`, step `review`) the commit until the edits' review lets them through; edits within the light
        tier's limits that touch no `full_review` path or root AGENTS.md need none (`review_needed`)."""
        if not self.plan.paths or self.plan.no_review or not review_needed(tree, list(self.plan.paths)):
            return
        key, why = unreviewed(tree, self.plan)
        if key:
            target = self.plan.target
            kept = f"the plan for {target} is kept: resolving {target}'s comments again resumes it, and its defer answer discards it"
            raise ToolError("refused", f"{why}; nothing was committed or posted; {kept}", "review", "review the staged changes before closing")

    def committed(self, tree: Path) -> None:
        write_plan(self.path, replace(self.plan, head=head_sha(tree)))

    def drop(self) -> str:
        """Remove the plan once its close finished; a failure is returned as a warning, since every post is done."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            return f"the kept plan was not removed ({error}): delete {self.path} before the next resolve"
        return ""


def settled_plan(repo: str, pr: int, tree: Path, replies: dict, snapshot: list[str] | None, paths: list[str] | None, no_review: bool) -> Held | None:
    """crew resolve PR's plan for the close: the given replies or paths, kept so a later close resumes them after a
    review, an address round or a new session; with neither, the plan kept earlier (None with none). A plan kept for
    another worktree, or at a HEAD that moved since, refuses; `no_review` given now wins over the kept answer."""
    path = plan_file(repo, pr)
    kept = read_plan(path)
    if kept is not None and kept.worktree != str(tree):
        fix = f"close from {kept.worktree}, or pass discard_plan"
        raise ToolError("refused", f"{path} keeps a plan for {kept.worktree}, not {tree}; nothing was posted", "plan", fix)
    if replies or paths:
        kept = KeptPlan(ledger_target(None, repo, pr), str(tree), head_sha(tree), tuple(sorted(snapshot or [])), replies, tuple(sorted(paths or [])), no_review)
        write_plan(path, kept)
    elif kept is None:
        return None
    elif not kept.current():
        fix = f"resolve {kept.target}'s comments again to plan anew: the new plan replaces it"
        raise ToolError("refused", f"the plan in {path} was kept at {kept.head[:7]}, and {tree}'s HEAD moved since; nothing was posted", "plan", fix)
    return Held(replace(kept, no_review=no_review or kept.no_review), path)


def review_needed(tree: Path, paths: list[str]) -> str:
    """Why the staged edits of `paths` need a `changes` review before the close commits them, "" when they do not: a
    `full_review` path of `tree`'s AGENTS.md (or an invalid setting), a change to that AGENTS.md, or more than the
    light tier's files or changed lines. A count git cannot give, or a binary file, needs the review."""
    patterns, problem = full_review_paths(tree)
    if problem:
        return problem
    if hit := next((f"{FULL_REVIEW} {pattern.pattern} matches {path}" for pattern in patterns for path in paths if pattern.search(path)), ""):
        return hit
    if "AGENTS.md" in paths:
        return "AGENTS.md changed"
    try:
        rows = [line.split("\t") for line in output(tree, ["diff", "--cached", "--numstat", "--", *paths]).splitlines() if line]
    except GitError as error:
        return f"the staged edits could not be measured ({error})"
    if any(added == "-" or removed == "-" for added, removed, *_ in rows):
        return "a binary file is staged"
    lines = sum(int(added) + int(removed) for added, removed, *_ in rows)
    if len(rows) > LIGHT_FILES or lines > LIGHT_LINES:
        return f"{len(rows)} files, {lines} changed lines: over the light tier's limits"
    return ""


def unreviewed(tree: Path, plan: KeptPlan) -> tuple[str, str]:
    """Why the plan's staged edits are not committed yet, with the rule key naming the step; ("", "") when the newest
    `changes` review of `tree` whose manifest is their current bytes passed, or has an outcome for each finding and, at
    BLOCK, for each lens that requested changes (`assessment_fingerprint`)."""
    staged = manifest(tree, list(plan.paths))["files"]
    matching = [review for review in claimed(str(tree), Mode.CHANGES) if (read(review) or {}).get("files") == staged]
    if not matching:
        return UNREVIEWED, f"no review of the staged changes covers the staged bytes of {', '.join(plan.paths)}"
    review = matching[-1]
    try:
        verdict = (verdict_word((review / REVIEW_FILE).read_text(encoding="utf-8")) or "").upper()
    except OSError:
        verdict = ""
    if verdict == Verdict.PASS:
        return "", ""
    if verdict not in (Verdict.WARN, Verdict.BLOCK):
        return UNREVIEWED, f"the changes review {review.name} has no PASS, WARN or BLOCK verdict"
    outcomes = decided(review)
    emitted = [finding for finding in (to_finding(item, n) for n, item in enumerate(review_findings([review])[0][1], 1)) if finding.is_emitted()]
    undecided = [finding for finding in emitted if finding.fingerprint not in outcomes]
    if undecided:
        listed = "; ".join(f"`{finding.fingerprint}` {finding.title}" for finding in undecided)
        call = f'crew_review_record_outcome(review_dir="{review}", decisions=[...])'
        return FINDINGS, f"the changes review {review.name} has {len(undecided)} findings with no outcome: {listed}. Record them with {call}"
    asking = [lens for lens in requested_changes(review) if assessment_fingerprint(lens) not in outcomes] if verdict == Verdict.BLOCK else []
    if asking:
        record = ", ".join(f"`{assessment_fingerprint(lens)}`" for lens in asking)
        return FINDINGS, f"the changes review {review.name} is BLOCK: {', '.join(asking)} requested changes with no outcome (record one against {record})"
    return "", ""
