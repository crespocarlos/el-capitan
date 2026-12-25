"""PR, related PR history, repository, issue, review-thread, CI-check and PR-head facts: `crew-tool.py pr-read` (the
`crew` MCP server's `crew_pr_read`), so a read-only agent reads GitHub without a shell.

`pr_read` returns the fields asked for; `threads` is a flat object (`pageInfo`, `threads`, three counts) over every
page; `checks` lists the PR's checks, each failed one with an excerpt of its job log; `status` says in one call
whether the PR needs its owner (`next`), with no job log; `head` writes the changed files at the head (`review_head`).
The gh argv of one read is `lib.github.read_argv`, which `crew-ls` also runs. A field gh did not return is absent; a failed call raises with gh's stderr.
"""

from __future__ import annotations

import json
import re
import secrets
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.lib.cli import ToolError, checkout_root
from crew.lib.files import utc_stamp
from crew.lib.github import ALIASES, DEFAULT_FIELDS, field_list, flag, gh, gh_hint, pr_list_argv, read_argv

THREADS_PATH = ("data", "repository", "pullRequest", "reviewThreads")
MAX_PAGES = 20
RELATED_SCAN_LIMIT = 30
RELATED_RESULT_LIMIT = 8
RELATED_PATH_LIMIT = 100
DIFF_CAP = 40_000  # bytes of patch one `diff` read returns
GH_SHAPE = "gh answered in a shape this tool does not read: update the gh CLI (`gh --version`), then retry"
RELATED_FIELDS = ["number", "title", "url", "state", "isDraft", "updatedAt", "labels", "files", "changedFiles"]
CHECK_FIELDS = "name,state,bucket,link,workflow"
CHECKS_READ = (0, 1, 8)  # gh pr checks exits 1 when a check failed and 8 while one is pending: both still print JSON
LOG_LINES = 150  # of a failed job's log, ending at its first error; a linter's report runs past 60
LOG_BYTES = 8_000  # one excerpt
LOGS_TOTAL = 24_000  # every excerpt of one read
JOB = re.compile(r"/actions/runs/\d+/job/(\d+)")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ?")
STATUS_FIELDS = "state,mergeable,reviewDecision,headRefOid,baseRefName,author"
Next = Literal["closed", "conflicts", "work", "changes_requested", "wait", "nothing"]


class ReadError(RuntimeError):
    """gh answered, but not with the record the call asked for."""


@dataclass
class PrRecord:
    """One gh read: the record's fields (view, repo, issue) or the patch (diff)."""

    kind: str
    record: dict
    diff: str = ""


def pr_read(
    kind: Literal["view", "diff", "repo", "issue", "threads", "checks", "status", "head", "related"],
    repo: str = "",
    pr: int = 0,
    number: int = 0,
    fields: str = "",
    out: str = "",
    root: str = "",
    start_run: bool = False,
    expected_thread_ids: list[str] | None = None,
    paths: list[str] | None = None,
) -> PrRecord:
    """A PR, its diff, related PR history, review threads, CI checks or head files, a repository or an issue, read through gh.

    Args:
        kind: view (a PR), diff (its patch), related (recent PRs sharing paths), threads (every review thread), checks (its CI
            checks, a failed one with its job log's lines up to the first error), status (whether the PR needs its
            owner: `next`, the `waiting` threads, the failing and pending checks), head (changed files), repo or issue
        repo: OWNER/REPO (default: the repository of `root`; threads, checks, status and head need it)
        pr: the PR number (default: the PR of the branch checked out in `root`)
        number: the issue number (issue)
        fields: comma-separated gh JSON fields (view, repo, issue); a field gh did not return is absent
        out: head: the directory to write `files/` and `index.json` under (default: a new temporary one)
        root: the checkout a read without `repo`, or a view or diff without `pr`, resolves against
        start_run: threads: start a resolve run in the runs ledger after validating expected_thread_ids
        expected_thread_ids: threads: the snapshot's unresolved current ids; a differing fresh read refuses
        paths: related: changed paths to match against at most 30 recent PRs. diff: only these files or folders;
            without them a large patch is cut between files, and the cut files are named
    """
    if kind == "issue" and not number:
        raise ToolError("usage", "issue needs a number", "arguments", "pass number", 2)
    if kind in ("threads", "checks", "status", "head") and not ("/" in repo and pr):
        raise ToolError("usage", f"{kind} needs a repo and a pr", "arguments", "pass repo as owner/repo and pr", 2)
    if kind == "threads":
        return PrRecord(kind, review_threads(repo, pr, start_run, expected_thread_ids))
    if kind == "checks":
        return PrRecord(kind, pr_checks(repo, pr))
    if kind == "status":
        return PrRecord(kind, pr_status(repo, pr))
    if kind == "head":
        return PrRecord(kind, head_files(repo, pr, Path(out) if out else Path(tempfile.mkdtemp(prefix="crew-pr-head-"))))
    if kind == "related":
        return PrRecord(kind, related_prs(repo, paths or []))
    names = field_list(fields or DEFAULT_FIELDS.get(kind, ""))
    local = not repo or (kind in ("view", "diff") and not pr)  # gh answers from the checkout it runs in
    if local and not root:
        raise ToolError("usage", f"{kind} without repo or pr reads a checkout", "arguments", "pass root (the checkout)", 2)
    result = gh(*read_argv(kind, repo, pr or None, number, names), cwd=checkout_root(root) if local else None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", f"pr {kind}", gh_hint(result.stderr), result.returncode)
    if kind == "diff":
        return PrRecord(kind, {}, narrowed(result.stdout, paths or []))
    try:
        record = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"{kind} returned no JSON ({error})", f"pr {kind}", GH_SHAPE) from error
    return PrRecord(kind, {name: record.get(ALIASES.get(name, name)) for name in names})


def narrowed(patch: str, paths: list[str]) -> str:
    """The patch's files under `paths` (all of them without), cut between files at `DIFF_CAP`: every file left out is
    named. A single file asked for comes whole, since there is nothing narrower to ask."""
    files = [(chunk.partition("\n")[0].rpartition(" b/")[2], chunk) for chunk in re.split(r"(?m)^(?=diff --git )", patch) if chunk]
    wanted = [(name, chunk) for name, chunk in files if not paths or any(name == path or name.startswith(f"{path.rstrip('/')}/") for path in paths)]
    if paths and not wanted:
        raise ToolError("usage", f"the diff changes none of {', '.join(paths)}", "paths", f"it changes {', '.join(name for name, _ in files)}", 2)
    kept, left, room = [], [], DIFF_CAP
    for name, chunk in wanted:
        size = len(chunk.encode())
        if size <= room or (len(wanted) == 1 and paths):
            kept.append(chunk)
            room -= size
        else:
            left.append(f"{name} ({size} bytes)")
    note = f"\n[left out at the {DIFF_CAP}-byte cap; read each with paths=[<file>]: {', '.join(left)}]\n" if left else ""
    return "".join(kept) + note


def related_prs(repo: str, paths: list[str]) -> dict:
    """The bounded PR history overlapping `paths`, with attached labels as evidence."""
    owner, separator, project = repo.partition("/")
    if not owner or not separator or not project or "/" in project:
        raise ToolError("usage", "related needs a repo", "repo", "pass repo as owner/repo", 2)
    requested = sorted({path.strip() for path in paths if isinstance(path, str) and path.strip()})
    if not requested:
        raise ToolError("usage", "related needs at least one changed path", "paths", "pass paths, the files the PR changes", 2)
    selected = requested[:RELATED_PATH_LIMIT]
    result = gh(*pr_list_argv(repo, RELATED_SCAN_LIMIT, RELATED_FIELDS), cwd=None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", "pr related", gh_hint(result.stderr), result.returncode)
    try:
        records = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"pr list returned no JSON ({error})", "pr related", GH_SHAPE) from error
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ToolError("gh", "pr list returned an unexpected record shape", "pr related", GH_SHAPE)

    matches = []
    incomplete_files = False
    wanted = set(selected)
    for record in records:
        files = record.get("files")
        labels = record.get("labels")
        if not isinstance(files, list) or not isinstance(labels, list):
            raise ToolError("gh", "pr list omitted files or labels", "pr related", GH_SHAPE)
        file_paths = []
        for item in files:
            path = item.get("path") if isinstance(item, dict) else item if isinstance(item, str) else None
            if not isinstance(path, str):
                raise ToolError("gh", "pr list returned an invalid file path", "pr related", GH_SHAPE)
            file_paths.append(path)
        changed_files = record.get("changedFiles")
        if not isinstance(changed_files, int) or isinstance(changed_files, bool) or changed_files < len(files):
            raise ToolError("gh", "pr list returned an invalid changed-file count", "pr related", GH_SHAPE)
        if changed_files > len(files):
            incomplete_files = True
        overlap = sorted(wanted.intersection(file_paths))
        if not overlap:
            continue
        if any(not isinstance(label, dict) or not isinstance(label.get("name"), str) for label in labels):
            raise ToolError("gh", "pr list returned an invalid label", "pr related", GH_SHAPE)
        matches.append(
            {
                "number": record.get("number"),
                "title": record.get("title"),
                "url": record.get("url"),
                "state": record.get("state"),
                "isDraft": record.get("isDraft"),
                "updatedAt": record.get("updatedAt"),
                "labels": [label["name"] for label in labels],
                "overlap": overlap,
            }
        )
    truncated = len(records) >= RELATED_SCAN_LIMIT or len(matches) > RELATED_RESULT_LIMIT or incomplete_files or len(requested) > RELATED_PATH_LIMIT
    return {
        "pullRequests": matches[:RELATED_RESULT_LIMIT],
        "scanned": len(records),
        "totalMatches": len(matches),
        "pathsConsidered": len(selected),
        "pathsOmitted": len(requested) - len(selected),
        "scanLimit": RELATED_SCAN_LIMIT,
        "truncated": truncated,
    }


def page_of(payload: dict) -> dict:
    """The `reviewThreads` object, or ReadError naming the path that was absent."""
    node: object = payload
    for key in THREADS_PATH:
        if not isinstance(node, dict) or key not in node:
            raise ReadError(f"gh's response has no {'.'.join(THREADS_PATH)}")
        node = node[key]
    if not isinstance(node, dict):
        raise ReadError(f"{'.'.join(THREADS_PATH)} is {type(node).__name__}, not an object")
    return node


def tally(merged: list[dict]) -> dict[str, int]:
    """The three counts callers filter for, over the merged set rather than one page."""

    def unresolved(thread: dict) -> bool:
        return not thread.get("isResolved")

    return {
        "resolved": sum(1 for t in merged if t.get("isResolved")),
        "unresolvedCurrent": sum(1 for t in merged if unresolved(t) and not t.get("isOutdated")),
        "unresolvedOutdated": sum(1 for t in merged if unresolved(t) and t.get("isOutdated")),
    }


def current_ids(threads: list[dict]) -> list[str]:
    """The sorted ids of the unresolved, non-outdated threads: a resolve plan's snapshot."""
    return sorted(str(thread["id"]) for thread in threads if thread.get("id") and not thread.get("isResolved") and not thread.get("isOutdated"))


def one_page(command: list[str], cursor: str | None) -> dict:
    """One page of review threads; every way it can fail raises ReadError with gh's own text."""
    result = gh(*command, *flag("-f", f"cursor={cursor}" if cursor else None), cwd=None)
    if result.returncode:
        raise ReadError(result.stderr.strip() or f"gh exit {result.returncode}")
    try:
        payload = json.loads(result.stdout)
    except ValueError as error:
        raise ReadError(f"gh returned no JSON ({error})") from error
    if payload.get("errors"):
        raise ReadError(json.dumps(payload["errors"]))
    return page_of(payload)


def waiting_ids(threads: list[dict], author: str) -> list[str]:
    """The current threads (`current_ids`) waiting on `author`: the latest comment by a person is someone else's, or
    only bots commented. An answered thread waits again once its reviewer replies; a bot after the answer does not."""
    open_ids, waiting = set(current_ids(threads)), []
    for thread in threads:
        if str(thread.get("id")) not in open_ids:
            continue
        nodes = list({node.get("id") or index: node for index, node in enumerate([*nodes_of(thread, "comments"), *nodes_of(thread, "latest")])}.values())
        people = [node for node in nodes if (node.get("author") or {}).get("__typename") != "Bot"]
        if not people or (people[-1].get("author") or {}).get("login") != author:
            waiting.append(str(thread["id"]))
    return sorted(waiting)


def failing_names(checks: list[dict]) -> list[str]:
    """The sorted names of the failed checks: what prepare keeps and the status read's `planned` compares."""
    return sorted(str(check.get("name")) for check in checks if check.get("bucket") == "fail")


def nodes_of(thread: dict, key: str) -> list[dict]:
    value = thread.get(key) or {}
    return list(value.get("nodes") or []) if isinstance(value, dict) else list(value)


def pr_status(repo: str, pr: int) -> dict:
    """Whether the PR needs its owner, from its current state alone, in `next`: closed (merged or closed), conflicts
    (CONFLICTING; UNKNOWN never counts), work (a thread waits, or a check failed that no resolve run saw at this
    head), changes_requested, wait (checks only pending) or nothing. No job log is read."""
    from crew.core.review.review_plan import checks_planned

    view = pr_read("view", repo=repo, pr=pr, fields=STATUS_FIELDS).record
    author = str((view.get("author") or {}).get("login") or "")
    head = str(view.get("headRefOid") or "")
    found: dict = {**view, "author": author, "waiting": [], "failing": [], "pending": [], "planned": False}
    if view.get("state") in ("MERGED", "CLOSED"):
        return {**found, "next": "closed"}
    threads, _more, _cursor = thread_pages(repo, pr)
    checks = pr_checks(repo, pr, logs=False)["checks"]
    failing = failing_names(checks)
    pending = sorted(str(check.get("name")) for check in checks if check.get("bucket") == "pending")
    waiting = waiting_ids(threads, author)
    planned = checks_planned(repo, pr, head, failing)
    found.update(waiting=waiting, failing=failing, pending=pending, planned=planned)
    return {**found, "next": next_step(view, waiting, failing, pending, planned)}


def next_step(view: dict, waiting: list[str], failing: list[str], pending: list[str], planned: bool) -> Next:
    if view.get("mergeable") == "CONFLICTING":
        return "conflicts"
    if waiting or (failing and not planned):
        return "work"
    if view.get("reviewDecision") == "CHANGES_REQUESTED":
        return "changes_requested"
    return "wait" if pending and not failing else "nothing"


def pr_checks(repo: str, pr: int, logs: bool = True) -> dict:
    """The PR's checks (`name`, `workflow`, `state`, `bucket`, `link`) and how many failed; with `logs` each failed
    check carries `log`, its job log's excerpt, or why there is none. Excerpts stop once `LOGS_TOTAL` is spent."""
    result = gh("pr", "checks", str(pr), "--repo", repo, "--json", CHECK_FIELDS, cwd=None)
    if result.returncode and "no checks reported" in result.stderr:
        return {"checks": [], "failing": 0}
    if result.returncode not in CHECKS_READ:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", "pr checks", gh_hint(result.stderr), result.returncode)
    try:
        checks = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"checks returned no JSON ({error})", "pr checks", GH_SHAPE) from error
    room = LOGS_TOTAL
    for check in (check for check in checks if logs and check.get("bucket") == "fail"):
        log = job_log(repo, str(check.get("link") or "")) if room > 0 else ""
        kept = bool(log) and len(log.encode()) <= room
        check["log"] = log if kept else "omitted: the read's log total is spent"
        room -= len(log.encode()) if kept else 0
    return {"checks": checks, "failing": sum(check.get("bucket") == "fail" for check in checks)}


def job_log(repo: str, link: str) -> str:
    """The excerpt of the GitHub Actions job `link` names, or `unavailable: <why>`."""
    job = JOB.search(link)
    if not job:
        return "unavailable: not a GitHub Actions job"
    try:
        result = gh("api", f"repos/{repo}/actions/jobs/{job[1]}/logs", "--allow-escape-sequences", cwd=None)
    except (OSError, subprocess.SubprocessError) as error:
        return f"unavailable: {error}"
    if result.returncode:
        return "unavailable: " + next(iter(result.stderr.strip().splitlines()), f"gh exit {result.returncode}")
    return log_excerpt(result.stdout) or "unavailable: the log is empty"


def log_excerpt(text: str) -> str:
    """At most `LOG_LINES` lines ending at the first `##[error]` (the last lines when there is none), without colour
    codes or timestamps, cut to the last `LOG_BYTES`: a job log ends in cleanup, so its tail rarely names the failure."""
    lines = [STAMP.sub("", ANSI.sub("", line)) for line in text.splitlines()]
    end = next((index + 1 for index, line in enumerate(lines) if line.startswith("##[error]")), len(lines))
    excerpt = "\n".join(lines[max(0, end - LOG_LINES) : end]).strip()
    return excerpt.encode()[-LOG_BYTES:].decode(errors="ignore")


def review_threads(repo: str, pr: int, start_run: bool = False, expected_thread_ids: list[str] | None = None) -> dict:
    """Every page of the PR's review threads, merged and flat, with the counts over the whole set (at most `MAX_PAGES`;
    `pageInfo.hasNextPage` says more were left). With `start_run` (the close's action read) a resolve run starts here
    (`runs.jsonl`): `run` is its id, which `pr_thread` ends, and with no unresolved current thread it ends at once."""
    from crew.core.review.review_records import append_run, ledger_target

    merged, more, cursor = thread_pages(repo, pr)
    found = {"pageInfo": {"hasNextPage": more, "endCursor": cursor}, "threads": merged, **tally(merged)}
    current = current_ids(merged)
    if expected_thread_ids is not None and current != sorted(expected_thread_ids):
        raise ToolError(
            "refused", "the unresolved thread snapshot changed; nothing was edited or posted", "threads", f"resolve {repo}#{pr}'s comments again to plan anew"
        )
    if not start_run:
        return found
    run = f"resolve {repo}#{pr}@{utc_stamp()}-{secrets.token_hex(3)}"  # two reads in one second stay two runs
    steps = current
    append_run(run, "start", kind="resolve", target=ledger_target(None, repo, pr))
    if steps:
        append_run(run, "steps", steps=steps)
    else:
        append_run(run, "end", outcome="no unresolved threads")
    return {"run": run, **found}


def thread_pages(repo: str, pr: int) -> tuple[list[dict], bool, str | None]:
    """`(threads, more were left, the last cursor)` over at most `MAX_PAGES` pages; no run is recorded."""
    from crew.core.review.review_pr_plan import default_query, query_command, repository

    owner, name = repository(repo)
    command, cursor = query_command(default_query(), owner, name, pr, None)[1:], None
    merged: list[dict] = []
    more, pages = True, 0
    while more and pages < MAX_PAGES:
        try:
            page = one_page(command, cursor)
        except ReadError as error:
            raise ToolError("gh", str(error), "pr threads", "check `gh auth status` and the repo") from error
        merged.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        more, pages = bool(info.get("hasNextPage")), pages + 1
        cursor = info.get("endCursor") or cursor
    return merged, more, cursor


def head_files(repo: str, pr: int, out: Path) -> dict:
    """Every changed file at the PR's head SHA under `out/files`: the head, the changed paths, the head again (a push
    in between refuses), then one GraphQL call per 100 paths; the index `review_head` writes, with `out`."""
    from crew.core.review.review_head import changed_paths, fetch_head, pr_head

    try:
        found = pr_head(repo, pr)
        paths = changed_paths(repo, pr)
        if pr_head(repo, pr)["sha"] != found["sha"]:
            raise ToolError("gh", "the PR moved while its paths were read", "pr head", "read it again")
        return {**fetch_head(found["head_repo"], found["sha"], paths, out), "out": str(out.resolve())}
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise ToolError("gh", str(error), "pr head", gh_hint(str(error))) from error
