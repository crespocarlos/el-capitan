#!/usr/bin/env python3
"""Hermetic checks for `crew-tool.py pr-read` (fields, absence, failure) and `crew-pr-actions.py` (threads, the
mutation guard).

Every case runs the real CLI (in this process) with a stub `gh` first on PATH, so the tool's own
behavior towards the outside world is what is measured. A mutation only plans without `--execute`
and never calls gh; with it, gh is called once with the argv the plan printed. The read contract: the fields come
back in the order asked, a field gh did not return is null, and a failed call is the `gh` error carrying gh's message.

The fetch cases cover the flat thread shape, because the raw GraphQL envelope made every caller
know `data.repository.pullRequest.reviewThreads` and a caller that guessed wrong got
`Cannot iterate over null`. Counts are taken over the merged set, and a failed fetch prints no JSON
at all, so "no threads" and "could not read" stay distinguishable.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cli_runner import run as cli

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"

VIEW = {"number": 42, "title": "Wrap the reads", "headRefName": "refactor/gh-reads",
        "files": [{"path": "b.py"}, {"path": "a.py"}]}

THREAD = {"id": "T_1", "isResolved": False, "isOutdated": False,
          "comments": {"nodes": [{"databaseId": 9, "body": "why?"}]}}


def stub_gh(directory, body, code=0, stderr=""):
    """A `gh` that records its argv and prints `body`; `code` and `stderr` simulate a failure."""
    return stub_pages(directory, {"": (body, code, stderr)})


def stub_pages(directory, pages):
    """A `gh` whose answer depends on the `cursor=` it was handed, so pagination is observable.

    `pages` maps a cursor to `(body, code, stderr)`; the empty-string key answers a call that asked
    for no cursor. A cursor the map does not hold exits 1, which is how a wrong argv surfaces.
    """
    log = directory / "gh.calls"
    config = directory / "gh.pages.json"
    config.write_text(json.dumps(pages))
    script = directory / "gh"
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{log}"\n'
        f'pwd -P >> "{directory / "gh.cwd"}"\n'
        f'{sys.executable} "{directory / "gh_stub.py"}" "$@"\n'
    )
    (directory / "gh_stub.py").write_text(
        "import json, sys\n"
        f"pages = json.loads(open({str(config)!r}).read())\n"
        "cursor = ''\n"
        "for index, item in enumerate(sys.argv[1:]):\n"
        "    if item.startswith('cursor='):\n"
        "        cursor = item.split('=', 1)[1]\n"
        "answer = pages.get(cursor)\n"
        "if answer is None:\n"
        "    print(f'gh stub: no page for cursor {cursor!r}', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "body, code, stderr = answer\n"
        "sys.stderr.write(stderr + ('\\n' if stderr else ''))\n"
        "sys.stdout.write(body)\n"
        "sys.exit(code)\n"
    )
    script.chmod(0o755)
    return log


def run(arguments, bindir, home):
    """The CLI in this process; the stub `gh` it calls is first on PATH."""
    return cli(TOOL, *arguments, env={"PATH": f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}", "HOME": str(home)})


def check(name, condition, detail=""):
    assert condition, f"{name}: {detail}"


def envelope(nodes, has_next=False, cursor=None, extra=None):
    """gh's real GraphQL answer, nested where the callers used to have to know the path."""
    page = {"reviewThreads": {"pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                              "nodes": nodes}}
    return json.dumps({**(extra or {}), "data": {"repository": {"pullRequest": page}}})


class Sandbox:
    """A scratch HOME with a stub `gh`; each case installs the body it needs."""

    def __init__(self, path: Path):
        self.path = path
        self.bindir = self.path / "bin"
        self.bindir.mkdir()
        asset = self.path / ".agent" / "bin" / "pr-review-threads.graphql"
        asset.parent.mkdir(parents=True)
        asset.write_text((ROOT / "src" / "crew" / "core" / "review" /
                          "pr-review-threads.graphql").read_text())

    def stub(self, body, code=0, stderr=""):
        log = self.bindir / "gh.calls"
        if log.exists():
            log.unlink()
        self.log = stub_gh(self.bindir, body, code, stderr)
        return self

    def stub_pages(self, pages):
        log = self.bindir / "gh.calls"
        if log.exists():
            log.unlink()
        self.log = stub_pages(self.bindir, pages)
        return self

    def run(self, *arguments):
        return run(arguments, self.bindir, self.path)

    def read(self, *arguments):
        """`crew-tool.py pr-read ... --json` against the stub gh."""
        return cli(TOOL.with_name("crew_tool.py"), "pr-read", "--kind", *arguments, "--json",
                   env={"PATH": f"{self.bindir}{os.pathsep}{os.environ.get('PATH', '')}", "HOME": str(self.path)})

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


def test_fields(box):
    """Three fields, in the order asked, in one call — the resolver's one-call saving."""
    box.stub(json.dumps(VIEW))
    result = box.read("view", "--pr", "42", "--repo", "owner/repo", "--fields", "branch,title,files")
    record = json.loads(result.stdout)["data"]["record"]
    check("view --fields answers the fields in the order asked", list(record)[:2] == ["branch", "title"] and record["branch"] == "refactor/gh-reads", record)
    called = box.calls()[0]
    check("branch is asked for as headRefName", "headRefName" in called, called)
    check("the repo and PR reach gh", "--repo owner/repo" in called and " 42" in called, called)
    box.stub(json.dumps({"title": "only a title"}))
    result = box.read("view", "--pr", "42", "--repo", "owner/repo", "--fields", "branch,title")
    check("a missing field is null", json.loads(result.stdout)["data"]["record"] == {"branch": None, "title": "only a title"}, result.stdout)


def test_a_checkout_read_runs_in_root_never_the_process_cwd(box, tmp_path, monkeypatch):
    """A view without repo and pr resolves the branch of `root`: gh runs there, not in the cwd the server started in;
    with no root it refuses rather than read whatever repository the process sits in."""
    box.stub(json.dumps(VIEW))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    refused = box.read("view", "--fields", "branch")
    check("no root is refused, gh never called", refused.returncode == 2 and "pass root" in refused.stdout and not box.calls(), refused.stdout)
    read = box.read("view", "--fields", "branch", "--root", str(ROOT))
    ran_in = (box.bindir / "gh.cwd").read_text().split()
    check("gh ran in the checkout named by root", read.returncode == 0 and ran_in == [str(ROOT.resolve())], (read.stdout, ran_in))


def threads(box, pr="42", *flags):
    return box.read("threads", "--repo", "owner/repo", "--pr", pr, *flags)


def test_threads_merge_every_page(box):
    """The flat shape over every page: pageInfo and threads at the top, the node shape kept, counts over the set."""
    box.stub_pages({
        "": (envelope([THREAD], has_next=True, cursor="PAGE2"), 0, ""),
        "PAGE2": (envelope([{"id": "T_2", "isResolved": True, "isOutdated": False},
                            {"id": "T_3", "isResolved": False, "isOutdated": True}], has_next=False, cursor="PAGE2"), 0, ""),
    })
    payload = json.loads(threads(box).stdout)["data"]["record"]
    check("threads accumulate across pages, each in its node shape", [t["id"] for t in payload["threads"]] == ["T_1", "T_2", "T_3"]
          and payload["threads"][0] == THREAD, payload)
    check("counts are merged, not per page", (payload["resolved"], payload["unresolvedCurrent"], payload["unresolvedOutdated"]) == (1, 1, 1), payload)
    check("the loop ends on hasNextPage false", payload["pageInfo"] == {"hasNextPage": False, "endCursor": "PAGE2"}, payload)
    check("the second request carries the end cursor", "cursor=PAGE2" in box.calls()[1], box.calls())


def test_every_resolver_read_starts_its_own_resolve_run(box, runs_ledger):
    """Each `start_run` threads read starts a run and returns its id; a thread action passing it ends that run, not the
    PR's newest. A read without it (the address round's) starts none, and one with no unresolved thread ends its run."""
    from crew.core.review.review_records import read_runs

    box.stub(envelope([]))
    check("an address round's read starts no run", "run" not in json.loads(threads(box).stdout)["data"]["record"] and not read_runs())
    json.loads(threads(box, "42", "--start-run").stdout)
    check("a resolve that finds no thread ends the run it opened", [r.outcome for r in read_runs()] == ["no unresolved threads"], read_runs())
    runs_ledger.unlink()
    box.stub(envelope([THREAD]))
    first, second = (json.loads(threads(box, "42", "--start-run").stdout)["data"]["record"]["run"] for _ in range(2))
    check("every threads read starts its own resolve run", first != second and len(read_runs()) == 2, read_runs())
    for run in (first, second):
        box.run("pr-thread", "--action", "resolve", "--repo", "owner/repo", "--pr", "42", "--thread-id", "T_1", "--run", run, "--execute")
        check(f"{run} ends on its own run", {r.id for r in read_runs() if r.outcome} == {first} | ({second} if run == second else set()),
              read_runs())
    check("an unresolved thread is a step its resolve completes", {(r.steps, r.completed) for r in read_runs()} == {(("T_1",), ("T_1",))}, read_runs())
    # An Ask reply completes its thread; the run ends only once the last open thread is acted on.
    runs_ledger.unlink()
    box.stub(envelope([THREAD, {**THREAD, "id": "T_2"}]))
    run = json.loads(threads(box, "42", "--start-run").stdout)["data"]["record"]["run"]
    for thread, expected in (("T_1", (("T_1",), "")), ("T_2", (("T_1", "T_2"), "done"))):
        box.run("pr-thread", "--action", "reply", "--repo", "owner/repo", "--pr", "42", "--thread-id", thread, "--comment-id", "9",
                "--body", "Which one?", "--run", run, "--execute")
        check(f"after {thread}'s reply: {expected}", [(r.completed, r.outcome) for r in read_runs()] == [expected], read_runs())


def test_threads_failure_and_empty(box):
    """A GraphQL error, a missing pullRequest or a gh failure is an error carrying its text; no threads is a real []."""
    for body, code, stderr, says in ((json.dumps({"errors": [{"message": "Could not resolve to a PullRequest"}]}), 0, "", "Could not resolve"),
                                     (json.dumps({"data": {"repository": {"pullRequest": None}}}), 0, "", "reviewThreads"),
                                     ("{}", 1, "HTTP 401: Bad credentials", "Bad credentials")):
        box.stub(body, code=code, stderr=stderr)
        result = threads(box, "404")
        error = json.loads(result.stdout)["error"]
        check(f"a failure names {says}", result.returncode != 0 and error["code"] == "gh" and says in error["message"], error)
    box.stub("{}", code=1, stderr="HTTP 404: Not Found (https://api.github.com)")
    result = box.read("view", "--pr", "999", "--repo", "owner/repo", "--fields", "title")
    error = json.loads(result.stdout)["error"]
    check("a failing view is loud too", result.returncode != 0 and error["code"] == "gh" and "HTTP 404" in error["message"], error)
    box.stub(envelope([], has_next=False, cursor=None))
    payload = json.loads(threads(box).stdout)["data"]["record"]
    check("an empty PR is threads [] with zero counts", payload["threads"] == [] and payload["resolved"] == 0, payload)


ON_THREAD = ("pr-thread", "--repo", "owner/repo", "--pr", "7", "--thread-id", "T_1", "--json")


def test_writes(box):
    """`pr-thread` plans without `execute` and calls gh only with it, after the owner's go."""
    box.stub('{"data": {"stub": true}}')
    planned = json.loads(box.run(*ON_THREAD, "--action", "reply", "--comment-id", "123", "--body", "Fixed.").stdout)["data"]
    check("a reply without execute plans the exact gh call and makes none",
          not box.calls() and planned["executed"] is False and planned["command"][:2] == ["gh", "api"]
          and planned["command"][2].endswith("/comments/123/replies") and "body=Fixed." in planned["command"] and planned["completed"] == [], planned)
    result = box.run(*ON_THREAD, "--action", "resolve", "--execute")
    check("execute calls gh once, resolving the thread, and answers its output",
          result.returncode == 0 and len(box.calls()) == 1 and "resolveReviewThread" in box.calls()[0]
          and "threadId=T_1" in box.calls()[0] and "stub" in result.stdout, (box.calls(), result.stdout))
    check("a resolve completes its thread's progress step", json.loads(result.stdout)["data"]["completed"] == ["T_1"], result.stdout)
    replied = box.run(*ON_THREAD, "--action", "reply", "--comment-id", "123", "--body", "Fixed.", "--execute")
    check("a reply completes its thread: an Ask or Decide thread is never resolved", json.loads(replied.stdout)["data"]["completed"] == ["T_1"],
          replied.stdout)
    refused = box.run("pr-thread", "--action", "resolve", "--repo", "nope", "--pr", "7", "--thread-id", "T_1", "--execute")
    check("a repo without a slash is refused before any call", refused.returncode == 2 and len(box.calls()) == 2)


def test_related_prs(box):
    """Related history is path-scoped, bounded, and returns labels as evidence."""
    records = [
        {
            "number": 17,
            "title": "fix: repair replay",
            "url": "https://github.com/owner/repo/pull/17",
            "state": "MERGED",
            "isDraft": False,
            "updatedAt": "2026-11-30T12:00:00Z",
            "labels": [{"name": "Team:nightshift"}],
            "files": [{"path": "src/replay.py"}],
            "changedFiles": 1,
        },
        {
            "number": 18,
            "title": "docs: update guide",
            "url": "https://github.com/owner/repo/pull/18",
            "state": "OPEN",
            "isDraft": True,
            "updatedAt": "2026-11-29T12:00:00Z",
            "labels": [],
            "files": [{"path": "docs/guide.md"}],
            "changedFiles": 1,
        },
        {
            "number": 19,
            "title": "test: unrelated change",
            "url": "https://github.com/owner/repo/pull/19",
            "state": "MERGED",
            "isDraft": False,
            "updatedAt": "2026-11-28T12:00:00Z",
            "labels": [],
            "files": [{"path": "src/other.py"}],
            "changedFiles": 1,
        },
    ]
    box.stub(json.dumps(records))
    result = box.read("related", "--repo", "owner/repo", "--paths", "src/replay.py", "docs/guide.md")
    payload = json.loads(result.stdout)["data"]["record"]
    check(
        "only PRs sharing changed paths are returned with their labels",
        [item["number"] for item in payload["pullRequests"]] == [17, 18]
        and payload["pullRequests"][0]["labels"] == ["Team:nightshift"]
        and payload["pullRequests"][0]["overlap"] == ["src/replay.py"],
        payload,
    )
    called = box.calls()[0]
    check(
        "the history query is explicitly scoped and bounded",
        "--repo owner/repo" in called and "--state all" in called and "--limit 30" in called,
        called,
    )


    # Large inputs and results report truncation instead of implying complete history.
    records = [
        {
            "number": number,
            "title": f"fix: change {number}",
            "url": f"https://github.com/owner/repo/pull/{number}",
            "state": "MERGED",
            "isDraft": False,
            "updatedAt": "2026-11-30T12:00:00Z",
            "labels": [{"name": "Bug"}],
            "files": [{"path": "src/000"}],
            "changedFiles": 1,
        }
        for number in range(9)
    ]
    box.stub(json.dumps(records))
    paths = [f"src/{index:03}" for index in range(101)]
    result = box.read("related", "--repo", "owner/repo", "--paths", *paths)
    payload = json.loads(result.stdout)["data"]["record"]
    check(
        "matches and requested paths are capped with explicit truncation",
        len(payload["pullRequests"]) == 8
        and payload["totalMatches"] == 9
        and payload["pathsConsidered"] == 100
        and payload["pathsOmitted"] == 1
        and payload["truncated"] is True,
        payload,
    )


def test_related_prs_marks_scan_and_file_list_truncation(box):
    """The scan bound and a known partial file list both make the result incomplete."""
    records = [
        {
            "number": number,
            "title": f"fix: change {number}",
            "url": f"https://github.com/owner/repo/pull/{number}",
            "state": "MERGED",
            "isDraft": False,
            "updatedAt": "2026-11-30T12:00:00Z",
            "labels": [],
            "files": [{"path": "src/match.py" if number == 0 else f"src/{number}.py"}],
            "changedFiles": 1,
        }
        for number in range(30)
    ]
    box.stub(json.dumps(records))
    result = box.read("related", "--repo", "owner/repo", "--paths", "src/match.py")
    payload = json.loads(result.stdout)["data"]["record"]
    check(
        "exact scan limit is truncated without relying on result or path caps",
        payload["scanned"] == 30 and payload["totalMatches"] == 1 and payload["truncated"] is True,
        payload,
    )

    partial = {
        "number": 17,
        "title": "fix: repair replay",
        "url": "https://github.com/owner/repo/pull/17",
        "state": "MERGED",
        "isDraft": False,
        "updatedAt": "2026-11-30T12:00:00Z",
        "labels": [],
        "files": [{"path": "src/match.py"}],
        "changedFiles": 2,
    }
    box.stub(json.dumps([partial]))
    result = box.read("related", "--repo", "owner/repo", "--paths", "src/match.py")
    payload = json.loads(result.stdout)["data"]["record"]
    check("a file count larger than the returned paths is truncated", payload["scanned"] == 1 and payload["truncated"] is True, payload)


FAILED_JOB = "https://github.com/owner/repo/actions/runs/1/job/{}"
STAMPED = "2026-12-23T13:00:00.0000000Z "


def fake_gh(checks, code=0, stderr="", logs=None):
    """A `gh` for `pr_checks`: `pr checks` answers with `checks`, `api .../jobs/<id>/logs` with `logs[id]`, a
    `(body, code, stderr)`."""
    def gh(*argv, cwd=None, timeout=None) -> subprocess.CompletedProcess:
        if argv[0] == "pr":
            return subprocess.CompletedProcess(argv, code, json.dumps(checks), stderr)
        body, exit_code, error = (logs or {})[argv[1].split("/")[-2]]
        return subprocess.CompletedProcess(argv, exit_code, body, error)
    return gh


def failed(job, link=None):
    return {"name": f"check {job}", "workflow": "validate", "state": "FAILURE", "bucket": "fail", "link": link or FAILED_JOB.format(job)}


@pytest.mark.parametrize(
    ("link", "log", "expected"),
    [
        (None, ("".join(f"{STAMPED}\x1b[31mline {n}\x1b[0m\n" for n in range(3)) + f"{STAMPED}##[error]exit 1\n{STAMPED}cleanup\n", 0, ""),
         "line 0\nline 1\nline 2\n##[error]exit 1"),
        (None, ("".join(f"line {n}\n" for n in range(151)), 0, ""), "\n".join(f"line {n}" for n in range(1, 151))),
        ("https://ci.example.com/build/3", None, "unavailable: not a GitHub Actions job"),
        (None, ("", 1, "HTTP 410: Gone\nmore"), "unavailable: HTTP 410: Gone"),
    ],
    ids=["ends at the first error", "keeps the tail without one", "not an Actions job", "log fetch fails"],
)
def test_a_failed_check_carries_its_log_excerpt(monkeypatch, link, log, expected):
    """The excerpt names the failure: a job log ends in cleanup, so it stops at the first error, stripped of colour
    and timestamps; a log that cannot be read says why instead of failing the read."""
    from crew.core.review import review_pr_reads

    monkeypatch.setattr(review_pr_reads, "gh", fake_gh([failed(7, link)], code=1, logs={"7": log}))
    record = review_pr_reads.pr_read("checks", repo="owner/repo", pr=4).record
    assert record["failing"] == 1 and record["checks"][0]["log"] == expected


def test_checks_reads_pending_and_empty_prs_caps_logs_and_fails_loudly(monkeypatch):
    """Pending (exit 8) still reads; no checks is []; excerpts stop at the read's total; any other gh failure raises."""
    from crew.core.review import review_pr_reads
    from crew.lib.cli import ToolError

    passing = {"name": "lint", "workflow": "validate", "state": "PENDING", "bucket": "pending", "link": FAILED_JOB.format(1)}
    monkeypatch.setattr(review_pr_reads, "gh", fake_gh([passing], code=8))
    assert review_pr_reads.pr_read("checks", repo="owner/repo", pr=4).record == {"checks": [passing], "failing": 0}
    monkeypatch.setattr(review_pr_reads, "gh", fake_gh([], code=1, stderr="no checks reported on the 'feature' branch"))
    assert review_pr_reads.pr_read("checks", repo="owner/repo", pr=4).record == {"checks": [], "failing": 0}
    big = ("x" * 140 + "\n") * 79 + "##[error]exit 1\n", 0, ""
    monkeypatch.setattr(review_pr_reads, "gh", fake_gh([failed(job) for job in range(4)], code=1, logs={str(job): big for job in range(4)}))
    logs = [entry["log"] for entry in review_pr_reads.pr_read("checks", repo="owner/repo", pr=4).record["checks"]]
    assert sum(len(log.encode()) for log in logs[:3]) <= review_pr_reads.LOGS_TOTAL and logs[3].startswith("omitted")
    monkeypatch.setattr(review_pr_reads, "gh", fake_gh([], code=4, stderr="HTTP 401: Bad credentials"))
    with pytest.raises(ToolError, match="Bad credentials"):
        review_pr_reads.pr_read("checks", repo="owner/repo", pr=4)


def spoken(*speakers, latest=()):
    """A current thread whose comments are by `speakers` (`bot:` marks an app), and `latest` past the first 10."""
    def node(index, who) -> dict:
        return {"id": f"c{index}", "author": {"__typename": "Bot" if who.startswith("bot:") else "User", "login": who.removeprefix("bot:")}}
    return {"id": f"T_{len(speakers)}{''.join(latest)}", "isResolved": False, "isOutdated": False,
            "comments": {"nodes": [node(n, who) for n, who in enumerate(speakers)]},
            "latest": {"nodes": [node(100 + n, who) for n, who in enumerate(latest)]}}


def status_gh(view, threads, checks, checks_code=0):
    """A `gh` for `pr_status`: `pr view` answers `view`, `pr checks` `checks`, the threads query `threads`."""
    def gh(*argv, cwd=None, timeout=None) -> subprocess.CompletedProcess:
        if argv[:2] == ("pr", "view"):
            return subprocess.CompletedProcess(argv, 0, json.dumps(view), "")
        if argv[:2] == ("pr", "checks"):
            return subprocess.CompletedProcess(argv, checks_code, json.dumps(checks), "")
        assert not any(str(item).endswith("/logs") for item in argv), "the status read fetched a job log"
        return subprocess.CompletedProcess(argv, 0, envelope(threads), "")
    return gh


OPEN = {"state": "OPEN", "mergeable": "MERGEABLE", "reviewDecision": "REVIEW_REQUIRED", "headRefOid": "h1", "baseRefName": "main", "author": {"login": "me"}}
PENDING = {"name": "tests", "bucket": "pending", "link": FAILED_JOB.format(2)}


@pytest.mark.parametrize(
    ("view", "threads", "checks", "kept", "expected"),
    [
        ({"state": "MERGED"}, [spoken("rev")], [failed(1)], None, "closed"),
        ({"mergeable": "CONFLICTING"}, [], [], None, "conflicts"),
        ({"mergeable": "UNKNOWN"}, [spoken("rev", "me")], [], None, "nothing"),
        ({}, [spoken("rev")], [], None, "work"),
        ({}, [spoken("rev", "me", "bot:ci")], [], None, "nothing"),
        ({}, [spoken("bot:linter")], [], None, "work"),
        ({}, [spoken(*["rev"] * 10, latest=("me",))], [], None, "nothing"),
        ({}, [], [failed(1)], None, "work"),
        ({}, [], [failed(1)], "h1", "nothing"),
        ({}, [], [failed(1)], "h0", "work"),
        ({"reviewDecision": "CHANGES_REQUESTED"}, [spoken("rev", "me")], [], None, "changes_requested"),
        ({}, [], [PENDING], None, "wait"),
    ],
    ids=["merged", "conflicting", "unknown mergeable", "reviewer spoke last", "bot after the answer", "bot only",
         "answer past the first 10", "unplanned failure", "failure planned at this head", "planned at an older head",
         "changes requested", "only pending"],
)
def test_status_says_whether_the_pr_needs_its_owner(monkeypatch, tmp_path, view, threads, checks, kept, expected):
    """One read answers a scheduled follow-up: a thread waits only while someone else spoke last, and a failing check
    a resolver already saw at this head does not dispatch it again."""
    from crew.core.review import review_pr_reads
    from crew.core.review.review_plan import keep_checks

    monkeypatch.setenv("HOME", str(tmp_path))
    if kept:
        keep_checks("owner/repo", 4, kept, ["check 1"])
    monkeypatch.setattr(review_pr_reads, "gh", status_gh({**OPEN, **view}, threads, checks, checks_code=1 if checks else 0))
    record = review_pr_reads.pr_read("status", repo="owner/repo", pr=4).record
    assert record["next"] == expected, record
    assert record["planned"] is (kept == "h1")


def test_a_failed_status_read_raises_with_ghs_message(monkeypatch):
    from crew.core.review import review_pr_reads
    from crew.lib.cli import ToolError

    def gh(*argv, cwd=None, timeout=None) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(argv, 1, "", "HTTP 401: Bad credentials")

    monkeypatch.setattr(review_pr_reads, "gh", gh)
    with pytest.raises(ToolError, match="Bad credentials"):
        review_pr_reads.pr_read("status", repo="owner/repo", pr=4)


@pytest.mark.parametrize(
    "count_fields",
    [{}],
    ids=["missing"],
)
def test_related_prs_rejects_invalid_changed_file_counts(box, count_fields):
    """Invalid or absent completeness metadata fails instead of implying a complete file list."""
    record = {
        "number": 17,
        "title": "fix: repair replay",
        "url": "https://github.com/owner/repo/pull/17",
        "state": "MERGED",
        "isDraft": False,
        "updatedAt": "2026-11-30T12:00:00Z",
        "labels": [],
        "files": [{"path": "src/match.py"}],
    }
    record.update(count_fields)
    box.stub(json.dumps([record]))
    result = box.read("related", "--repo", "owner/repo", "--paths", "src/match.py")
    error = json.loads(result.stdout)["error"]
    check("invalid changed-file counts fail loudly", result.returncode != 0 and "invalid changed-file count" in error["message"], error)
