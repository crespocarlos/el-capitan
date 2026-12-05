"""Render goldens: each contract rule is registered once per native event its manifest maps, with its fail mode and a
timeout that covers it; each always-on rule is delivered; each agent's access class is mapped; every capability has a
value or a declared fallback; the installed files equal `render()` after `harness_install apply`; Cursor's hooks file
merges beside the user's."""

from __future__ import annotations

import json
import os
from io import StringIO
from pathlib import Path

import pytest
from harness_fixtures import fill, fixture_for

from crew.harness import adapters, claude_code, codex, crew_hook, cursor, harness_install, install_blocks
from crew.lib.markdown import frontmatter

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "hooks"
CAPABILITIES = ("always_on", "rules", "agents", "skills", "skills_preload", "max_turns", "mcp", "model", "progress")


@pytest.mark.parametrize("harness", adapters.IDS)
def test_every_capability_has_a_value_or_a_fallback(harness: str) -> None:
    spec = adapters.manifest(harness)  # raises unless `tested` records the last live run (or null)
    events = adapters.contract(HOOKS)["events"]
    missing = [event for event in events if not (spec["events"].get(event, {}).get("native") or spec["events"].get(event, {}).get("fallback"))]
    missing += [name for name in CAPABILITIES if not (spec.get(name, {}).get("value") or spec.get(name, {}).get("fallback"))]
    missing += [f"access.{kind}" for kind in adapters.ACCESS if not spec.get("access", {}).get(kind)]
    missing += [] if "*" in spec["deny"]["modes"] and spec["deny"].get("why") else ["deny"]
    assert not missing, missing


@pytest.mark.parametrize("tested", [None, {"version": None}, {"version": "1.0", "command": ["x"]}])
def test_a_manifest_without_a_well_formed_tested_does_not_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tested: dict | None) -> None:
    (tmp_path / "h.json").write_text(json.dumps({"id": "h"} if tested is None else {"id": "h", "tested": tested}))
    monkeypatch.setattr(adapters, "HERE", tmp_path)
    with pytest.raises(ValueError, match="tested"):
        adapters.manifest("h")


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
    runs `crew-hook.py <harness> <event>`, fails closed in Cursor exactly when a rule it serves does, and allows the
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


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_rendered_path_is_one_its_manifest_declares(harness: str, tmp: Path) -> None:
    declared = adapters.manifest(harness)["paths"]
    stray = [rel for rel in adapters.adapter(harness).render(ROOT, tmp) if not rel.startswith(tuple(declared))]
    assert not stray, stray


def test_the_cursor_cli_shares_the_cursor_adapters_files(tmp: Path) -> None:
    """The CLI reads ~/.cursor/hooks.json: its manifest maps the same native events, and its own render is the deny
    tokens."""
    assert adapters.manifest("cursor-cli")["events"] == adapters.manifest("cursor")["events"]
    assert list(adapters.adapter("cursor-cli").render(ROOT, tmp)) == [".cursor/cli-config.json"]


def test_each_always_on_rule_is_delivered(tmp: Path) -> None:
    """Claude Code imports each always-on rule from a file its adapter renders; Cursor's session start carries the
    copy install writes (test_a_cursor_session_starts_with_the_always_on_rules); Codex declares its fallback."""
    on = adapters.always_on(ROOT)
    blocks = install_blocks.global_rule_imports(ROOT)
    rendered = claude_code.render(ROOT, tmp)
    assert on and all(f"@~/.claude/el-capitan/{stem}.md" in blocks and f".claude/el-capitan/{stem}.md" in rendered for stem in on), on
    assert adapters.manifest("codex")["always_on"].get("fallback")


def test_access_classes_are_mapped(tmp: Path) -> None:
    """Every agent has an access class and is an agent in every harness (Codex with its class's sandbox); the
    orchestrators are skills, so no Task offers them."""
    kinds = {agent.stem: adapters.access(agent) for agent in adapters.agents(ROOT)}
    assert set(kinds.values()) == set(adapters.ACCESS), kinds
    rendered, claude, cursors = codex.render(ROOT, tmp), claude_code.render(ROOT, tmp), cursor.render(ROOT, tmp)
    sandbox = adapters.manifest("codex")["sandbox"]
    for name, kind in kinds.items():
        toml = rendered.get(f".codex/agents/{name}.toml")
        assert f".claude/agents/{name}.md" in claude and f"{cursor.AGENTS}/{name}.md" in cursors and toml, (name, kind)
        assert f'sandbox_mode = "{sandbox[kind]}"' in toml[1], (name, kind)
    # The skills and references install once, to the neutral home; each harness links its folders from there.
    shared = adapters.shared(ROOT)
    assert shared[f"{adapters.SKILLS}/crew-review"][1] == str(ROOT / "skills" / "crew-review")
    assert shared[adapters.REFERENCES][1] == str(ROOT / "agents" / "references")
    neutral = str(tmp / adapters.SKILLS / "crew-review")
    assert claude[".claude/skills/crew-review"][1] == neutral and rendered[".agents/skills/crew-review"][1] == neutral
    assert cursors[f"{cursor.SKILLS}/crew-review/SKILL.md"][1] == f"{neutral}/SKILL.md"
    assert claude[".claude/agents/references"][1] == cursors[f"{cursor.AGENTS}/references"][1] == str(tmp / adapters.REFERENCES)
    assert 'prefix_rule(pattern = ["git", "reset", "--hard"], decision = "forbidden")' in rendered[".codex/rules/el-capitan.rules"][1]


def test_commit_and_pr_skills_install_for_every_harness(tmp: Path) -> None:
    """The standalone skills trigger on the user's plain request, with no command prefix, in every harness install."""
    codex_files = codex.render(ROOT, tmp)
    claude_files = claude_code.render(ROOT, tmp)
    cursor_files = cursor.render(ROOT, tmp)
    shared = adapters.shared(ROOT)
    for name in ("crew-commit", "crew-open-pr"):
        source = ROOT / "skills" / name
        meta, _ = frontmatter((source / "SKILL.md").read_text(encoding="utf-8"))
        description = (meta or {}).get("description", "")
        neutral = str(tmp / adapters.SKILLS / name)
        assert description.startswith("Use when the user asks") and "crew " not in description, description
        assert shared[f"{adapters.SKILLS}/{name}"][1] == str(source)
        assert claude_files[f".claude/skills/{name}"][1] == neutral
        assert codex_files[f".agents/skills/{name}"][1] == neutral
        assert cursor_files[f"{cursor.SKILLS}/{name}/SKILL.md"][1] == f"{neutral}/SKILL.md"


def test_reviewers_critics_and_the_probe_run_on_the_session_model() -> None:
    """`model: inherit` on each persona, critic and the probe (Cursor's and Claude Code's frontmatter take it);
    explorers and the layer map keep the harness default."""
    for agent in adapters.agents(ROOT):
        judges = agent.stem.startswith("reviewer-") and not agent.stem.endswith(("explorer", "layers"))
        assert ((frontmatter(agent.read_text(encoding="utf-8"))[0] or {}).get("model") == "inherit") == judges, agent.stem


@pytest.mark.parametrize("harness", adapters.IDS)
def test_every_mapped_event_has_a_fixture_that_normalises(harness: str) -> None:
    """Each native event the manifest maps has a fixture, and the adapter normalises it into the events it serves."""
    spec = adapters.manifest(harness)
    for event, mapped in spec["events"].items():
        if not mapped.get("native"):
            continue
        native, payload = fixture_for(harness, event)
        values = {"command": "ls", "cwd": "/", "tool": "Write", "fields": {}, "session": "s"}
        normal = adapters.adapter(harness).normalize(native, fill(payload, values))
        assert normal and event in normal["events"] and normal["harness"] == harness, (event, normal)


def test_doctor_compares_the_installed_files_with_render(tmp: Path) -> None:
    """After `apply`, `diff` finds nothing; one rendered file edited by hand is named."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    harness_install.apply(ROOT, home)
    assert harness_install.diff(ROOT, home) == ([], [])
    (home / cursor.HOOKS).write_text("{}", encoding="utf-8")
    assert harness_install.diff(ROOT, home) == ([f"~/{cursor.HOOKS} does not register el-capitan's hooks as rendered"], [])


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


@pytest.mark.parametrize("harness", [claude_code.ID, cursor.ID, codex.ID])
def test_each_harness_registers_the_crew_servers_with_its_id(harness: str, tmp: Path) -> None:
    """Each adapter's rendered crew servers carry its harness id (`HARNESS_ENV`), which a dispatch records on `.expect`."""
    value = next(value for kind, value in adapters.adapter(harness).render(ROOT, tmp).values() if kind == "servers")
    servers = json.loads(value)
    assert {servers[name]["env"][adapters.HARNESS_ENV] for name in adapters.CREW_SERVERS} == {harness}, servers


@pytest.mark.parametrize(
    ("mine", "linked"),
    [({"version": 1, "hooks": {"stop": [{"command": "bash mine.sh"}]}}, False), ({"version": 1, "hooks": {}}, True), ({"version": 1, "hooks": {}}, False)],
)
def test_cursor_hooks_merge_beside_the_users_and_retire_the_plugin(mine: dict, linked: bool, tmp: Path) -> None:
    """Install adds el-capitan's hooks to the user's ~/.cursor/hooks.json (a dotfiles link written through), keeping
    their own entries, removes the plugin an earlier install recorded and the agent links into it; a second install
    changes nothing; uninstall leaves the user's file as it was, even with no entries, and a link stays a link."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks, agent = home / cursor.HOOKS, home / cursor.AGENTS / "reviewer-adversarial.md"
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


@pytest.mark.parametrize("earlier", [False, True], ids=["no file", "an earlier install's, unrecorded"])
def test_a_cursor_hooks_file_install_created_goes_at_uninstall(earlier: bool, tmp: Path) -> None:
    """A ~/.cursor/hooks.json install created, or one holding only el-capitan's hooks with no record (an upgrade), is
    recorded as created and removed by uninstall."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks = home / cursor.HOOKS
    if earlier:
        hooks.parent.mkdir(parents=True)
        hooks.write_text(json.dumps(cursor.hooks(ROOT)), encoding="utf-8")
    harness_install.apply(ROOT, home)
    created = json.loads((home / ".agent" / "install-manifest.json").read_text())["cursor_hooks"]["created"]
    assert created and cursor.merge_hooks(hooks, cursor.hooks(ROOT), remove=True, created=created) and not hooks.exists()


@pytest.mark.parametrize("text", ["not json", "[]", '{"hooks": []}', '{"version": 1, "hooks": {"sessionStart": "mine"}}'])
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
    assert f"{cursor.AGENTS}/reviewer-adversarial.md" in json.loads((home / ".agent" / "install-manifest.json").read_text())["rendered"]


@pytest.mark.parametrize(
    ("settings", "guarded"),
    [
        ({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f"{adapters.ENTRY} stop"}]}]}}, True),
        ({"permissions": {"allow": [f"Bash(~/.agent/bin/{adapters.LAUNCHER}:*)"]}, "hooks": {}}, False),
    ],
    ids=["registered", "mentioned"],
)
def test_cursor_is_still_guarded_only_by_a_registered_claude_hook(settings: dict, guarded: bool, tmp: Path) -> None:
    (tmp / ".claude").mkdir()
    (tmp / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    assert ("Cursor runs only its copy" in harness_install.still_guarding(tmp)) is guarded


@pytest.mark.parametrize(
    ("command", "harness", "expected"),
    [
        ('"$HOME/.agent/bin/crew-hook.py" cursor stop', "", True),
        ("${HOME}/.agent/bin/crew-hook.py cursor stop", "", True),
        ("/Users/me/.agent/bin/crew-hook.py cursor stop", "cursor", True),
        ("'/Users/my home/.agent/bin/crew-hook.py' codex Stop", "codex", True),
        ('"$HOME/.agent/bin/crew-hook.py" cursor stop', "codex", False),
        ("bash ~/myhooks/crew-hook.py.sh", "", False),
        ("bash mine.sh", "", False),
    ],
)
def test_an_entry_is_el_capitans_by_its_launcher_however_spelled(command: str, harness: str, expected: bool) -> None:
    """An entry is el-capitan's (for the harness named) when its first word is the launcher, however quoted or spelled;
    another script is not."""
    assert adapters.ours(command, harness) == expected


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


@pytest.mark.parametrize("harness", adapters.IDS)
def test_session_start_delivers_its_manifest_questionnaire(
    harness: str, tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The session-start answer includes each harness's native questionnaire guidance alongside dispatched context."""
    native, payload = fixture_for(harness, "session_start")
    monkeypatch.setenv("HOME", str(tmp))
    monkeypatch.setattr(crew_hook.sys, "stdin", StringIO(json.dumps(payload)))
    monkeypatch.setattr(crew_hook, "heartbeat", lambda *_: None)
    monkeypatch.setattr(crew_hook, "dispatch", lambda *_: {"context": "dispatched context"})

    assert crew_hook.main([harness, native]) == 0
    output = capsys.readouterr().out
    context = json.loads(output)["additional_context"] if harness in ("cursor", "cursor-cli") else output
    assert "dispatched context" in context
    assert adapters.questionnaire_context(harness) in context
