"""What `crew-tool.py task-ship` checks: whether it may start (the task, its checkout, the approved base and repo, the
review of that checkout), and what it refuses to commit (files named like a secret, blobs over 1 MB, credential-like lines).

The credential pattern is `hooks/lib/token-patterns.ere` (the shell guard scans with gitleaks); an unreadable
pattern raises rather than passing the scan.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from crew.core.review.review_head import MAX_FILE_BYTES
from crew.core.review.review_records import ledger_target, ship_hold
from crew.core.review.review_vocabulary import Mode
from crew.core.review.review_workspace import blob_id, claimed_by, read, read_run
from crew.core.task.spec_meta import SpecMetaError, spec_meta
from crew.core.task.task_gates import task_checkout
from crew.core.task.task_review import GATING_MODES, ancestry_problem, branch_review, done_problems, finished, review_location
from crew.core.task.task_state import TaskState, head, load, name, recorded_worktree, tampered
from crew.core.task.vocabulary import TaskStatus
from crew.lib.cli import ToolError
from crew.lib.files import checkout
from crew.lib.git import current_branch, merge_base, output, remote_url, slug_from_url, toplevel
from crew.lib.github import default_branch, fetch_remote

MAX_BYTES = 1024 * 1024
SECRET_NAMES = (
    ".env*",
    "*.env",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*credentials*",
    "*secret*",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    ".npmrc",
    ".netrc",
    "service-account*.json",
)
SECRET_EXEMPT = (".env.example", ".env.sample")
SECRET_PATTERN = checkout() / "hooks" / "lib" / "token-patterns.ere"
ZERO = "0" * 40


def secret_name(path: str) -> bool:
    base = Path(path).name.lower()
    return base not in SECRET_EXEMPT and any(fnmatch.fnmatch(base, pattern) for pattern in SECRET_NAMES)


def untracked(tree: Path) -> list[str]:
    """Untracked files git does not ignore, relative to the worktree."""
    return [path for path in output(tree, ["ls-files", "--others", "--exclude-standard", "-z"]).split("\0") if path]


def untracked_refusals(tree: Path, paths: list[str]) -> list[str]:
    """The untracked files ship refuses to stage: named like a secret, or over 1 MB."""
    found = [f"{path} (looks like a secret)" for path in paths if secret_name(path)]
    return found + [
        f"{path} (larger than 1 MB)" for path in paths if not secret_name(path) and (tree / path).is_file() and (tree / path).stat().st_size > MAX_BYTES
    ]


def blob_size(tree: Path, sha: str) -> int:
    return 0 if sha == ZERO else int(output(tree, ["cat-file", "-s", sha]).strip())


def index_refusals(tree: Path) -> list[str]:
    """Staged files ship refuses: an added one named like a secret, or a blob that is or grew over 1 MB."""
    fields = output(tree, ["diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames", "--diff-filter=AM"]).split("\0")
    found = []
    for header, path in zip(fields[0::2], fields[1::2]):
        _, _, old, new, status = header.split()
        if status == "A" and secret_name(path):
            found.append(f"{path} (looks like a secret)")
        elif blob_size(tree, new) > MAX_BYTES and blob_size(tree, old) <= MAX_BYTES:
            found.append(f"{path} (larger than 1 MB)")
    return found


def leaks(tree: Path) -> list[str]:
    """The staged files whose added lines match the credential pattern."""
    pattern = re.compile(SECRET_PATTERN.read_text(encoding="utf-8").splitlines()[0])
    current, found = "", []
    for line in output(tree, ["diff", "--cached", "-U0", "--no-color"]).splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and pattern.search(line[1:]) and current not in found:
            found.append(current)
    return found


def refusal(task: TaskState, tree: Path, phase: bool) -> tuple[str, str]:
    """`(why the close-out would refuse, which review it checked)`: no review fits `tree` (`branch_review`), its
    `ship_hold`, then a review not covering HEAD (`phase`) or `done_problems`; why is "" when none."""
    review = branch_review(task.task, tree)
    where = review_location(task.task, review)
    if review.missing:
        return f"{name(task)}: {review.problem(tree)}", where
    try:
        if review.directory is not None and (held := ship_hold(review.directory)):
            return f"{name(task)}: {held}", where
    except (OSError, ValueError) as error:
        why = f"{name(task)}: cannot read the findings of {review.directory}: {error}"
        raise ToolError("refused", why, "start", "finish that review again", exit=2) from error
    if phase:
        problem = ancestry_problem(review.commit, tree) if review.commit else None
        return (f"{name(task)}: {problem}" if problem else ""), where
    problems = done_problems(task, tree, review) if head(task) != TaskStatus.DONE else []
    return (f"{name(task)}: mark-done would refuse it: {'; '.join(problems)}" if problems else ""), where


def no_task_ship_review(tree: Path, remote: str, base: str) -> tuple[str, str]:
    """`(why a no-task ship would refuse, which review it checked)`: the newest `self` or `changes` review of `tree`
    (`ledger_target`) must be a finished `self` review of no task, and its manifest must hold every path `tree` changed
    since the merge base with the freshly fetched `<remote>/<base>` (committed or not) at its current blob id; a
    deleted path matches one the manifest does not hold. Ship runs it again after its merge of the base."""
    runs = claimed_by(lambda record: record.get("mode") in GATING_MODES and record.get("target") == ledger_target(tree))
    if not runs:
        return f"no crew review of {tree} (a review of another checkout does not cover it); run crew review there", ""
    directory = runs[-1]
    record = read_run(directory)
    if owner := record.get("task_dir"):
        return f"the newest review of {tree}, {directory}, belongs to the task {owner}; ship with that task_dir, or run crew review with no task", ""
    if record.get("mode") != Mode.SELF:
        why = "whose manifest records working-tree bytes, not the staged bytes it read"
        return f"the newest review of {tree}, {directory}, is a `changes` review, {why}; run crew review", ""
    if not finished(directory):
        return f"the newest review of {tree}, {directory}, is unfinished (no consolidation.json); finish it or run crew review again", ""
    files = (read(directory) or {}).get("files")
    if not isinstance(files, dict):
        return f"{directory} records no reviewed files (its manifest.json has no files); run crew review again", ""
    fetch_remote(tree, remote, base)
    fork = merge_base(tree, f"{remote}/{base}")
    paths = output(tree, ["diff", "--name-only", "--no-renames", "-z", fork]).split("\0") + untracked(tree)
    changed = sorted({path for path in paths if path})
    problem = coverage_problem(tree, fork, directory, files, changed)
    return (problem, "") if problem else ("", f"review {directory} covers the {len(changed)} changed file(s)")


def coverage_problem(tree: Path, fork: str, directory: Path, files: dict, changed: list[str]) -> str:
    """Why the review's `files` miss `changed`: a path edited since (by a base merge after `fork`, or otherwise), one it
    never saw, or an untracked one it held back over its size limit; "" when they cover it."""
    edited = [path for path in changed if path in files and files[path] != blob_id(tree / path)]
    merged = set(merged_paths(tree, fork))
    unseen = [path for path in changed if path not in files and blob_id(tree / path) is not None]
    new = set(untracked(tree))
    held = [path for path in unseen if path in new and (tree / path).stat().st_size > MAX_FILE_BYTES]
    later, by_merge = [path for path in edited if path not in merged], [path for path in edited if path in merged]
    missing = [path for path in unseen if path not in held]
    found = (
        (f"changed since review {directory}: {listed(later)}", later),
        (f"the base merge changed {listed(by_merge)} since review {directory}", by_merge),
        (f"not in review {directory}: {listed(missing)}", missing),
        (f"review held back {listed(held)} (untracked, too large)", held),
    )
    problems = [text for text, paths in found if paths]
    remedy = f"`git add -N {' '.join(held)}` and run crew review" if held else "run crew review"
    return f"{'; '.join(problems)}; {remedy}" if problems else ""


def merged_paths(tree: Path, fork: str) -> list[str]:
    """The paths each merge on HEAD's first-parent line since `fork` changed against its first parent."""
    merges = output(tree, ["rev-list", "--first-parent", "--merges", f"{fork}..HEAD"]).split()
    return [path for sha in merges for path in output(tree, ["diff", "--name-only", "--no-renames", "-z", f"{sha}^1", sha]).split("\0") if path]


def listed(paths: list[str], limit: int = 10) -> str:
    """Up to `limit` paths, then how many more."""
    return ", ".join(paths[:limit]) + (f" and {len(paths) - limit} more" if len(paths) > limit else "")


def ship_checkout(task_dir: Path | None, root: Path | None) -> tuple[TaskState | None, Path] | str:
    """The task and the checkout ship runs in (with no task, `root`), or why it cannot start: no root without a task,
    no spec, a TAMPERED status, a state other than IMPLEMENTING or DONE, a missing worktree, a `root` that is not it,
    another branch, or another repository."""
    if task_dir is None:
        return (None, toplevel(root)) if root is not None else "with no task_dir, pass root (the checkout to ship)"
    if not (task_dir / "SPEC.md").is_file():
        return f"no SPEC.md in {task_dir}"
    task = load(task_dir)
    if tampered(task):
        return f"{name(task)}: {tampered(task)} (crew-task.py restore-status {task.task} [--accept <note>] clears it)"
    if head(task) not in (TaskStatus.IMPLEMENTING, TaskStatus.DONE):
        return f"{name(task)} is {head(task) or 'unset'}, not IMPLEMENTING"
    branch, tree = task.meta.get("branch") or "", recorded_worktree(task)
    if tree is None:
        return f"{name(task)}: the recorded worktree {task.meta.get('worktree') or '(none)'} is missing; run mark-implementing --root"
    if root is not None and toplevel(root).resolve() != toplevel(tree).resolve():
        return f"{name(task)}: root {root} is not the task's recorded worktree {tree}; pass that worktree as root, or leave root out"
    actual = current_branch(tree)
    if not branch or actual != branch:
        return f"{name(task)}: {tree} is on {actual}, not the task's branch {branch or '(none recorded)'}"
    top, why = task_checkout(task, tree)
    return (task, top) if top is not None else f"{name(task)}: {why}"


def destination(task: TaskState | None, tree: Path, base: str, repo: str) -> tuple[str, str] | str:
    """`(remote, head owner)` for the approved `--base` and `--repo`, or how ship's own resolution disagrees: `--repo`
    must be origin's or upstream's repository, and `--base` the spec's `base:` or that remote's default branch."""
    slugs = {remote: slug_from_url(remote_url(tree, remote)) or "" for remote in ("upstream", "origin")}
    remote = next((remote for remote, slug in slugs.items() if slug and slug.lower() == repo.lower()), "")
    if not remote:
        return f"--repo {repo} is the repository of neither origin nor upstream (origin: {slugs['origin'] or 'none'})"
    try:
        named = spec_meta(task.text).base if task is not None else ""
    except SpecMetaError as error:
        return f"SPEC.md's frontmatter: {error}"
    resolved = named or default_branch(tree, remote)
    if base != resolved:
        source = "the spec's base:" if named else f"the default branch of {remote}"
        return f"--base {base} disagrees with {source} ({resolved})"
    return remote, (slugs["origin"] or repo).split("/")[0]
