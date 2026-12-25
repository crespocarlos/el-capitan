"""`crew-tool.py review-close`: the owner's PR close, whose contract is TOOLS.md "The close"."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path

from crew.core.review.review_close_records import (
    COMMIT_MARK,
    DONE,
    CloseRecord,
    begin,
    read_closes,
    replies_hash,
    resumable,
    review_findings,
    reviews,
    summary_comment,
    write_close,
)
from crew.core.review.review_commit import ATTRIBUTION, Commit, Stop, commit, push, stage
from crew.core.review.review_plan import Held, checks_file, plan_file, read_plan, settled_plan
from crew.core.review.review_pr_plan import pr_thread
from crew.core.review.review_pr_reads import MAX_PAGES, current_ids, pr_read, thread_pages, waiting_ids
from crew.core.review.review_records import append_run, ledger_target
from crew.core.review.review_vocabulary import PUSHED, CloseMode
from crew.lib.cli import ToolError
from crew.lib.git import GitError, current_branch, head_sha, is_ancestor, remote_url, slug_from_url, staged_paths
from crew.lib.github import gh, gh_hint

RERUN = {False: "close the review again", True: "resolve the PR's comments again"}  # by threads_only


@dataclass
class Closed:
    """The close in order: fix commit, threads replied, resolved and skipped, summary comment, what stays open,
    and any warning produced while recording the close."""

    commit: str
    open: list[str]
    replied: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    comment: str = ""
    warning: str = ""
    next: str = ""


def ownership(tree: Path, repo: str, pr: int) -> list[str]:
    """Why `tree` is not the owner's checkout of the PR (its head branch and repository, the gh user its author); [] when it is."""
    branch, origin = current_branch(tree), slug_from_url(remote_url(tree)) or "no GitHub remote"
    view = gh("pr", "view", str(pr), "--repo", repo, "--json", "headRefName,headRepository,headRepositoryOwner,author", cwd=None)
    user = gh("api", "user", "--jq", ".login", cwd=None)
    for result in (view, user):
        if result.returncode:
            raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", "pr", gh_hint(result.stderr))
    try:
        record = json.loads(view.stdout)
    except ValueError as error:
        raise ToolError("gh", f"pr view returned no JSON ({error})", "pr", hint="check `gh auth status` and that the PR exists, then retry") from error
    head_repo = f"{(record.get('headRepositoryOwner') or {}).get('login', '')}/{(record.get('headRepository') or {}).get('name', '')}"
    checks = (
        ("the checkout's branch", branch, "the PR's head branch", record.get("headRefName") or "", False),
        ("origin", origin, "the PR's head repository", head_repo, True),
        ("the gh user", user.stdout.strip(), "the PR's author", (record.get("author") or {}).get("login") or "", True),
    )
    return [
        f"{mine_name} {mine} is not {theirs_name} {theirs}"
        for mine_name, mine, theirs_name, theirs, fold in checks
        if (mine.lower() != theirs.lower() if fold else mine != theirs)
    ]


def owned_head(tree: Path, repo: str, pr: int) -> None:
    """Refuse (`usage`) unless `tree` is the owner's checkout of the PR (`ownership`)."""
    wrong = ownership(tree, repo, pr)
    if wrong:
        raise ToolError("usage", f"not the owner's PR checkout: {'; '.join(wrong)}; nothing was posted", "pr", "pass root=PR_TREE of your own PR", 2)


def review_rounds(root: Path, repo: str, pr: int, review_dir: Path | None = None) -> dict[str, object]:
    """Whether `root` is the owner's checkout of the PR (`owner`: the close's own check), the reviews `crew review
    close` reports, oldest first (`reviews`: the PR review and the self-review rounds in `root` after it; [] with none),
    and the resolve run's approved plan its close has not finished (`plan`: null with none).

    Args:
        root: the PR's worktree (PR_TREE) the self-review rounds ran in
        repo: OWNER/REPO
        pr: the PR number
        review_dir: the crew PR review (default: the newest PR review of repo#pr among the review directories)
    """
    tree = root.resolve()
    try:
        owner = not ownership(tree, repo, pr)
    except GitError as error:
        raise ToolError("usage", f"{tree} is not a checkout: {error}", "pr", hint="pass root as a checkout of the PR's repository", exit=2) from error
    found = [str(path) for path in reviews(repo, pr, ledger_target(None, repo, pr), tree, review_dir)]
    plan = read_plan(plan_file(repo, pr))
    current = plan if plan is not None and plan.worktree == str(tree) and plan.current() else None
    return {"owner": owner, "reviews": found, "plan": asdict(current) if current else None}


def commit_fixes(git: Commit, paths: list[str] | None, held: Held | None = None) -> bool:
    """Stage and commit the fixes after the credential scan, True when a commit was made; staged files other than `paths`
    refuse, and so does a kept plan's review hold before the commit, which records the new HEAD in the plan."""
    try:
        before = head_sha(git.tree)
        stage(git)
        staged = set(staged_paths(git.tree))
        if paths is not None and staged and staged != set(paths):
            extra, missing = ", ".join(sorted(staged - set(paths))), ", ".join(sorted(set(paths) - staged))
            said = "; ".join(filter(None, (extra and f"not approved: {extra}", missing and f"approved but unchanged: {missing}")))
            fix = f"revert or unstage (`git restore --staged <file>`) what was not approved, then {git.rerun}"
            raise ToolError("refused", f"the staged files are not the approved paths ({said}); nothing was committed or posted", "commit", fix)
        if held is not None:
            held.check(git.tree)
        made = commit(git) != before
        if made and held is not None:
            held.committed(git.tree)
        return made
    except (Stop, GitError) as error:
        raise ToolError("failed", f"close stopped at commit: {error}; nothing was posted", "commit", f"fix it, then {git.rerun}") from error


def on_origin(tree: Path) -> bool:
    """HEAD is already in `origin/<branch>`."""
    try:
        return is_ancestor(tree, "HEAD", f"origin/{current_branch(tree)}")
    except GitError:
        return False


def publish(git: Commit, repo: str, close: CloseRecord, head: str) -> None:
    """Push HEAD when origin lacks it (never forced), then record the close's named commit as pushed."""
    if not on_origin(git.tree):
        try:
            push(git)
        except (Stop, GitError) as error:
            raise ToolError("failed", f"close stopped at push: {error}; nothing was posted", "push", f"fix it, then {git.rerun}") from error
    if (close.commit, close.pushed) != (head, True):
        write_close(repo, close, commit=head, push=PUSHED)


def thread_call(closed: Closed, thread: str, rerun: str, call: Callable[[], object]) -> None:
    """One `pr_thread` call of the close; a gh error stops it, naming what was done."""
    try:
        call()
    except ToolError as error:
        done = f"pushed {closed.commit or 'nothing'}; replied: {', '.join(closed.replied) or 'none'}; resolved: {', '.join(closed.resolved) or 'none'}"
        fix = f"{rerun} with the same replies: it skips the threads already answered"
        raise ToolError("gh", f"close stopped at thread {thread}: {error}; {done}; no summary posted", "reply", fix) from error


def answer(closed: Closed, close: CloseRecord, repo: str, pr: int, replies: dict[str, dict], run: str, rerun: str) -> None:
    """Reply to each thread `close` has not answered, recording each reply as it lands, and resolve it unless `resolve` is false."""
    for thread, reply in replies.items():
        if thread in close.replied:
            closed.skipped.append(thread)
        else:
            body = str(reply["body"]).replace(COMMIT_MARK, closed.commit)
            thread_call(closed, thread, rerun, partial(pr_thread, "reply", repo, pr, thread, str(reply["comment_id"]), body, execute=True, run=run))
            closed.replied.append(thread)
            write_close(repo, close, replied=[thread])
            append_run(close.id, "steps", completed=[thread])
        if reply.get("resolve", True):  # resolving a resolved thread changes nothing
            thread_call(closed, thread, rerun, partial(pr_thread, "resolve", repo, pr, thread, execute=True, run=run))
            closed.resolved.append(thread)


def finish(closed: Closed, close: CloseRecord, repo: str, reported: list[str], held: Held | None) -> None:
    """The close's end line, with the fingerprints its summary reported, and the kept plan removed; after the posts a
    failed write is a `warning`."""
    try:
        write_close(repo, close, reported=reported, end=DONE, comment=closed.comment)
    except ToolError as error:
        closed.warning = f"{error}; every post is done, but the next close may report this summary's decisions again"
    append_run(close.id, "end", outcome=DONE, report=closed.comment)
    if held is not None:
        closed.warning = "; ".join(filter(None, (closed.warning, held.drop())))


def unanswered(closed: Closed, repo: str, pr: int) -> None:
    """Add each unresolved thread no reply answered to `open`, `awaiting reviewer` when the PR's author spoke last;
    `warning` when the read fails or leaves pages unread."""
    try:
        threads, more, _ = thread_pages(repo, pr)
        author = str((pr_read("view", repo=repo, pr=pr, fields="author").record.get("author") or {}).get("login") or "")
    except ToolError as error:
        closed.warning = closed.warning or f"the unresolved threads could not be read ({error}); every post is done, so do not close again"
        return
    if more:
        closed.warning = closed.warning or f"the open list is partial: the threads read stopped after {MAX_PAGES} pages"
    answered = set(closed.replied) | set(closed.skipped)
    awaiting = set(current_ids(threads)) - set(waiting_ids(threads, author))  # the owner spoke last: the reviewer's turn
    closed.open += [
        f"thread {t['id']}: {'awaiting reviewer' if t['id'] in awaiting else 'unanswered'}"
        for t in threads
        if t.get("id") and not t.get("isResolved") and t["id"] not in answered
    ]


def discarded(repo: str, pr: int) -> Closed:
    """crew resolve PR's defer answer: the kept plan and its handed-over checks removed, nothing committed or posted."""
    for path in (plan_file(repo, pr), checks_file(repo, pr)):
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            raise ToolError(
                "failed", f"{path} could not be removed: {error}; nothing was posted", "plan", hint="fix the file's permissions, then close again"
            ) from error
    return Closed("", [])


def fresh_action_run(repo: str, pr: int, held: Held | None, resumed: bool) -> str:
    """Start the run that owns the close's action; a first close validates the kept resolver snapshot first, a resumed
    one does not (its answered threads already left the live set)."""
    if held is None:
        return ""
    expected = None if resumed else list(held.plan.snapshot)
    record = pr_read("threads", repo=repo, pr=pr, start_run=True, expected_thread_ids=expected).record
    return str(record["run"])


def review_close(
    root: Path,
    repo: str,
    pr: int,
    title: str,
    review_dir: Path | None = None,
    replies: dict[str, dict] | None = None,
    attribution: str = "",
    threads_only: bool = False,
    snapshot: list[str] | None = None,
    paths: list[str] | None = None,
    no_review: bool = False,
    discard_plan: bool = False,
) -> Closed:
    """After the owner's go: commit, push, answer and resolve the threads, post the findings' summary, list what stays open.

    Args:
        root: the PR's worktree (PR_TREE), on its head branch, holding the uncommitted fixes
        repo: OWNER/REPO
        pr: the PR number
        title: the commit message, in the repository's configured format
        review_dir: the crew PR review the summary reports (default: the newest PR review of repo#pr among the review directories)
        replies: thread id → {comment_id, body, resolve (default true)}; `{commit}` in a body becomes the fix commit
        attribution: the commit's trailer line
        threads_only: crew resolve PR's close: no findings' summary; the replies, run and paths are kept as its plan, and
            a call with neither replies nor paths resumes the kept plan (TOOLS.md "Respond's review")
        snapshot: the plan's unresolved current thread ids; the action validates them before it starts its run
        paths: the files the rounds changed: a staged set that differs refuses
        no_review: with `threads_only`, the owner's per-run answer: commit `paths` with no review (wins over the kept plan's)
        discard_plan: with `threads_only`, remove the kept plan and post nothing (crew resolve PR's defer answer)
    """
    if threads_only and discard_plan:
        return discarded(repo, pr)
    replies, rerun, mode = replies or {}, RERUN[threads_only], CloseMode.THREADS if threads_only else CloseMode.PR
    malformed = [thread for thread, reply in replies.items() if not (isinstance(reply, dict) and reply.get("comment_id") and reply.get("body"))]
    if malformed:
        raise ToolError(
            "usage", f"a reply needs comment_id and body: {', '.join(malformed)}", "replies", hint="give each reply a comment_id and a body", exit=2
        )
    tree, key = root.resolve(), ledger_target(None, repo, pr)
    try:
        owned_head(tree, repo, pr)
        git = Commit(tree=tree, branch=current_branch(tree), remote="origin", title=title.strip(), attribution=attribution.strip() or ATTRIBUTION, rerun=rerun)
    except GitError as error:
        raise ToolError(
            "usage", f"{tree} is not a checkout: {error}; nothing was posted", "pr", hint="pass root as a checkout of the PR's repository", exit=2
        ) from error
    held = settled_plan(repo, pr, tree, replies, snapshot, paths, no_review) if threads_only else None
    replies, paths = (held.plan.replies, list(held.plan.paths) or None) if held else (replies, paths)
    found = [] if threads_only else reviews(repo, pr, key, tree, review_dir)
    if not threads_only and not found:
        raise ToolError("review", f"no crew PR review of {repo}#{pr} among the review directories", "summary", "review the PR first", 2)
    loaded, closes, digest = review_findings(found), read_closes(repo, key), replies_hash(replies)
    resumed = resumable(closes, digest, mode)
    run = fresh_action_run(repo, pr, held, resumed is not None)
    earlier = [close for close in closes if close is not resumed]
    body, still, reported = summary_comment(loaded, {each for close in earlier for each in close.reported}) if loaded else ("", [], [])
    fresh, named = commit_fixes(git, paths, held), [close.commit for close in earlier if close.commit and close.pushed]
    head = head_sha(tree)
    has_commit = fresh or not on_origin(tree) or head != (named[-1] if named else "")
    if not has_commit and (COMMIT_MARK in body or any(COMMIT_MARK in str(reply["body"]) for reply in replies.values())):
        fix = f"make the fix in a round, or drop the claim, then {rerun}"
        raise ToolError("refused", f"nothing to commit, but a reply or the summary claims a fix in {COMMIT_MARK}; nothing was posted", "commit", fix)
    close = begin(repo, key, closes, resumed, digest, mode)
    if resumed is None:
        append_run(close.id, "start", kind="close", mode=mode, target=key)
    closed = Closed(head_sha(tree, short=True) if has_commit else "", still)
    if has_commit:
        publish(git, repo, close, head)
    closed.open += [f"thread {thread}: replied, left open" for thread, reply in replies.items() if reply.get("resolve") is False]
    answer(closed, close, repo, pr, replies, run, rerun)
    if body:
        posted = gh("pr", "comment", str(pr), "--repo", repo, "--body", body.replace(COMMIT_MARK, closed.commit), cwd=None)
        if posted.returncode:
            raise ToolError("gh", f"the summary comment failed: {posted.stderr.strip() or posted.returncode}; every thread is answered", "comment", rerun)
        closed.comment = posted.stdout.strip()
    finish(closed, close, repo, reported, held)
    if held is not None:
        with contextlib.suppress(OSError):  # left behind, a follow-up at this head stays quiet on the checks it names
            checks_file(repo, pr).unlink(missing_ok=True)
    unanswered(closed, repo, pr)
    return closed
