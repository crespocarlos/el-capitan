"""The crew MCP servers: the stale-code warning (`crew.tools.crew_mcp.stale_warning`) on the served answer, and the
served catalog a client reads before a call."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from crew.harness.install import harness_install
from crew.harness.targets import adapters
from crew.tools import crew_mcp

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def git(root: Path, *arguments: str) -> str:
    return subprocess.run([*GIT, *arguments], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def test_each_server_tells_a_client_which_of_its_tools_to_call_and_names_only_tools_it_serves() -> None:
    """A client that lists servers (Codex shows only this text) reads these instructions to decide whether to look inside, so
    a tool renamed or moved to the other server must not leave a stale name here."""
    import re

    for name in crew_mcp.SERVERS:
        text = crew_mcp.instructions(name)
        served = {"crew_" + verb.replace("-", "_") for verb in crew_mcp.SERVERS[name]}
        assert text.strip(), name
        assert set(re.findall(r"crew_[a-z_]+", text)) <= served, (name, set(re.findall(r"crew_[a-z_]+", text)) - served)


@pytest.fixture
def checkout(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp / "checkout"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
    monkeypatch.setenv("HOME", str(tmp / "home"))
    return root


def record(root: Path | str | None, revision: str) -> None:
    manifest = Path.home() / ".agent" / "install-manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    venv = {"revision": revision} | ({"checkout": str(root)} if root else {})
    manifest.write_text(json.dumps({"venv": venv}), encoding="utf-8")


@pytest.mark.parametrize("case", ["match", "moved head", "no manifest or missing path"])
def test_stale_warning(case: str, checkout: Path) -> None:
    if case == "no manifest or missing path":
        assert crew_mcp.stale_warning() == ""
        record(None, "abc")
        assert crew_mcp.stale_warning() == ""
        record(checkout / "gone", "abc")
        assert crew_mcp.stale_warning() == ""
        return
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    if case == "moved head":
        git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    assert crew_mcp.stale_warning() == (f"stale: run bash {checkout}/install.sh" if case == "moved head" else "")


def test_served_answer_carries_the_warning(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")

    class Child:
        pid = 0

        def communicate(self, request: str | None = None, timeout: float | None = None) -> tuple[str, str]:
            return json.dumps({"ok": True, "data": {"answer": "fine"}}), ""

    stub = SimpleNamespace(Popen=lambda *args, **kwargs: Child(), TimeoutExpired=subprocess.TimeoutExpired)
    monkeypatch.setattr(crew_mcp, "subprocess", stub)
    answer = crew_mcp.tool("repo-facts")()
    assert answer.startswith("answer: fine") and answer.endswith(f"stale: run bash {checkout}/install.sh")


def test_session_start_refresh_reports_a_stale_install(checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Would catch the session-start line going silent while hooks run code older than the checkout."""
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    monkeypatch.setattr(harness_install, "refresh", lambda home: (0, []))
    assert harness_install.main(["refresh", str(Path.home())]) == 0 and capsys.readouterr().out == ""
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    assert harness_install.main(["refresh", str(Path.home())]) == 0
    assert capsys.readouterr().out.strip().endswith(f"stale: run bash {checkout}/install.sh")


SYNONYMS = {"checkout", "repo_root", "repository", "dir", "review", "pull", "pr_number"}  # root, repo, review_dir, pr


def test_the_served_catalog_tells_a_client_what_each_tool_does_before_it_calls() -> None:
    """The `tools/list` a client reads: would catch an argument its description never explains, a synonym for an
    argument other verbs name one way, a tool on the read server that claims it may write, or an owner-gated tool
    (the harness asks the owner) that a client could take for harmless."""
    listed = {name: asyncio.run(crew_mcp.server(name).list_tools()) for name in crew_mcp.SERVERS}
    problems = []
    for name, tools in listed.items():
        for entry in tools:
            explained = entry.description.partition("Args:")[2]
            problems += [f"{entry.name}: `{arg}` is not under Args:" for arg in entry.input_schema["properties"] if f"{arg}:" not in explained]
            problems += [f"{entry.name}: `{arg}` has another name elsewhere" for arg in entry.input_schema["properties"] if arg in SYNONYMS]
            hints = entry.annotations
            if hints is None or hints.read_only_hint != (name == "crew") or (name == "crew" and hints.destructive_hint):
                problems.append(f"{entry.name}: annotations {hints} disagree with the {name} server")
            if entry.name in adapters.OWNER_ONLY and not (hints and hints.destructive_hint):
                problems.append(f"{entry.name}: owner-gated but not marked destructive")
    assert not problems, "\n".join(problems)
