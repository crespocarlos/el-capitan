"""PR, related PR history, repository, issue, review-thread and PR-head facts: `crew-tool.py pr-read` (the `crew`
MCP server's `crew_pr_read`), so a read-only agent reads GitHub without a shell.

`pr_read` returns the fields asked for; `threads` is a flat object (`pageInfo`, `threads`, three counts) over every
page; `head` writes the changed files at the head (`review_head`). The gh argv of one read is `lib.github.read_argv`,
which `crew-ls` also runs. A field gh did not return is absent; a failed call raises with gh's stderr.
"""

from __future__ import annotations

import json
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.lib.cli import ToolError, checkout_root
from crew.lib.files import utc_stamp
from crew.lib.github import ALIASES, DEFAULT_FIELDS, field_list, flag, gh, pr_list_argv, read_argv

THREADS_PATH = ("data", "repository", "pullRequest", "reviewThreads")
MAX_PAGES = 20
RELATED_SCAN_LIMIT = 30
RELATED_RESULT_LIMIT = 8
RELATED_PATH_LIMIT = 100
DIFF_CAP = 40_000  # bytes of patch one `diff` read returns
RELATED_FIELDS = ["number", "title", "url", "state", "isDraft", "updatedAt", "labels", "files", "changedFiles"]


class ReadError(RuntimeError):
    """gh answered, but not with the record the call asked for."""


@dataclass
class PrRecord:
    """One gh read: the record's fields (view, repo, issue) or the patch (diff)."""

    kind: str
    record: dict
    diff: str = ""


def pr_read(
    kind: Literal["view", "diff", "repo", "issue", "threads", "head", "related", "file"],
    repo: str = "",
    pr: int = 0,
    number: int = 0,
    fields: str = "",
    out: str = "",
    root: str = "",
    start_run: bool = False,
    expected_thread_ids: list[str] | None = None,
    paths: list[str] | None = None,
    at: Literal["head", "base"] = "head",
    lines: str = "",
) -> PrRecord:
    """A PR, its diff, related PR history, review threads or head files, a repository or an issue, read through gh.

    Args:
        kind: view (a PR), diff (its patch), file (one file at the head or base), related (recent PRs sharing paths),
            threads (every review thread), head (changed files), repo or issue
        repo: OWNER/REPO (default: the repository of `root`; threads and head need it)
        pr: the PR number (default: the PR of the branch checked out in `root`)
        number: the issue number (issue)
        fields: comma-separated gh JSON fields (view, repo, issue); a field gh did not return is absent
        out: head: the directory to write `files/` and `index.json` under (default: a new temporary one)
        root: the checkout a read without `repo`, or a view or diff without `pr`, resolves against
        start_run: threads: start a resolve run in the runs ledger after validating expected_thread_ids
        expected_thread_ids: threads: the snapshot's unresolved current ids; a differing fresh read refuses
        paths: related: changed paths to match against at most 30 recent PRs. diff: only these files or folders;
            without them a large patch is cut between files, and the cut files are named. file: the one file
        at: file: head (default) or base
        lines: file: a range such as 40-120
    """
    if kind == "issue" and not number:
        raise ToolError("usage", "issue needs --number", "arguments", exit=2)
    if kind in ("threads", "head") and not ("/" in repo and pr):
        raise ToolError("usage", f"{kind} needs --repo OWNER/REPO and --pr", "arguments", exit=2)
    if kind == "threads":
        return PrRecord(kind, review_threads(repo, pr, start_run, expected_thread_ids))
    if kind == "head":
        return PrRecord(kind, head_files(repo, pr, Path(out) if out else Path(tempfile.mkdtemp(prefix="crew-pr-head-"))))
    if kind == "related":
        return PrRecord(kind, related_prs(repo, paths or []))
    if kind == "file":
        if not ("/" in repo and pr and len(paths or []) == 1):
            raise ToolError("usage", "file needs repo OWNER/REPO, pr and one path", "arguments", 'paths=["src/a.py"]', 2)
        return PrRecord(kind, file_at(repo, pr, (paths or [""])[0], at, lines))
    names = field_list(fields or DEFAULT_FIELDS.get(kind, ""))
    local = not repo or (kind in ("view", "diff") and not pr)  # gh answers from the checkout it runs in
    if local and not root:
        raise ToolError("usage", f"{kind} without repo or pr reads a checkout", "arguments", "pass root (the checkout)", 2)
    result = gh(*read_argv(kind, repo, pr or None, number, names), cwd=checkout_root(root) if local else None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", f"pr {kind}", "check `gh auth status` and the repo", result.returncode)
    if kind == "diff":
        return PrRecord(kind, {}, narrowed(result.stdout, paths or []))
    try:
        record = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"{kind} returned no JSON ({error})", f"pr {kind}") from error
    return PrRecord(kind, {name: record.get(ALIASES.get(name, name)) for name in names})


def file_at(repo: str, pr: int, path: str, at: str, lines: str) -> dict:
    """`{"<path>@<sha7> lines a-b": text}`, the lines numbered; past `DIFF_CAP` it stops and says where to resume."""
    span = re.fullmatch(r"(\d+)-(\d+)", lines) if lines else None
    if lines and not span:
        raise ToolError("usage", f"lines is not a range: {lines}", "lines", "pass FIRST-LAST, such as 40-120", 2)
    field = "headRefOid" if at == "head" else "baseRefOid"
    found = gh("pr", "view", str(pr), "--repo", repo, "--json", field, "--jq", f".{field}", cwd=None)
    sha = found.stdout.strip()
    text = gh("api", "-H", "Accept: application/vnd.github.raw+json", f"repos/{repo}/contents/{path}?ref={sha}", cwd=None) if sha else found
    if text.returncode:
        raise ToolError("gh", text.stderr.strip() or f"gh exit {text.returncode}", "pr file", f"check that {path} exists at the {at}", text.returncode)
    rows = text.stdout.splitlines()
    first, last = (max(int(span[1]), 1), min(int(span[2]), len(rows))) if span else (1, len(rows))
    shown, room = [], DIFF_CAP
    for number in range(first, last + 1):
        row = f"{number}: {rows[number - 1]}"
        room -= len(row.encode()) + 1
        if room < 0 and shown:
            shown.append(f"[cut at the {DIFF_CAP}-byte cap; read on with lines={number}-{last}]")
            break
        shown.append(row)
    return {f"{path}@{sha[:7]} lines {first}-{last} of {len(rows)}": "\n".join(shown) + "\n"}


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
        raise ToolError("usage", "related needs --repo OWNER/REPO", "repo", exit=2)
    requested = sorted({path.strip() for path in paths if isinstance(path, str) and path.strip()})
    if not requested:
        raise ToolError("usage", "related needs at least one changed path", "paths", exit=2)
    selected = requested[:RELATED_PATH_LIMIT]
    result = gh(*pr_list_argv(repo, RELATED_SCAN_LIMIT, RELATED_FIELDS), cwd=None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", "pr related", "check `gh auth status` and the repo", result.returncode)
    try:
        records = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"pr list returned no JSON ({error})", "pr related") from error
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ToolError("gh", "pr list returned an unexpected record shape", "pr related")

    matches = []
    incomplete_files = False
    wanted = set(selected)
    for record in records:
        files = record.get("files")
        labels = record.get("labels")
        if not isinstance(files, list) or not isinstance(labels, list):
            raise ToolError("gh", "pr list omitted files or labels", "pr related")
        file_paths = []
        for item in files:
            path = item.get("path") if isinstance(item, dict) else item if isinstance(item, str) else None
            if not isinstance(path, str):
                raise ToolError("gh", "pr list returned an invalid file path", "pr related")
            file_paths.append(path)
        changed_files = record.get("changedFiles")
        if not isinstance(changed_files, int) or isinstance(changed_files, bool) or changed_files < len(files):
            raise ToolError("gh", "pr list returned an invalid changed-file count", "pr related")
        if changed_files > len(files):
            incomplete_files = True
        overlap = sorted(wanted.intersection(file_paths))
        if not overlap:
            continue
        if any(not isinstance(label, dict) or not isinstance(label.get("name"), str) for label in labels):
            raise ToolError("gh", "pr list returned an invalid label", "pr related")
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
    except (RuntimeError, ValueError, OSError) as error:
        raise ToolError("gh", str(error), "pr head", "check `gh auth status` and the repo") from error
