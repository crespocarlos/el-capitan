"""Which review the close-out gates check for one checkout, and what they say about it: ship and `mark-done` both
read the task's newest finished code review (`self` or `changes`) recorded for that checkout, or, with no recorded
root, reviewed at an ancestor of its HEAD (`branch_review`), so several branches of one task, each in its own
worktree, ship against their own review; `crew review close` falls back to ancestry alone (`close_review`). A refusal
names every candidate and why it was passed over."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from crew.core.review.review_vocabulary import Mode
from crew.core.review.review_workspace import claimed_by, read
from crew.core.task.task_state import PREDICATES, TaskState
from crew.core.task.task_status import REVIEW_FILE, review_file, reviewed_at
from crew.lib.git import GitError, head_sha, is_ancestor

GATING_MODES = (Mode.SELF, Mode.CHANGES)  # the reviews of a checkout; idea, spec and PR runs never gate a close-out


@dataclass
class BranchReview:
    """The review a gate checks for one checkout: its directory (None: none fits, or no code review of the task is
    known and `file` is the task's REVIEW.md, if any), the REVIEW.md read, its `Reviewed at:` commit, each newer
    candidate passed over with why, and `held`, a newer unfinished review of this checkout (or of none recorded yet)."""

    directory: Path | None
    file: Path | None
    commit: str
    skipped: list[str] = field(default_factory=list)
    held: Path | None = None

    @property
    def missing(self) -> bool:
        """Candidates exist and none fits: a newer unfinished one holds the checkout, or `skipped` names them all."""
        return self.directory is None and (self.held is not None or bool(self.skipped))

    def problem(self, tree: Path) -> str:
        """Why no review fits `tree`; "" when one does."""
        if self.held is not None:
            return f"the review {self.held} of {tree} is unfinished (no consolidation.json); finish that review or run a new one"
        return f"no finished review fits {tree}: {'; '.join(self.skipped)}; re-run crew review there" if self.missing else ""


def task_copy(task: Path) -> BranchReview:
    """The task's own REVIEW.md (else the one its `run.json` names) as the reviewed record, for a task with no code review."""
    file = review_file(task)
    return BranchReview(None, file, reviewed_at(file))


def task_review_dirs(task: Path) -> list[Path]:
    """The task's code review directories (`GATING_MODES`), newest first by stamp: each `run.json` naming this task,
    under `<task>/review`, `~/.agent/reviews` or a task of `~/.agent/tasks`."""
    target = task.resolve()

    def mine(record: dict) -> bool:
        owner = record.get("task_dir")
        return record.get("mode") in GATING_MODES and isinstance(owner, str) and bool(owner) and Path(owner).expanduser().resolve() == target

    return list(reversed(claimed_by(mine, *(task / "review").glob("*/run.json"))))


def finished(directory: Path) -> bool:
    """The review wrote `consolidation.json`."""
    return (directory / "consolidation.json").is_file()


def recorded_root(directory: Path) -> Path | None:
    """The checkout the review's manifest records, resolved; None before prepare wrote it, or for a legacy review."""
    root = (read(directory) or {}).get("root")
    return Path(root).resolve() if isinstance(root, str) and root else None


def report_in(directory: Path) -> Path | None:
    """The review's own REVIEW.md, or None when it wrote none."""
    path = directory / REVIEW_FILE
    return path if path.is_file() else None


def found(directory: Path, skipped: list[str]) -> BranchReview:
    """The review in `directory` as the one checked, past the `skipped` ones."""
    return BranchReview(directory, report_in(directory), reviewed_at(report_in(directory)), skipped)


def covers(tree: Path, commit: str) -> bool | None:
    """Whether `commit` is an ancestor of `tree`'s HEAD; None when git cannot tell (not a commit there)."""
    try:
        return is_ancestor(tree, commit, "HEAD")
    except GitError:
        return None


def review_fit(directory: Path, root: Path | None, tree: Path) -> str:
    """Why the finished review in `directory` (of the checkout `root`) is not the one for `tree`, or "" when it is:
    `root` is `tree`; with no recorded root, its `Reviewed at:` covers HEAD, or it records no commit either."""
    if root is not None:
        return "" if root == tree.resolve() else f"a review of {root}"
    commit = reviewed_at(report_in(directory))
    ancestor = covers(tree, commit) if commit else True
    if ancestor is None:
        return f"Reviewed at {commit[:12]} is not a commit of {tree}"
    return "" if ancestor else f"Reviewed at {commit[:12]} is not an ancestor of HEAD"


def branch_review(task: Path, tree: Path) -> BranchReview:
    """The newest of the task's code reviews that fits the checkout `tree` (`review_fit`), held by a newer unfinished
    one of `tree` or of no recorded checkout yet (a run that stopped in prepare); with no code review, `task_copy`."""
    skipped = []
    for directory in task_review_dirs(task):
        root = recorded_root(directory)
        if not finished(directory):
            if root is None or root == tree.resolve():
                return BranchReview(None, None, "", skipped, held=directory)
            skipped.append(f"{directory}: unfinished (no consolidation.json)")
            continue
        why = review_fit(directory, root, tree)
        if not why:
            return found(directory, skipped)
        skipped.append(f"{directory}: {why}")
    return BranchReview(None, None, "", skipped) if skipped else task_copy(task)


def close_review(task: Path, tree: Path) -> BranchReview:
    """`crew review close`'s review: `branch_review`, else (no review of `tree`, which may be the PR's checkout rather
    than the reviewed worktree) the newest finished code review whose `Reviewed at:` is an ancestor of `tree`'s HEAD."""
    chosen = branch_review(task, tree)
    if not chosen.missing or chosen.held is not None:
        return chosen
    for directory in task_review_dirs(task):
        commit = reviewed_at(report_in(directory))
        if finished(directory) and commit and covers(tree, commit):
            return found(directory, [])
    return chosen


def checked_review(task: Path, root: Path | None) -> BranchReview:
    """The review the gates check: `branch_review` for `root`, else (no checkout known) `task_copy`."""
    return branch_review(task, root) if root is not None else task_copy(task)


def review_location(task: Path, review: BranchReview) -> str:
    """Which review the gate read and the newer ones it passed over, so a close-out is auditable; a legacy one is flagged."""
    if review.missing:
        return "no review of the task fits this checkout"
    if review.file is None and review.directory is None:
        return "no review found (neither REVIEW.md nor the recorded review directory)"
    source = review.directory or review.file
    where = f" (recorded in {task / 'run.json'})" if review.directory is None and review.file is not None and review.file.parent != task else ""
    passed = f"; passed over {'; '.join(review.skipped)}" if review.skipped else ""
    legacy = f'; warning: {review.file} has no "Reviewed at:" commit; cannot confirm it covers HEAD' if review.file and not review.commit else ""
    return f"review read from {source}{where}{passed}{legacy}"


def ancestry_problem(reviewed_at: str, root: Path) -> str | None:
    """Why the reviewed commit does not cover `root`'s HEAD, None when it does; a git error is unverifiable, never approval."""
    try:
        if is_ancestor(root, reviewed_at, "HEAD"):
            return None
        current = head_sha(root)
        return f"review was of {reviewed_at[:12]}, which is not an ancestor of HEAD {current[:12]}; re-run crew review"
    except GitError:
        return f"cannot verify that review {reviewed_at[:12]} covers the HEAD of {root}; pass root (the implementation checkout)"


def done_problems(r: TaskState, root: Path | None, review: BranchReview) -> list[str]:
    """Every reason this spec may not close out yet: unchecked criteria, then a `review` (`checked_review`) that does
    not cover the HEAD of `root` (None: no checkout known, so a recorded review cannot be checked), or none fitting. A
    legacy review with no commit is no problem; `review_location` flags it."""
    problems = []
    if not (PREDICATES["all_checked"](r, None) and PREDICATES["has_checkboxes"](r, None)):
        problems.append(f"{r.open} unchecked criteria/tasks" if r.open else "no checked criteria")
    if review.missing and root is not None:
        problems.append(review.problem(root))
    elif review.commit:
        unchecked = "no checkout to check the review against: pass root (the implementation checkout)"
        problem = ancestry_problem(review.commit, root) if root is not None else unchecked
        if problem:
            problems.append(problem)
    return problems
