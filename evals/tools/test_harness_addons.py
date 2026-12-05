"""Add-ons and the owner split: an add-on renders only when enabled and replaces a same-named core entry, survives
install, refresh and doctor, and goes at uninstall; a default render names no owner; a manifest from before add-ons
warns rather than fails."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from crew.harness import adapters, cursor, harness_install, install_blocks
from crew.lib.markdown import frontmatter

ROOT = Path(__file__).resolve().parents[2]

# The fixture add-on: one always-on rule, one skill of its own, and a `voice` that replaces the core one.
ADDONS = ROOT / "evals" / "tools" / "fixtures" / "addons"
DEMO = ADDONS / "demo"
DEMO_ENTRIES = {
    ".claude/el-capitan/demo.md",
    *(f"{directory}/demo-skill" for directory in (adapters.SKILLS, ".claude/skills", ".agents/skills")),
    f"{cursor.SKILLS}/demo-skill/SKILL.md",
}


def addon_home(tmp: Path) -> Path:
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    return home


def test_an_addon_renders_only_when_enabled_and_replaces_a_same_named_core_entry(tmp: Path) -> None:
    """With no add-on enabled nothing of the fixture renders; with `demo` its rule and skill render once each, its rule
    is always on, and its `voice` replaces the core one wherever a skill is linked or preloaded."""
    home = addon_home(tmp)
    plain = harness_install.entries(ROOT, home, addons_root=ADDONS)
    assert not DEMO_ENTRIES & set(plain) and plain[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "skills" / "voice")
    found = harness_install.entries(ROOT, home, extra=["demo"], addons_root=ADDONS)
    assert set(found) - set(plain) == DEMO_ENTRIES
    assert found[f"{adapters.SKILLS}/voice"][1] == str(DEMO / "skills" / "voice")
    assert found[".claude/el-capitan/demo.md"][1] == str(DEMO / "rules" / "demo.mdc")
    assert "<!-- demo.mdc -->\n# Demo add-on rule" in found[adapters.ALWAYS_ON][1]
    assert "@~/.claude/el-capitan/demo.md" in install_blocks.global_rule_imports(ROOT, [DEMO])
    assert "The demo add-on voice body." in found[f"{cursor.AGENTS}/crew-pr-resolver.md"][1]


def test_an_enabled_addon_stays_through_install_refresh_and_doctor_and_goes_at_uninstall(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`--addon demo` in a dry run lists its entries and writes nothing; installed, the manifest records it, so a later
    plain install, the refresh and doctor keep and check it like core; uninstall removes its entries."""
    from crew.harness import uninstall
    from crew.lib.files import Writes

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, Writes(dry=True), extra=["demo"], addons_root=ADDONS)
    assert f"link {home / adapters.SKILLS / 'demo-skill'} -> {DEMO / 'skills' / 'demo-skill'}" in capsys.readouterr().out
    assert not (home / adapters.SKILLS).exists()
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=ADDONS)
    harness_install.apply(ROOT, home, addons_root=ADDONS)  # a later install without the flag
    manifest = harness_install.load(home)
    assert manifest["addons"] == ["demo"] and set(manifest["rendered"]) >= DEMO_ENTRIES
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    assert harness_install.refresh(home, addons_root=ADDONS) == (0, [])
    assert harness_install.diff(ROOT, home, addons_root=ADDONS) == ([], [])
    uninstall.remove_rendered(ROOT, home, manifest, {str(ROOT)}, [], "removed", dry_run=False)
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)


def test_install_refuses_a_nameless_addon_flag_and_an_addon_replacing_the_hard_constraints(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A trailing `--addon` is a usage error (exit 2) that records nothing; an add-on holding `rules/personal.mdc` is
    refused by name, since it would replace core's precedence and hard constraints; not enabled, it is a warning."""
    home = addon_home(tmp)
    assert harness_install.main(["apply", str(home), str(ROOT), "--addon"]) == 2
    assert install_blocks.main(["upsert", str(home), str(ROOT), "--addon", ""]) == 2
    assert "usage:" in capsys.readouterr().err and not (home / harness_install.MANIFEST).exists()
    evil = tmp / "addons" / "evil" / "rules"
    evil.mkdir(parents=True)
    (evil / "personal.mdc").write_text('---\ndescription: "Mine"\nalwaysApply: true\n---\n', encoding="utf-8")
    with pytest.raises(ValueError, match="rules/personal.mdc"):
        harness_install.entries(ROOT, home, ["evil"], tmp / "addons")
    harness_install.save(home, {"version": 1, "rendered": [".claude/skills/stale"]})
    warnings = harness_install.diff(ROOT, home, tmp / "addons")[1]
    assert len(warnings) == 1 and "`evil` add-on" in warnings[0] and "rules/personal.mdc" in warnings[0], warnings


OWNER_WORDS = re.compile(r"Elastic|Kibana|nightshift|Carlos|crew evals|crew e2e|crew idp")
# What a render with the owner add-on adds to the baseline recorded on `main` before the move: the role paragraph's
# own rule and the Kibana section of the typescript skill as its own skill.
OWNER_ADDED = {
    ".claude/el-capitan/owner.md",
    *(f"{directory}/kibana" for directory in (adapters.SKILLS, ".claude/skills", ".agents/skills")),
    f"{cursor.SKILLS}/kibana/SKILL.md",
}


def rendered_prose(found: dict[str, tuple[str, str]]) -> dict[str, str]:
    """The text of every rendered rule, skill, agent and review contract, by its file: a file entry's own text, a link
    into the checkout read at its target (each file of a linked folder)."""
    prose = re.compile(r"^(\.agent/(skills|references|always-on\.md)|\.claude/(el-capitan|agents)|\.cursor/agents|\.codex/agents)")
    texts: dict[str, str] = {}
    for rel, (kind, value) in found.items():
        if not prose.match(rel):
            continue
        if kind == "file":
            texts[rel] = value
        elif kind == "link" and value.startswith(str(ROOT)):
            target = Path(value)
            for path in sorted(target.rglob("*")) if target.is_dir() else [target]:
                if path.is_file():
                    texts[str(path.relative_to(ROOT))] = path.read_text(encoding="utf-8")
    return texts


def test_a_default_render_names_no_owner_and_an_owner_addon_render_matches_the_baseline(tmp: Path) -> None:
    """Rendered files and the core skill descriptions (what a harness routes on) stay neutral."""
    home = addon_home(tmp)
    plain = harness_install.entries(ROOT, home)
    hits = {name: found.group(0) for name, text in rendered_prose(plain).items() if (found := OWNER_WORDS.search(text))}
    skills = ROOT.glob("skills/*/SKILL.md")
    descriptions = {path.parent.name: str((frontmatter(path.read_text(encoding="utf-8"))[0] or {}).get("description", "")) for path in skills}
    named = {name: text for name, text in descriptions.items() if OWNER_WORDS.search(text)}
    assert not hits and not named, (hits, named)
    assert plain[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "skills" / "voice")
    baseline = json.loads((ROOT / "evals" / "tools" / "fixtures" / "owner-addon-baseline.json").read_text(encoding="utf-8"))
    owner = harness_install.entries(ROOT, home, extra=["owner"])
    assert set(owner) == set(baseline["entries"]) | OWNER_ADDED, set(owner) ^ set(baseline["entries"])
    assert owner[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "addons" / "owner" / "skills" / "voice")
    assert adapters.always_on(ROOT, adapters.addon_dirs(ROOT, ["owner"])) == [*baseline["always_on"], "owner"]


def test_personal_rule_keeps_every_heading_other_files_cite() -> None:
    """Each `personal.mdc "<section>"` a rule, skill, agent or tool quotes, and each part other files cite by
    description (the precedence, the hard constraints, the edit-tool and GitHub-read rules), is a bold label or heading
    in it."""
    cited = {"Precedence:", "Hard constraints", "Edit with the edit tool", "GitHub reads"}
    for folder in ("rules", "skills", "agents", "src"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in (".md", ".mdc", ".py", ".json"):
                quoted = re.findall(r'personal\.mdc`? "([^"]+)"', path.read_text(encoding="utf-8", errors="replace"))
                cited |= {" ".join(name.split()) for name in quoted}
    text = (ROOT / "rules" / "personal.mdc").read_text(encoding="utf-8")
    assert cited and not [name for name in cited if f"**{name}**" not in text and f"# {name}" not in text], cited


def test_a_manifest_recording_a_disabled_addons_entries_warns_and_only_install_removes_them(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An install from before add-ons recorded entries that now come only from an add-on it does not enable: doctor and
    refresh print one warning naming the add-on and the install flag, in place of a line per entry, and remove nothing;
    install, dry or not, prints the warning first, then names the add-on on each entry it removes."""
    from crew.lib.files import Writes

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=ADDONS)
    manifest = harness_install.load(home)
    del manifest["addons"]
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    problems, warnings = harness_install.diff(ROOT, home, addons_root=ADDONS)
    assert len(warnings) == 1 and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert "`demo` add-on" in warnings[0] and "a plain ./install.sh removes these entries" in warnings[0]
    assert "run ./install.sh --addon demo only if you use that add-on" in warnings[0]
    assert harness_install.refresh(home, addons_root=ADDONS)[1] == warnings
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)
    because = "the demo add-on is not enabled (./install.sh --addon demo keeps it)"
    for fs, verb in ((Writes(dry=True), "would remove"), (Writes(), "removed")):
        lines = harness_install.apply(ROOT, home, fs, addons_root=ADDONS)
        named = [line for line in lines if line.endswith(because)]
        assert lines[0] == f"  WARNING: {warnings[0]}" and len(named) == len(DEMO_ENTRIES), lines
        assert all(line.startswith(f"  {verb} ~/") for line in named) and not [line for line in lines if "no adapter renders it" in line], lines
    capsys.readouterr()
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)


def test_an_enabled_addon_whose_directory_is_missing_warns_and_keeps_its_entries(tmp: Path) -> None:
    """The manifest enables an add-on the checkout no longer holds: install, refresh and doctor each give one warning
    naming its directory, in place of a line per entry, and install removes none of its entries."""
    addons = tmp / "addons"
    shutil.copytree(DEMO, addons / "demo")
    home = addon_home(tmp)
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=addons)
    manifest = harness_install.load(home)
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    shutil.rmtree(addons / "demo")
    said = f"add-on demo is enabled but {addons / 'demo'} is missing"
    problems, warnings = harness_install.diff(ROOT, home, addons_root=addons)
    assert warnings == [said] and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert harness_install.refresh(home, addons_root=addons)[1] == [said]
    lines = harness_install.apply(ROOT, home, addons_root=addons)
    assert f"  WARNING: {said}" in lines and not [line for line in lines if "removed" in line], lines
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES) and set(harness_install.load(home)["rendered"]) >= DEMO_ENTRIES


def test_doctor_and_the_diff_command_warn_on_a_pre_addon_install_without_failing(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A manifest from before add-ons, recording the owner add-on's entries: doctor gives one WARN naming the add-on as
    the maintainer's and no FAIL, and `diff` prints the warning and exits 0."""
    from crew.scripts.maintenance.doctor_checks import check_harness_files

    home = addon_home(tmp)
    harness_install.apply(ROOT, home)
    manifest = harness_install.load(home)
    owner_only = set(harness_install.entries(ROOT, home, ["owner"])) - set(harness_install.entries(ROOT, home))
    manifest["rendered"] = sorted({*manifest["rendered"], *owner_only})  # what an install before the move recorded
    harness_install.save(home, manifest)
    lines = check_harness_files(home, ROOT)
    assert [line.level for line in lines] == ["ok", "WARN"], lines
    assert "`owner` add-on (the maintainer's own)" in lines[1].text, lines
    capsys.readouterr()
    assert harness_install.main(["diff", str(home), str(ROOT)]) == 0
    assert capsys.readouterr().out.startswith("warning: the install manifest records entries of the `owner` add-on")
