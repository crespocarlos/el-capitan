"""The MCP role map (`crew.harness.mcp_roles`): discovery through each adapter, `crew-doctor.py --mcp`, the doctor's
role checks, and the servers a repository's prompts name. Its own file: the role map is a module of its own, and the
install and doctor suite (`test_install_blocks.py`) is past 800 lines."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from crew.core.review.assemble_inputs import RunConfig, common
from crew.harness import mcp_roles
from crew.scripts import crew_doctor
from crew.scripts.maintenance.doctor_mcp import check_role_servers, check_roles

# Every harness config a server can be registered in, el-capitan's own beside each to show they are left out; the
# `bare` plugin has no readable manifest, so it serves the role names its prefix matches.
HARNESSES = {
    ".claude.json": {"mcpServers": {"crew": {}, "user-docs": {}}, "projects": {"/w/a": {"mcpServers": {"project-docs": {}}}}},
    ".claude/plugins/installed_plugins.json": {"plugins": {"srch@mkt": [{"scope": "user", "installPath": "@HOME@/plugin"}], "bare@mkt": [{"scope": "user"}]}},
    "plugin/.mcp.json": {"mcpServers": {"srch": {}}},
    "work/.claude.json": {"mcpServers": {"work-only": {}}},
    ".cursor/mcp.json": {"mcpServers": {"crew-ops": {}, "cursor-docs": {}}},
    "repo/.mcp.json": {"mcpServers": {"repo-shared": {}}},
    "repo/.cursor/mcp.json": {"mcpServers": {"repo-cursor": {}}},
}
CODEX = '[mcp_servers.crew]\ncommand = "c"\n\n[mcp_servers."codex-search"]\ncommand = "s"\n'
REGISTERED = ["codex-search", "cursor-docs", "plugin_srch_srch", "project-docs", "user-docs", "work-only"]


@pytest.fixture
def home(tmp: Path) -> Path:
    for name, data in HARNESSES.items():
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp / name).write_text(json.dumps(data).replace("@HOME@", str(tmp)), encoding="utf-8")
    (tmp / ".codex").mkdir()
    (tmp / ".codex" / "config.toml").write_text(CODEX, encoding="utf-8")
    (tmp / ".agent").mkdir()
    (tmp / "repo" / ".git").mkdir()
    return tmp


def environ(home: Path) -> dict[str, str]:
    return {"CLAUDE_CONFIG_DIR": str(home / "work")}


def test_discovery_reads_every_harness_config(home: Path) -> None:
    assert mcp_roles.discover(home, environ(home)) == {
        "codex-search": ["codex"],
        "cursor-docs": ["cursor", "cursor-cli"],
        "plugin_srch_srch": ["claude-code"],
        "project-docs": ["claude-code"],
        "user-docs": ["claude-code"],
        "work-only": ["claude-code"],
    }
    found = mcp_roles.discover(home, environ(home), home / "repo", frozenset({"plugin_bare_x", "plugin_srch_other"}))
    assert {name: found[name] for name in ("repo-shared", "repo-cursor", "plugin_bare_x")} == {
        "repo-shared": ["claude-code"], "repo-cursor": ["cursor", "cursor-cli"], "plugin_bare_x": ["claude-code"],
    } and "plugin_srch_other" not in found  # a readable manifest names its servers exactly


def test_the_role_map_command_writes_registered_names_and_a_connector_only_when_allowed(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "work"))
    monkeypatch.chdir(home)
    config = home / ".agent" / "config.json"
    config.write_text(json.dumps({"gc": {"archive_days": 30}, "mcp": {"docs": ["user-docs"]}}), encoding="utf-8")
    assert crew_doctor.main(["--mcp", "code_search=codex-search,nowhere"]) == 2
    assert f"nowhere: {mcp_roles.UNLISTED}; registered: {', '.join(REGISTERED)}" in capsys.readouterr().err
    assert json.loads(config.read_text())["mcp"] == {"docs": ["user-docs"]}
    assert crew_doctor.main(["--mcp", "code_search=codex-search,plugin_srch_srch"]) == 0
    assert json.loads(config.read_text()) == {"gc": {"archive_days": 30}, "mcp": {"docs": ["user-docs"], "code_search": ["codex-search", "plugin_srch_srch"]}}
    assert crew_doctor.main(["--mcp", "search=codex-search"]) == 2
    monkeypatch.chdir(home / "repo")
    capsys.readouterr()
    assert crew_doctor.main(["--mcp", "docs=repo-shared,claude_ai_Docs", "--allow-unregistered"]) == 0
    assert "accepted with --allow-unregistered: claude_ai_Docs" in capsys.readouterr().out
    assert json.loads(config.read_text())["mcp"]["docs"] == ["repo-shared", "claude_ai_Docs"]


@pytest.mark.parametrize(("line", "last"), [
    ("mcp: docs=user-docs,cursor-docs\n", ("note", "cursor-docs")),  # outside the home role map
    ("mcp: search=user-docs\n", ("WARN", "AGENTS.md")),  # an invalid line: the home map applies
], ids=["a server outside the map", "an invalid mcp line"])
def test_doctor_warns_on_an_unregistered_role_and_notes_the_unassigned(home: Path, line: str, last: tuple[str, str]) -> None:
    repo = home / "repo"
    (repo / "AGENTS.md").write_text(line, encoding="utf-8")
    wanted = {"docs": ["user-docs", "claude_ai_Docs"], "code_search": []}  # a connector no local config lists
    lines = check_roles(home, wanted, repo, environ(home))
    assert [line.level for line in lines] == ["WARN", "note", last[0]]
    assert "claude_ai_Docs" in lines[0].text and last[1] in lines[2].text
    spare = sorted({*REGISTERED, "repo-cursor", "repo-shared"} - {"user-docs"})
    assert lines[1].text.split(": ", 1)[1].startswith(", ".join(spare) + ";")
    every = check_role_servers(home, wanted, repo, environ(home))
    assert sum("claude_ai_Docs" in line.text for line in every) == 1 and not any(line.level == "FAIL" for line in every)


@pytest.mark.parametrize(("line", "repo", "docs", "search"), [
    ("mcp: code_search=s1,elsewhere\n", True, "none", "`s1`"),  # the line sets every role, and only home-map servers stay
    ("", True, "`d1`, `d2`", "`s1`"),
    ("mcp: search=s1\n", True, "`d1`, `d2`", "`s1`"),  # invalid: the home map applies
    ("mcp: code_search=s1\n", False, "`d1`, `d2`", "`s1`"),  # a PR review whose checkout is another repository
], ids=["narrowed by AGENTS.md", "the home map", "an invalid mcp line", "a PR from a foreign checkout"])
def test_a_review_package_names_the_repositorys_servers(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, line: str, repo: bool, docs: str, search: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp))
    (tmp / ".agent").mkdir()
    (tmp / ".agent" / "config.json").write_text(json.dumps({"mcp": {"docs": ["d1", "d2"], "code_search": ["s1"]}}), encoding="utf-8")
    checkout = tmp / "repo"
    checkout.mkdir()
    (checkout / "AGENTS.md").write_text(f"# Repo\n\n{line}", encoding="utf-8")
    monkeypatch.chdir(checkout)  # a package never reads the cwd's line
    head = common(tmp, RunConfig(mode="# Mode\n\nself\n", repo=str(checkout) if repo else ""))
    assert f"{mcp_roles.SERVERS_HEADING}\n" in head
    assert f"- docs: {docs}\n- code_search: {search}\n" in head
