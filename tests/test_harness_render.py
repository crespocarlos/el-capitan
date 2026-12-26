"""Render goldens: each contract rule is registered once per native event its manifest maps, with its fail mode and a
timeout that covers it; each agent's access class is mapped; each harness's elcap servers carry its id; Cursor's hooks
file merges beside the user's and its sessions start with the always-on rules."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from harness.install import harness_install
from harness.targets import adapters, claude_code, codex, cursor

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "hooks"


def registered(harness: str, home: Path) -> list[dict]:
    """The registrations each harness's rendered config holds: (event, matcher, command, fail closed, timeout)."""
    rendered = adapters.adapter(harness).render(ROOT, home)
    if harness == "claude-code":
        hooks = json.loads(rendered[".claude/settings.json"][1])["hooks"]
    elif harness == "codex":
        hooks = json.loads(rendered[".codex/hooks.json"][1])["hooks"]
    else:
        hooks = {
            event: [{"matcher": e.get("matcher"), "hooks": [e]} for e in entries]
            for event, entries in json.loads(cursor.render(ROOT, home)[cursor.HOOKS][1])["hooks"].items()
        }
    return [
        {"event": event, "matcher": entry.get("matcher"), "command": hook["command"], "closed": hook.get("failClosed") is True, "timeout": hook["timeout"]}
        for event, entries in hooks.items()
        for entry in entries
        for hook in entry["hooks"]
    ]


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_rule_is_registered_once_with_its_fail_mode_and_timeout(harness: str, tmp: Path) -> None:
    """Each contract rule's canonical event is served by one registration per native event its manifest maps, which
    runs `elcap hook <harness> <event>`, fails closed in Cursor exactly when a rule it serves does, and allows the
    rule's timeout; no other registration exists."""
    spec, rules = adapters.manifest(harness), adapters.contract(HOOKS)["rules"]
    found = registered(harness, tmp)
    own = "cursor" if harness == "cursor-cli" else harness  # the CLI reads the cursor adapter's hooks file
    natives = {native for event in spec["events"].values() for native in adapters.natives(event)}
    assert sorted(entry["event"] for entry in found) == sorted(natives), found
    for entry in found:
        assert entry["command"] == f"{adapters.ENTRY} {own} {entry['event']}", entry
        served = [rule for rule in rules for event, mapped in spec["events"].items() if rule["event"] == event and entry["event"] in adapters.natives(mapped)]
        assert served and entry["timeout"] >= max(rule["timeout"] for rule in served), entry
        assert entry["closed"] == (own == "cursor" and any(rule["fail"] == "closed" for rule in served)), entry


def test_claude_codes_tool_matcher_reaches_reads_and_code_search_only(tmp: Path) -> None:
    """The rendered `PreToolUse` matcher is what makes Claude Code run `pr-review-reads`: it names Read, Grep, Glob
    and a code-search server's tools, and leaves the docs and elcap servers' tools out of the guard."""
    matcher = next(entry["matcher"] for entry in registered("claude-code", tmp) if entry["event"] == "PreToolUse")
    for tool in ("Read", "Grep", "Glob", "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search"):
        assert re.fullmatch(matcher, tool), tool
    for tool in ("mcp__elcap__review_outcomes", "mcp__elastic-docs__search"):
        assert not re.fullmatch(matcher, tool), tool


def test_access_classes_are_mapped(tmp: Path) -> None:
    """Every agent has an access class and is an agent in every harness (Codex with its class's sandbox), and Codex
    forbids a destructive git command."""
    kinds = {agent.stem: adapters.access(agent) for agent in adapters.agents(ROOT)}
    assert set(kinds.values()) == set(adapters.ACCESS), kinds
    rendered, claude, cursors = codex.render(ROOT, tmp), claude_code.render(ROOT, tmp), cursor.render(ROOT, tmp)
    sandbox = adapters.manifest("codex")["sandbox"]
    for name, kind in kinds.items():
        toml = rendered.get(f".codex/agents/{name}.toml")
        assert f".claude/agents/{name}.md" in claude and f"{cursor.AGENTS}/{name}.md" in cursors and toml, (name, kind)
        assert f'sandbox_mode = "{sandbox[kind]}"' in toml[1], (name, kind)
    assert 'prefix_rule(pattern = ["git", "reset", "--hard"], decision = "forbidden")' in rendered[".codex/rules/el-capitan.rules"][1]


def test_a_second_install_leaves_the_codex_hooks_file_unwritten(tmp: Path) -> None:
    """A second `apply` with nothing changed leaves ~/.codex/hooks.json byte for byte, unwritten: a rewrite would ask the
    owner to review Codex's hooks in `/hooks` again."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    harness_install.apply(ROOT, home)
    codex_hooks = home / ".codex" / "hooks.json"
    before, earlier = codex_hooks.read_bytes(), codex_hooks.stat().st_mtime_ns - 10**9
    os.utime(codex_hooks, ns=(earlier, earlier))  # an unchanged mtime then means no write at all
    harness_install.apply(ROOT, home)
    assert (codex_hooks.read_bytes(), codex_hooks.stat().st_mtime_ns) == (before, earlier)


def test_each_harness_registers_the_elcap_servers_with_its_id(tmp: Path) -> None:
    """Each adapter's rendered elcap servers carry its harness id (`HARNESS_ENV`), which a dispatch records on `.expect`."""
    for harness in (claude_code.ID, cursor.ID, codex.ID):
        value = next(value for kind, value in adapters.adapter(harness).render(ROOT, tmp).values() if kind == "servers")
        servers = json.loads(value)
        assert {servers[name]["env"][adapters.HARNESS_ENV] for name in adapters.ELCAP_SERVERS} == {harness}, servers


@pytest.mark.parametrize(
    ("mine", "linked"),
    [({"version": 1, "hooks": {"stop": [{"command": "bash mine.sh"}]}}, True), ({"version": 1, "hooks": {}}, False)],
    ids=["linked, with the user's hook", "unlinked, empty"],
)
def test_cursor_hooks_merge_beside_the_users_and_retire_the_plugin(mine: dict, linked: bool, tmp: Path) -> None:
    """Install adds el-capitan's hooks to the user's ~/.cursor/hooks.json (a dotfiles link written through), keeping
    their own entries, removes the plugin an earlier install recorded and the agent links into it; a second install
    changes nothing; uninstall leaves the user's file as it was, even with no entries, and a link stays a link. A
    hooks.json install created itself is removed."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks, agent = home / cursor.HOOKS, home / cursor.AGENTS / "reviewer-attack.md"
    hooks.parent.mkdir(parents=True)
    source = tmp / "dotfiles" / "hooks.json" if linked else hooks
    source.parent.mkdir(exist_ok=True)
    source.write_text(json.dumps(mine, indent=2) + "\n", encoding="utf-8")
    if linked:
        hooks.symlink_to(source)
    old = home / cursor.RETIRED_PLUGIN / "agents" / agent.name
    old.parent.mkdir(parents=True)
    old.write_text("old", encoding="utf-8")
    agent.parent.mkdir(parents=True)
    agent.symlink_to(old)
    (home / ".agent" / "install-manifest.json").write_text(json.dumps({"version": 1, "rendered": [f"{cursor.RETIRED_PLUGIN}/agents/{agent.name}"]}))
    harness_install.apply(ROOT, home)
    data = json.loads(hooks.read_text(encoding="utf-8"))
    assert all(hook in data["hooks"]["stop"] for hook in mine["hooks"].get("stop", [])) and cursor.our_hooks(hooks) == cursor.hooks(ROOT)["hooks"]
    assert not (home / cursor.RETIRED_PLUGIN).parent.exists() and agent.is_file() and not agent.is_symlink()
    before = hooks.read_text(encoding="utf-8")
    harness_install.apply(ROOT, home)
    assert hooks.read_text(encoding="utf-8") == before and harness_install.diff(ROOT, home) == ([], [])
    created = json.loads((home / ".agent" / "install-manifest.json").read_text())["cursor_hooks"]["created"]
    assert cursor.merge_hooks(hooks, cursor.hooks(ROOT), remove=True, created=created)
    assert json.loads(hooks.read_text(encoding="utf-8")) == mine and hooks.is_symlink() == linked

    fresh = tmp / "fresh"
    (fresh / ".agent").mkdir(parents=True)
    harness_install.apply(ROOT, fresh)
    created = json.loads((fresh / ".agent" / "install-manifest.json").read_text())["cursor_hooks"]["created"]
    assert created and cursor.merge_hooks(fresh / cursor.HOOKS, cursor.hooks(ROOT), remove=True, created=created)
    assert not (fresh / cursor.HOOKS).exists()


@pytest.mark.parametrize("text", ["not json", '{"hooks": []}'])
def test_an_unusable_cursor_hooks_file_is_left_with_a_warning(text: str, tmp: Path) -> None:
    """A ~/.cursor/hooks.json install cannot merge into is left byte for byte, with one warning naming what still
    guards Cursor, and the retired plugin goes all the same; the rest installs and is recorded."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks, plugin = home / cursor.HOOKS, home / cursor.RETIRED_PLUGIN / ".cursor-plugin" / "plugin.json"
    plugin.parent.mkdir(parents=True)
    plugin.write_text('{"name": "el-capitan"}', encoding="utf-8")
    hooks.write_text(text, encoding="utf-8")
    lines = harness_install.apply(ROOT, home)
    warnings = [line for line in lines if "WARNING: ~/.cursor/hooks.json" in line]
    assert hooks.read_text(encoding="utf-8") == text and len(warnings) == 1 and "no el-capitan hook runs in Cursor" in warnings[0], lines
    assert not plugin.exists()
    assert f"{cursor.AGENTS}/reviewer-attack.md" in json.loads((home / ".agent" / "install-manifest.json").read_text())["rendered"]


@pytest.mark.parametrize(
    ("command", "harness", "expected"),
    [
        ('"$HOME/.agent/bin/elcap" hook cursor stop', "", True),
        ("'/Users/my home/.agent/bin/elcap' hook codex Stop", "codex", True),
        ('"$HOME/.agent/bin/elcap" hook cursor stop', "codex", False),
        ('"$HOME/.agent/bin/elcap" mem search x', "", False),
        ("bash ~/myhooks/elcap-hook.py.sh", "", False),
    ],
)
def test_an_entry_is_el_capitans_by_its_launcher_however_spelled(command: str, harness: str, expected: bool) -> None:
    """An entry is el-capitan's (for the harness named) when its first word is the launcher, however quoted or spelled;
    another script is not."""
    assert adapters.ours(command, harness) == expected


@pytest.mark.parametrize("name", ["skill-gate.sh", "pr-review-reads.sh", "memory-session.sh", "capture-reply.sh", "log-tool-use.sh"])
def test_a_registration_of_a_rule_script_that_became_python_is_retired(name: str) -> None:
    """An old install still registers each hook script a rule replaced; reinstall must drop that registration, or every
    call runs a script that is gone."""
    from harness.install.hooks_retirement import retired

    assert retired(f'bash "$HOME/.claude/hooks/{name}"')


def test_a_cursor_session_starts_with_the_always_on_rules(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cursor reads no user-level rules file: install copies the always-on rules' bodies to ALWAYS_ON, and the
    sessionStart answer carries them ahead of the rules' context; no other event carries them."""
    monkeypatch.setenv("HOME", str(tmp))
    (tmp / adapters.ALWAYS_ON).parent.mkdir(parents=True)
    (tmp / adapters.ALWAYS_ON).write_text(adapters.shared(ROOT)[adapters.ALWAYS_ON][1], encoding="utf-8")
    context = json.loads(cursor.encode("sessionStart", {"context": "memory"})[0])["additional_context"]
    for stem in adapters.always_on(ROOT):
        heading = next(line for line in (ROOT / "rules" / f"{stem}.mdc").read_text(encoding="utf-8").splitlines() if line.startswith("# "))
        assert f"<!-- {stem}.mdc -->\n{heading}" in context, stem
    assert context.endswith("memory")
    assert json.loads(cursor.encode("subagentStop", {"context": "memory"})[0]) == {}
