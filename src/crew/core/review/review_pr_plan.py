"""The write half of the PR family: the `pr-thread` mutation and the paste-ready comment bodies.

`pr-thread` plans a reply or resolve by default and acts only with `execute`; the plan names the exact `gh` argv.
`review-comments` writes `comments.md`, one body per anchored finding (a draft; nothing here posts).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from crew.core.review.review_models import Finding, to_finding
from crew.core.review.review_render import label_with_score
from crew.core.review.review_vocabulary import ABSENT
from crew.lib.errors import ToolError
from crew.lib.files import atomic_write, read_json_object
from crew.lib.git import gh
from crew.lib.runs import append_run, open_run, read_runs

INSTALLED_QUERY = ".agent/bin/pr-review-threads.graphql"  # under HOME, read at call time
RESOLVE_QUERY = "mutation($threadId: ID!) { resolveReviewThread(input: {threadId: $threadId}) { thread { isResolved } } }"


def default_query() -> Path:
    """The graphql asset: the installed link when one exists, else the copy beside this file.

    An asset is read, not installed, so `install.sh` links none. An installed path is still
    preferred when present, because a plan printed for an operator to run
    by hand should name the stable path they will find.
    """
    installed = Path.home() / INSTALLED_QUERY
    if installed.is_file():
        return installed
    return Path(__file__).resolve().with_name("pr-review-threads.graphql")


def repository(value: str) -> tuple[str, str]:
    try:
        owner, name = value.split("/", 1)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--repo must be OWNER/REPO") from error
    return owner, name


def query_command(query: Path, owner: str, name: str, pr: int, cursor: str | None) -> list[str]:
    """The argv for one page of review threads; the cursor is added only when a caller passed one."""
    command = ["gh", "api", "graphql", "-F", f"query=@{query}", "-f", f"owner={owner}", "-f", f"repo={name}", "-F", f"pr={pr}"]
    if cursor:
        command.extend(["-f", f"cursor={cursor}"])
    return command


@dataclass
class ThreadAction:
    """One review-thread mutation: the exact `gh` argv, whether it ran, what GitHub answered, and the steps it `completed`."""

    action: str
    command: list[str]
    executed: bool
    answer: str = ""
    completed: list[str] = field(default_factory=list)


def pr_thread(
    action: Literal["reply", "resolve"], repo: str, pr: int, thread_id: str, comment_id: str = "", body: str = "", execute: bool = False, run: str = ""
) -> ThreadAction:
    """Reply on or resolve one PR review thread: the plan by default; `execute` runs it, only after the owner's go.

    Args:
        action: reply, or resolve
        repo: OWNER/REPO
        pr: the PR number
        thread_id: the thread's node id
        comment_id: reply: the thread's first comment's databaseId
        body: reply: the approved reply
        execute: run the call (default: return the plan, call nothing)
        run: the resolve run the threads read started (its `run`; default: the PR's newest)
    """
    try:
        owner, name = repository(repo)
    except argparse.ArgumentTypeError as error:
        raise ToolError("usage", str(error), "repo", exit=2) from error
    if action == "reply" and not (comment_id and body):
        raise ToolError("usage", "a reply needs comment_id and body", "arguments", exit=2)
    command = (
        ["gh", "api", "graphql", "-F", f"threadId={thread_id}", "-f", f"query={RESOLVE_QUERY}"]
        if action == "resolve"
        else ["gh", "api", f"repos/{owner}/{name}/pulls/{pr}/comments/{comment_id}/replies", "-f", f"body={body}"]
    )
    if not execute:
        return ThreadAction(action, command, False)
    result = gh(*command[1:], cwd=None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", action)
    run = run or open_run(f"resolve {repo}#{pr}")
    append_run(run, "steps", completed=[thread_id])  # a reply completes an Ask or Decide thread, which stays open
    ledgered = next((each for each in read_runs() if each.id == run), None)
    if ledgered and set(ledgered.steps) <= set(ledgered.completed):  # a thread left open settles by the quiet window
        append_run(run, "end", outcome="done")
    return ThreadAction(action, command, True, result.stdout.strip(), [thread_id])


# A PR comment is how a finding reaches the author, so every emitted label needs one — a nit
# included. Excluding nits produced a PR review with three findings, no `comments.md`, and no
# warning: the file is what the user pastes, and the nits were the whole review.
COMMENTED_LABELS = frozenset({"blocking", "attention", "needs more info", "nit"})
FENCE = "```"


def anchor(finding: Finding) -> str:
    """The `path:line` a comment attaches to, or "" when the finding has no usable anchor."""
    path = finding.text("file").strip()
    line = finding.text("line").strip()
    if not path:
        return ""
    return f"{path}:{line}" if line else path


def comment_body(finding: Finding) -> str:
    """The body written for this finding, or "" when the orchestrator wrote none."""
    return "" if finding.comment is ABSENT else str(finding.comment or "").strip()


def suggestion_block(finding: Finding) -> str:
    """The replacement code as a GitHub ```` ```suggestion ```` block, or "" when there is none.

    The fence carries no info string: GitHub turns a bare ```` ```suggestion ```` block into a
    one-click commit of the anchored range, so any other token silently demotes it to a plain code
    block. A writer that supplied its own fence — the common mistake, since the prose asks for one —
    is unwrapped here rather than rendered inside a second fence.
    """
    body = "" if finding.suggestion is ABSENT else str(finding.suggestion or "")
    body = body.strip("\n")
    if body.lstrip().startswith(FENCE) and body.rstrip().endswith(FENCE):
        inner = body.lstrip()[len(FENCE) :]
        body = inner[: inner.rindex(FENCE)]
        body = body.split("\n", 1)[1] if "\n" in body else ""
        body = body.strip("\n")
    if not body.strip():
        return ""
    return f"{FENCE}suggestion\n{body}\n{FENCE}"


def missing_comments(findings: list[Finding], mode: str) -> list[str]:
    """Titles of emitted findings that still need a comment body, in report order.

    Only PR mode is gated: a self-review's findings are read by the person who ran it, so demanding
    a second wording there would be a copy of the same text with no reader.
    """
    if mode != "pr":
        return []
    return [f.title for f in findings if f.is_emitted() and f.label in COMMENTED_LABELS and not comment_body(f)]


def render(findings: list[Finding], head: str = "") -> str:
    """`comments.md`: one section per comment, in report order, each ready to paste.

    Order is the report's, so a reviewer pastes in the order they wrote the review. Nothing is
    repeated from the report's prose: the body is the whole comment, because the author of the PR
    reads one comment at a time and never sees this file.
    """
    lines = [
        "# Review comments",
        "",
        "One body per anchor, in the order of `report.md`. Paste each under its own line; nothing "
        "here was posted. A body ending in a GitHub suggestion block is a one-click commit of the "
        "anchored range.",
        "",
    ]
    if head:
        lines += [f"Reviewed at: {head}", ""]
    drafted = [f for f in findings if f.is_emitted() and comment_body(f)]
    if not drafted:
        return "\n".join(lines + ["No comments were drafted for this review.", ""])
    for index, finding in enumerate(drafted, 1):
        lines += [f"## {index}. {anchor(finding) or 'no anchor'}", "", f"_{label_with_score(finding)} {finding.title}_", "", comment_body(finding), ""]
        replacement = suggestion_block(finding)
        if replacement:
            # The block goes inside the body, last: a suggestion is the actionable half of the
            # comment, and GitHub reads it from the comment text rather than from this file.
            lines += [replacement, ""]
        excerpt = finding.text("excerpt").strip()
        if excerpt:
            lines += ["Verified lines:", "", FENCE, excerpt, FENCE, ""]
        lines += ["---", ""]
    return "\n".join(lines)


def write_for_mode(review_dir: Path, findings: list[Finding], mode: str, head: str = "") -> Path | None:
    """Write `comments.md` for a PR review; None when a PR review exists but worded nothing.

    Three cases, and the file matters in two of them. A clean review — no emitted finding at all —
    still gets the file, saying so, because Step 8 reports its path and must never link a file that
    was not written. Emitted findings with bodies get the
    file. Emitted findings with no bodies get a warning and no file: a file saying "no comments were
    drafted" would misreport findings that exist but were never worded.
    """
    if mode != "pr":
        return None
    pending = missing_comments(findings, mode)
    if pending:
        print(f"warning: no comment drafted for {len(pending)} finding(s): {'; '.join(pending)}", file=sys.stderr)
    if not any(f.is_emitted() for f in findings):
        return write(review_dir, findings, head)
    if not any(f.is_emitted() and comment_body(f) for f in findings):
        print(f"warning: no paste-ready comment exists for this PR review; call review-comments for {review_dir} with a body per finding", file=sys.stderr)
        return None
    return write(review_dir, findings, head)


def write(review_dir: Path, findings: list[Finding], head: str = "") -> Path:
    """Write `comments.md` beside the report, returning the path."""
    path = review_dir / "comments.md"
    atomic_write(path, render(findings, head))
    return path


@dataclass
class Commented:
    """The `comments.md` written and how many bodies it holds."""

    comments: str
    drafted: int


def review_comments(review_dir: Path, bodies: dict[str, str] | None = None, head: str = "") -> Commented:
    """Write a PR review's `comments.md`, one paste-ready body per anchored finding; refuses while one has no body.

    Args:
        review_dir: the review run's directory
        bodies: the comment you wrote for each finding, by fingerprint; recorded in consolidation.json
        head: the reviewed SHA
    """
    path = review_dir.resolve() / "consolidation.json"
    try:
        payload = read_json_object(path, "findings")
    except ValueError as error:
        raise ToolError("review", str(error), "comments", exit=2) from error
    for item in payload["findings"]:
        if isinstance(item, dict) and item.get("fingerprint") in (bodies or {}):
            item["comment"] = (bodies or {})[item["fingerprint"]]
    if bodies:
        atomic_write(path, json.dumps(payload, indent=2) + "\n")
    findings = [to_finding(item, index) for index, item in enumerate(payload["findings"], 1)]
    pending = missing_comments(findings, "pr")
    if pending:
        raise ToolError("refused", "no comment drafted for: " + "; ".join(pending), "comments", "pass each one's body in bodies, by fingerprint")
    return Commented(str(write(path.parent, findings, head)), sum(1 for f in findings if f.is_emitted() and comment_body(f)))
