#!/usr/bin/env python3
"""Hermetic checks for `src/crew/lib/git.py` and `src/crew/lib/github.py`: the failures a caller must not misread.

Each helper is exercised against a throwaway repository, so a caller's real state is never touched:
a bare `origin` and `upstream` on disk stand in for the network, and `gh` is replaced by a stub, so
no request leaves the machine. The three cases a network helper must survive are checked by
name — gh failing while git answers, both failing with an error naming both, and gh answering with
no network git call made — because a gh-first helper that quietly dropped its git fallback would
still pass a test that only looked at the happy path.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT =Path(__file__).resolve().parents[2]
GIT_MODULE = ROOT / "src" / "crew" / "lib" / "git.py"
GITHUB_MODULE = ROOT / "src" / "crew" / "lib" / "github.py"

GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.invalid"}


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def load_module(path: Path = GIT_MODULE):
    """The library imported by path, so the stub can be installed on the module it calls."""
    spec = importlib.util.spec_from_file_location(f"crew_{path.stem}_lib", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(cwd: Path, *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *arguments], cwd=str(cwd), text=True,
                          capture_output=True, env={**GIT_ENV, "PATH": "/usr/bin:/bin:/usr/local/bin"})


def make_repo(base: Path) -> tuple[Path, Path, Path]:
    """A repository with a commit, plus bare `origin` and `upstream` remotes holding it."""
    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    # no detached gc or maintenance writes `.git` while a test copies the repository
    git(repo, "config", "gc.auto", "0")
    git(repo, "config", "maintenance.auto", "false")
    (repo / "tracked.txt").write_text("one\n")
    git(repo, "add", "tracked.txt")
    git(repo, "commit", "-qm", "first")
    origin = base / "origin.git"
    upstream = base / "upstream.git"
    for bare in (origin, upstream):
        bare.mkdir()
        git(bare, "init", "-q", "--bare", "-b", "main")
        git(repo, "push", "-q", str(bare), "main")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "remote", "add", "upstream", str(upstream))
    for remote in ("origin", "upstream"):
        git(repo, "fetch", "-q", remote)
        git(repo, "remote", "set-head", remote, "main")
    return repo, origin, upstream


class GhStub:
    """Answers chosen `gh api` calls and records them; anything else fails like a blocked network."""

    def __init__(self) -> None:
        self.answers: dict[str, str] = {}
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *arguments: str, cwd: Path | None, timeout: float = 20) -> subprocess.CompletedProcess:
        self.calls.append(arguments)
        joined = " ".join(arguments)
        for fragment, answer in self.answers.items():
            if fragment in joined:
                return subprocess.CompletedProcess(["gh", *arguments], 0, f"{answer}\n", "")
        return subprocess.CompletedProcess(["gh", *arguments], 1, "",
                                           'Get "https://api.github.com": Forbidden\n')

    def reset(self) -> None:
        self.calls.clear()
        self.answers.clear()


class GitRecorder:
    """Wraps `run_git` so a test can prove which git commands a helper issued."""

    def __init__(self, module) -> None:
        self.module = module
        self.original = module.run_git
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, root, arguments, check=True, timeout=None):
        self.calls.append(tuple(arguments))
        return self.original(root, arguments, check=check, timeout=timeout)

    def __enter__(self) -> GitRecorder:
        self.module.run_git = self
        return self

    def __exit__(self, *_exc) -> None:
        self.module.run_git = self.original

    def network_calls(self) -> list[tuple[str, ...]]:
        """Only the calls that reach a remote: ls-remote, fetch, and the `remote show` query."""
        return [call for call in self.calls
                if call[:1] in {("ls-remote",), ("fetch",)} or call[:2] == ("remote", "show")]


def expect_error(name: str, call, fragment: str = "") -> None:
    """Assert the call raises GitError whose text carries `fragment`."""
    try:
        result = call()
    except TypeError as error:  # a helper imported from a stale module shape
        check(name, False, f"TypeError: {error}")
        return
    except Exception as error:
        module_error = type(error).__name__
        check(name, module_error == "GitError", f"raised {module_error}: {error}")
        if module_error == "GitError" and fragment:
            check(f"{name} names {fragment}", fragment in str(error), str(error))
        return
    check(name, False, f"returned {result!r} instead of raising")


def failing_diff(module, repo: Path, base: Path) -> list[str]:
    """Run `conflicted_paths` against a repository whose index is unreadable.

    A failing `git diff` inside an otherwise valid checkout is the case the helper's docstring
    names: reporting "no conflicts" there would let a caller treat conflict markers as resolved.
    """
    broken = Path(tempfile.mkdtemp(dir=str(base))) / "bad-index"
    shutil.copytree(repo, broken)
    index = broken / ".git" / "index"
    index.write_text("not an index\n")
    return module.conflicted_paths(broken)


def broken_copy(repo: Path, base: Path) -> Path:
    """A copy whose remotes point nowhere and whose `origin/HEAD` symref is gone.

    Both-failure cases need the local symref absent, or `default_branch` answers from a local
    branch name and never reaches either network path.
    """
    copy = Path(tempfile.mkdtemp(dir=str(base))) / "broken-copy"
    shutil.copytree(repo, copy)
    for remote in ("origin", "upstream"):
        git(copy, "remote", "set-head", remote, "-d")
        git(copy, "remote", "set-url", remote, str(base / "missing.git"))
    return copy


def default_branch_cases(module, stub: GhStub, repo: Path, base: Path) -> None:
    """default_branch: gh wins when it answers, git answers when gh cannot, both named when neither."""
    stub.reset()
    stub.answers["api repos/"] = "main"
    with GitRecorder(module) as recorder:
        check("default_branch prefers gh", module.default_branch(repo, "origin") == "main")
        check("gh-first issues no network git call", recorder.network_calls() == [],
              recorder.network_calls())

    stub.reset()
    with GitRecorder(module) as recorder:
        check("default_branch falls back to git when gh fails",
              module.default_branch(repo, "origin") == "main", recorder.network_calls())
        check("the fallback still consulted gh first",
              any("api" in call for call in stub.calls), stub.calls)

    stub.reset()
    expect_error("default_branch names both failures",
                 lambda: module.default_branch(broken_copy(repo, base), "origin"), "gh:")
    try:
        module.default_branch(broken_copy(repo, base), "origin")
    except module.GitError as error:
        check("the both-fail message carries the git error too", "git:" in str(error), str(error))


def ahead_on_origin(repo: Path, base: Path) -> str:
    """Push one commit to the bare origin, so the local tracking ref is behind it (each call clones afresh)."""
    ahead = Path(tempfile.mkdtemp(dir=str(base))) / "ahead"
    git(base, "clone", "-q", str(base / "origin.git"), str(ahead))
    (ahead / "tracked.txt").write_text(f"{ahead.parent.name}\n")
    git(ahead, "commit", "-qam", "ahead")
    git(ahead, "push", "-q", "origin", "main")
    return git(ahead, "rev-parse", "HEAD").stdout.strip()


def fetch_remote_cases(module, stub: GhStub, repo: Path, base: Path) -> None:
    """fetch_remote: git transports when gh cannot, and skips transport when gh proves the tip."""
    current = module.rev_parse(repo, "refs/remotes/origin/main")
    stub.reset()
    stub.answers["/git/ref/heads/main"] = current
    with GitRecorder(module) as recorder:
        check("fetch_remote returns gh's tip", module.fetch_remote(repo, "origin", "main") == current)
        check("fetch_remote skips the fetch when gh reports the local tip",
              not any(call[:1] == ("fetch",) for call in recorder.calls), recorder.calls)

    tip = ahead_on_origin(repo, base)
    stub.reset()
    with GitRecorder(module) as recorder:
        module.fetch_remote(repo, "origin", "main")
        check("fetch_remote falls back to git fetch",
              any(call[:1] == ("fetch",) for call in recorder.calls), recorder.calls)
        check("fetch_remote updated the tracking ref",
              module.rev_parse(repo, "refs/remotes/origin/main") == tip,
              module.rev_parse(repo, "refs/remotes/origin/main"))

    stub.reset()
    expect_error("fetch_remote names both failures",
                 lambda: module.fetch_remote(broken_copy(repo, base), "origin", "main"), "gh:")


def test_local_reads(tmp: Path) -> None:
    """A local read git cannot answer raises; none of them reads as "no conflicts", "no remote" or False."""
    repo, _origin, _upstream = make_repo(tmp)
    outside = tmp / "outside"
    outside.mkdir()
    module = load_module()
    expect_error("a failing diff inside a valid repo raises", lambda: failing_diff(module, repo, tmp))
    check("remote_url returns None for an absent remote", module.remote_url(repo, "nowhere") is None)
    expect_error("remote_url raises outside a repository", lambda: module.remote_url(outside, "origin"))
    sha = module.rev_parse(repo, "HEAD")
    (repo / "tracked.txt").write_text("two\n")
    git(repo, "commit", "-qam", "second")
    check("is_ancestor sees the parent as an ancestor", module.is_ancestor(repo, sha, "HEAD") is True)
    check("is_ancestor refuses the reverse direction", module.is_ancestor(repo, "HEAD", sha) is False)
    expect_error("is_ancestor with an unknown sha raises", lambda: module.is_ancestor(repo, "0" * 40, "HEAD"))
    git(repo, "checkout", "-q", "--detach", sha)
    expect_error("current_branch on a detached HEAD raises", lambda: module.current_branch(repo), "detached")


def test_a_hung_git_call_fails_naming_the_command(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A git that never answers (it blocks opening a pipe nobody writes) is a `git` ToolError naming the command, and
    still the SubprocessError the gh-then-git fallbacks catch; `output` passes it through, never as "git unavailable"."""
    from crew.lib.cli import ToolError
    from crew.lib.git import GitError, output, run_git

    pipe, fake = tmp / "never", tmp / "bin" / "git"
    os.mkfifo(pipe)
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\nexec cat '{pipe}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    with pytest.raises(subprocess.SubprocessError) as hung:
        run_git(tmp, ["status"], timeout=0.2)
    assert isinstance(hung.value, ToolError) and hung.value.code == "git" and f"git -C {tmp} status" in str(hung.value), hung.value
    with pytest.raises(ToolError) as read:
        output(tmp, ["log"], timeout=0.2)
    assert read.value.code == "git" and f"git -C {tmp} log did not finish" in str(read.value), read.value
    assert isinstance(read.value, GitError), "a fail-soft `except GitError` path still catches a timeout"


@pytest.fixture(scope="module")
def network(tmp_path_factory: pytest.TempPathFactory) -> tuple:
    """One repository with its remotes and one gh stub, shared by the network groups below; each group
    resets the stub and makes the remote state it needs, so they pass in any order or alone."""
    base = tmp_path_factory.mktemp("git-lib")
    module, stub = load_module(GITHUB_MODULE), GhStub()
    module.gh = stub
    repo, _origin, _upstream = make_repo(base)
    # The remotes are local bare repositories, which name no owner/repo; the network helpers
    # are asked as if they were on GitHub.
    module.slug_from_url = lambda url: "acme/widgets" if url else None
    return module, stub, repo, base


@pytest.mark.parametrize("group", [default_branch_cases, fetch_remote_cases], ids=["default_branch", "fetch_remote"])
def test_network_helpers_fall_back_from_gh_to_git(group, network: tuple) -> None:
    group(*network)
