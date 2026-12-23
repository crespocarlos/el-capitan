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
from crew.core.review.review_records import append_run, open_run, read_runs
from crew.core.review.review_render import label_with_score
from crew.core.review.review_vocabulary import ABSENT, EVIDENCE_LOCATION, Label, Mode
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write, read_json_object
from crew.lib.github import gh
from crew.lib.markdown import Section, fence, fences, lines_of, render_joined, render_section, render_spaced

INSTALLED_QUERY = ".agent/bin/pr-review-threads.graphql"  # under HOME, read at call time
RESOLVE_QUERY = "mutation($threadId: ID!) { resolveReviewThread(input: {threadId: $threadId}) { thread { isResolved } } }"
COMMENTED_LABELS = frozenset({Label.BLOCKING, Label.ATTENTION, Label.NEEDS_MORE_INFO, Label.NIT})  # every emitted label, nits too
COMMENTS_HEADING = "# Review comments"
COMMENTS_INTRO = (
    "One body per anchor, in the order of `report.md`. Paste each under its own line; nothing "
    "here was posted. A body ending in a GitHub suggestion block is a one-click commit of the "
    "anchored range."
)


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
        raise ToolError("usage", str(error), "repo", hint="pass repo as owner/repo", exit=2) from error
    if action == "reply" and not (comment_id and body):
        raise ToolError("usage", "a reply needs comment_id and body", "arguments", hint="pass comment_id and body", exit=2)
    command = (
        ["gh", "api", "graphql", "-F", f"threadId={thread_id}", "-f", f"query={RESOLVE_QUERY}"]
        if action == "resolve"
        else ["gh", "api", f"repos/{owner}/{name}/pulls/{pr}/comments/{comment_id}/replies", "-f", f"body={body}"]
    )
    if not execute:
        return ThreadAction(action, command, False)
    result = gh(*command[1:], cwd=None)
    if result.returncode:
        raise ToolError(
            "gh", result.stderr.strip() or f"gh exit {result.returncode}", action, hint="check `gh auth status` and the thread or comment id, then retry"
        )
    run = run or open_run(f"resolve {repo}#{pr}")
    append_run(run, "steps", completed=[thread_id])  # a reply completes an Ask or Decide thread, which stays open
    ledgered = next((each for each in read_runs() if each.id == run), None)
    if ledgered and set(ledgered.steps) <= set(ledgered.completed):  # a thread left open settles by the quiet window
        append_run(run, "end", outcome="done")
    return ThreadAction(action, command, True, result.stdout.strip(), [thread_id])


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
    """The replacement code as a bare `suggestion` block (any other info string demotes it), a writer's own fence
    unwrapped; "" when there is none."""
    body = "" if finding.suggestion is ABSENT else str(finding.suggestion or "")
    body = body.strip("\n")
    found = fences(body)
    if len(found) == 1 and found[0].start == 0 and found[0].end == len(lines_of(body)):
        body = found[0].body.strip("\n")
    if not body.strip():
        return ""
    return fence(body, "suggestion")


def fix_guidance(finding: Finding) -> str:
    """Optional prose guidance, distinct from the replacement GitHub can apply."""
    fix = finding.text("fix").strip()
    return f"Fix: {fix}" if fix else ""


def evidence_reference(finding: Finding) -> str:
    """The cited source location when recorded, else ""."""
    match = EVIDENCE_LOCATION.match(finding.text("evidence"))
    return f"{match.group('path')}:{match.group('line')}" if match else ""


def missing_comments(findings: list[Finding], mode: str) -> list[str]:
    """Titles of a PR review's emitted findings that still need a comment body, in report order."""
    if mode != Mode.PR:
        return []
    return [f.title for f in findings if f.is_emitted() and f.label in COMMENTED_LABELS and not comment_body(f)]


def render(findings: list[Finding], head: str = "") -> str:
    """`comments.md`: one section per drafted comment, in report order, each ready to paste; a blank line below the
    intro, and a `---` rule between comments."""
    drafted = [f for f in findings if f.is_emitted() and comment_body(f)]
    lead = [COMMENTS_INTRO, f"Reviewed at: {head}" if head else "", "" if drafted else "No comments were drafted for this review."]
    top = Section(COMMENTS_HEADING, render_spaced([Section("", line) for line in lead]))
    comments = []
    for index, finding in enumerate(drafted, 1):
        excerpt = finding.text("excerpt").strip()
        evidence = evidence_reference(finding)
        verified_label = f"Verified lines from `{evidence}`" if evidence and evidence != anchor(finding) else "Verified lines"
        verified = f"{verified_label}:\n\n{fence(excerpt)}"
        parts = [
            f"_{label_with_score(finding)} {finding.title}_",
            comment_body(finding),
            fix_guidance(finding),
            suggestion_block(finding),  # ends the pasted comment: GitHub reads the suggestion from its text
            verified if excerpt else "",
        ]
        comments.append(Section(f"## {index}. {anchor(finding) or 'no anchor'}", render_spaced([Section("", part) for part in parts])))
    return render_spaced([Section("", render_section(top)), Section("", render_joined(comments))])


def write_for_mode(review_dir: Path, findings: list[Finding], mode: str, head: str = "") -> Path | None:
    """Write `comments.md` for a PR review, a clean one included; None when an emitted finding has no body."""
    if mode != Mode.PR:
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
        raise ToolError("review", str(error), "comments", hint="run crew_review_finish for this review_dir first", exit=2) from error
    for item in payload["findings"]:
        if isinstance(item, dict) and item.get("fingerprint") in (bodies or {}):
            item["comment"] = (bodies or {})[item["fingerprint"]]
    if bodies:
        atomic_write(path, json.dumps(payload, indent=2) + "\n")
    findings = [to_finding(item, index) for index, item in enumerate(payload["findings"], 1)]
    pending = missing_comments(findings, Mode.PR)
    if pending:
        raise ToolError("refused", "no comment drafted for: " + "; ".join(pending), "comments", "pass each one's body in bodies, by fingerprint")
    return Commented(str(write(path.parent, findings, head)), sum(1 for f in findings if f.is_emitted() and comment_body(f)))
