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
    "One body per anchor, blocking first. Paste each under its own line; nothing "
    "here was posted. A body ending in a GitHub suggestion block is a one-click commit of the "
    "anchored range."
)
NOT_POSTED_HEADING = "# Not posted"
NOT_POSTED_INTRO = "Findings the review does not post, each with why: dropped, merged into a comment above, or unresolved."
SEVERITY = (Label.BLOCKING, Label.ATTENTION, Label.CONCERN, Label.NEEDS_MORE_INFO, Label.NIT)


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


def is_verified(findings: list[Finding]) -> bool:
    """True when reviewer-verifier settled this review's findings: only its confirmed ones are posted."""
    return any(f.result is not ABSENT for f in findings)


def is_posted(finding: Finding, verified: bool) -> bool:
    """True for a finding that becomes a comment: an emitted one, and in a verified review a confirmed one."""
    return finding.is_emitted() and finding.label in COMMENTED_LABELS and (not verified or finding.text("result") == "confirmed")


def missing_comments(findings: list[Finding], mode: str) -> list[str]:
    """Titles of a PR review's posted findings that still need a comment body, in report order."""
    if mode != Mode.PR:
        return []
    verified = is_verified(findings)
    return [f.title for f in findings if is_posted(f, verified) and not comment_body(f)]


def fix_status(finding: Finding) -> list[str]:
    """The fix's tradeoffs, the fixes it waits for, and whether it ran: the parts of a verified comment beside its body."""
    ran = finding.text("ran").strip()
    after = finding.depends_on if isinstance(finding.depends_on, list) else []
    return [
        f"Tradeoffs: {finding.text('tradeoffs').strip()}" if finding.text("tradeoffs").strip() else "",
        f"Depends on: {'; '.join(str(title) for title in after)}" if after else "",
        ("Fix " + ran if ran.lower().startswith("not run") else f"Fix ran: {ran}") if ran else "",
    ]


def not_posted(findings: list[Finding], numbers: dict[str, int]) -> list[Section]:
    """One section per finding the review does not post: why, and for a merged one the point it made, so text a
    comment above left out is still in the file. `numbers` maps a posted comment's group to its number."""
    out = []
    for finding in findings:
        result, reason = finding.text("result"), finding.text("reason").removeprefix("verifier: ").strip()
        if finding.disposition == "merged":
            into = numbers.get(finding.merged_into)
            merged = f"Merged into {f'comment {into}' if into else 'a finding not posted'}" + (f": {reason}" if reason else ".")
            parts = [merged, finding.text("comment").strip(), fix_guidance(finding)]
        elif result == "dropped":
            parts = [f"Dropped: {reason}", f"Disproved at `{finding.text('evidence')}`." if finding.text("evidence") else ""]
        elif result == "unresolved":
            parts = [f"Unresolved, {reason}" if reason else "Unresolved.", finding.text("validation").strip()]
        else:
            continue
        out.append(Section(f"## {finding.title} ({anchor(finding) or 'no anchor'})", render_spaced([Section("", part) for part in parts if part])))
    return out


def render(findings: list[Finding], head: str = "") -> str:
    """`comments.md`: one section per drafted comment, blocking first, each ready to paste; then what is not posted.
    A blank line below the intro, and a `---` rule between comments."""
    verified = is_verified(findings)
    drafted = sorted((f for f in findings if is_posted(f, verified) and comment_body(f)), key=lambda f: SEVERITY.index(Label(f.label)))
    lead = [COMMENTS_INTRO, f"Reviewed at: {head}" if head else "", "" if drafted else "No comments were drafted for this review."]
    top = Section(COMMENTS_HEADING, render_spaced([Section("", line) for line in lead]))
    comments = []
    for index, finding in enumerate(drafted, 1):
        excerpt = finding.text("excerpt").strip("\n").rstrip()  # blank lines go; the first line keeps its indent
        evidence = evidence_reference(finding)
        verified_label = f"Verified lines from `{evidence}`" if evidence and evidence != anchor(finding) else "Verified lines"
        verified_lines = f"{verified_label}:\n\n{fence(excerpt)}"
        parts = [
            f"_{label_with_score(finding)} {finding.title}_",
            comment_body(finding),
            fix_guidance(finding),
            *fix_status(finding),
            suggestion_block(finding),  # ends the pasted comment: GitHub reads the suggestion from its text
            verified_lines if excerpt else "",
        ]
        comments.append(Section(f"## {index}. {anchor(finding) or 'no anchor'}", render_spaced([Section("", part) for part in parts])))
    numbers = {f.group: index for index, f in enumerate(drafted, 1) if f.group}
    left = not_posted(findings, numbers)
    tail = [Section("", render_section(Section(NOT_POSTED_HEADING, f"{NOT_POSTED_INTRO}\n\n" + render_joined(left))))] if left else []
    return render_spaced([Section("", render_section(top)), Section("", render_joined(comments)), *tail])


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
    verified = is_verified(findings)
    return Commented(str(write(path.parent, findings, head)), sum(1 for f in findings if is_posted(f, verified) and comment_body(f)))
