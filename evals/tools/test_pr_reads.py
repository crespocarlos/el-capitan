#!/usr/bin/env python3
"""Hermetic checks for `crew-tool.py pr-read` (fields, absence, failure) and `crew-pr-actions.py` (threads, the
mutation guard).

Every case runs the real CLI (in this process) with a stub `gh` first on PATH, so the tool's own
behavior towards the outside world is what is measured. A mutation only plans without `--execute`
and never calls gh; with it, gh is called once with the argv the plan printed. The read contract: the fields come
back in the order asked, a field gh did not return is null, a failed call is the `gh` error carrying gh's message,
and `diff` passes the patch through byte for byte.

The fetch cases cover the flat thread shape, because the raw GraphQL envelope made every caller
know `data.repository.pullRequest.reviewThreads` and a caller that guessed wrong got
`Cannot iterate over null`. Counts are taken over the merged set, and a failed fetch prints no JSON
at all, so "no threads" and "could not read" stay distinguishable.
"""
import json
import os
import sys
from pathlib import Path

import pytest
from cli_runner import run as cli

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_pr_actions.py"

PATCH = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-one\n+two\n"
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


def test_absent_field(box):
    """A field gh did not return is null and the read still succeeds, so a caller can test it."""
    box.stub(json.dumps({"title": "only a title"}))
    result = box.read("view", "--pr", "42", "--fields", "branch,title")
    check("a missing field is null", json.loads(result.stdout)["data"]["record"] == {"branch": None, "title": "only a title"}, result.stdout)


def test_failing_gh(box):
    """A failed call is loud: the gh error code, nonzero exit and gh's own message, never an empty answer."""
    box.stub("{}", code=1, stderr="HTTP 404: Not Found (https://api.github.com)")
    result = box.read("view", "--pr", "999", "--fields", "title")
    error = json.loads(result.stdout)["error"]
    check("a failing gh exits nonzero with its own message", result.returncode != 0 and error["code"] == "gh" and "HTTP 404" in error["message"], error)


def test_diff(box):
    """`diff` carries the patch unchanged."""
    box.stub(PATCH)
    result = box.read("diff", "--pr", "42", "--repo", "owner/repo")
    check("diff is byte-for-byte", json.loads(result.stdout)["data"]["diff"] == PATCH, result.stdout)
    check("diff names the PR", "pr diff 42" in box.calls()[0], box.calls())


def test_other_reads(box):
    """`repo` and `issue` answer the two fields the prompts asked gh for directly."""
    box.stub(json.dumps({"nameWithOwner": "elastic/el-capitan"}))
    result = box.read("repo", "--fields", "nameWithOwner")
    check("repo nameWithOwner", json.loads(result.stdout)["data"]["record"] == {"nameWithOwner": "elastic/el-capitan"}, result.stdout)
    check("repo view asks for the field", "repo view" in box.calls()[0], box.calls())
    box.stub(json.dumps({"title": "A defect", "body": "Steps:\n1. run it"}))
    result = box.read("issue", "--number", "7", "--repo", "owner/repo", "--fields", "title,body")
    record = json.loads(result.stdout)["data"]["record"]
    check("issue answers the title and the body", record == {"title": "A defect", "body": "Steps:\n1. run it"}, result.stdout)


def threads(box, pr="42"):
    return box.read("threads", "--repo", "owner/repo", "--pr", pr)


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


def test_threads_failure_and_empty(box):
    """A GraphQL error, a missing pullRequest or a gh failure is an error carrying its text; no threads is a real []."""
    for body, code, stderr, says in ((json.dumps({"errors": [{"message": "Could not resolve to a PullRequest"}]}), 0, "", "Could not resolve"),
                                     (json.dumps({"data": {"repository": {"pullRequest": None}}}), 0, "", "reviewThreads"),
                                     ("{}", 1, "HTTP 401: Bad credentials", "Bad credentials")):
        box.stub(body, code=code, stderr=stderr)
        error = json.loads(threads(box, "404").stdout)["error"]
        check(f"a failure names {says}", error["code"] == "gh" and says in error["message"], error)
    box.stub(envelope([], has_next=False, cursor=None))
    payload = json.loads(threads(box).stdout)["data"]["record"]
    check("an empty PR is threads [] with zero counts", payload["threads"] == [] and payload["resolved"] == 0, payload)


REPLY = ("reply", "--repo", "owner/repo", "--pr", "7", "--thread-id", "T_1", "--comment-id", "123", "--body", "Fixed.")
RESOLVE = ("resolve", "--repo", "owner/repo", "--pr", "7", "--thread-id", "T_1")


def test_writes(box):
    """A mutation plans without --execute (or with --dry-run) and calls gh only with --execute."""
    box.stub('{"data": {"stub": true}}')
    for extra in ((), ("--dry-run",)):
        result = box.run(*REPLY, *extra)
        planned = json.loads(result.stdout)["planned"]
        check(f"reply {extra or 'without --execute'} plans the exact gh call and makes none",
              result.returncode == 0 and not box.calls() and planned["action"] == "reply"
              and planned["execute"] is False and planned["command"][:2] == ["gh", "api"]
              and planned["command"][2].endswith("/comments/123/replies") and planned["body"] == "Fixed.", planned)
    result = box.run(*RESOLVE, "--execute")
    check("--execute calls gh once, resolving the thread, and prints its output",
          result.returncode == 0 and len(box.calls()) == 1 and "resolveReviewThread" in box.calls()[0]
          and "threadId=T_1" in box.calls()[0] and "stub" in result.stdout, (box.calls(), result.stdout))
    both = box.run(*RESOLVE, "--execute", "--dry-run")
    check("--execute with --dry-run is an invocation error", both.returncode == 2)
    refused = box.run("resolve", "--repo", "nope", "--pr", "7", "--thread-id", "T_1", "--execute")
    check("--repo without a slash is rejected before any call", refused.returncode != 0 and len(box.calls()) == 1)
