"""The crew MCP servers' stale-code warning (`crew.tools.crew_mcp.stale_warning`) on the served answer."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from crew.harness import harness_install
from crew.tools import crew_mcp

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def git(root: Path, *arguments: str) -> str:
    return subprocess.run([*GIT, *arguments], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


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
