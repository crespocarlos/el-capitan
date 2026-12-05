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


def test_match_adds_nothing(checkout: Path) -> None:
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    assert crew_mcp.stale_warning() == ""


def test_resolve_prepare_is_an_ops_verb() -> None:
    assert "resolve-prepare" in crew_mcp.SERVERS["crew-ops"]


def test_moved_head_warns_with_the_install_command(checkout: Path) -> None:
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    assert crew_mcp.stale_warning() == f"stale: run bash {checkout}/install.sh"


def test_feature_branch_checkout_warns(checkout: Path) -> None:
    record(checkout, git(checkout, "rev-parse", "HEAD"))
    git(checkout, "switch", "-q", "-c", "feature")
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    assert crew_mcp.stale_warning().startswith("stale: run")


def test_detached_head_at_the_served_revision_matches(checkout: Path) -> None:
    served = git(checkout, "rev-parse", "HEAD")
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    git(checkout, "checkout", "-q", "--detach", served)
    record(checkout, served)
    assert crew_mcp.stale_warning() == ""


def test_no_manifest_or_missing_path_adds_nothing(checkout: Path) -> None:
    assert crew_mcp.stale_warning() == ""
    record(None, "abc")
    assert crew_mcp.stale_warning() == ""
    record(checkout / "gone", "abc")
    assert crew_mcp.stale_warning() == ""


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
