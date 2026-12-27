"""Add-ons and the owner split: an add-on renders only when enabled and replaces a same-named core entry, survives
install, refresh and doctor, and goes at uninstall; a manifest from before add-ons warns rather than fails."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from harness.install import harness_install, install_blocks
from harness.targets import adapters, cursor

ROOT = Path(__file__).resolve().parents[1]

# The fixture add-on: one always-on rule, one skill of its own, and a `voice` that replaces the core one.
ADDONS = ROOT / "tests" / "fixtures" / "addons"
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
    assert "The demo add-on voice body." in found[f"{cursor.AGENTS}/pr-resolver.md"][1]


def test_an_enabled_addon_stays_through_install_refresh_and_doctor_and_goes_at_uninstall(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`--addon demo` in a dry run lists its entries and writes nothing; installed, the manifest records it, so a later
    plain install, the refresh and doctor keep and check it like core; uninstall removes its entries."""
    from harness.install import uninstall
    from lib.files import Writes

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
    assert "usage:" in capsys.readouterr().err and not install_blocks.manifest_path(home).exists()
    evil = tmp / "addons" / "evil" / "rules"
    evil.mkdir(parents=True)
    (evil / "personal.mdc").write_text('---\ndescription: "Mine"\nalwaysApply: true\n---\n', encoding="utf-8")
    with pytest.raises(ValueError, match="rules/personal.mdc"):
        harness_install.entries(ROOT, home, ["evil"], tmp / "addons")
    harness_install.save(home, {"version": 1, "rendered": [".claude/skills/stale"]})
    warnings = harness_install.diff(ROOT, home, tmp / "addons")[1]
    assert len(warnings) == 1 and "`evil` add-on" in warnings[0] and "rules/personal.mdc" in warnings[0], warnings


def test_a_manifest_recording_a_disabled_addons_entries_warns_and_only_install_removes_them(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An install from before add-ons recorded entries that now come only from an add-on it does not enable: doctor and
    refresh print one warning naming the add-on and the install flag, in place of a line per entry, and remove nothing;
    install, dry or not, prints the warning first, then names the add-on on each entry it removes. For the owner
    add-on, doctor gives a WARN and no FAIL, and `diff` exits 0."""
    from lib.files import Writes
    from scripts.maintenance.doctor_checks import check_harness_files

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
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)

    before = addon_home(tmp / "pre-addon")
    harness_install.apply(ROOT, before)
    manifest = harness_install.load(before)
    owner_only = set(harness_install.entries(ROOT, before, ["owner"])) - set(harness_install.entries(ROOT, before))
    manifest["rendered"] = sorted({*manifest["rendered"], *owner_only})  # what an install before the move recorded
    harness_install.save(before, manifest)
    checked = check_harness_files(before, ROOT)
    assert [line.level for line in checked] == ["ok", "WARN"] and "`owner` add-on" in checked[1].text, checked
    capsys.readouterr()
    assert harness_install.main(["diff", str(before), str(ROOT)]) == 0
    assert capsys.readouterr().out.startswith("warning: ")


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
    (said,) = harness_install.missing_addons(ROOT, home, addons_root=addons)
    assert said.startswith(f"add-on demo is enabled but {addons / 'demo'} is missing: restore the folder"), said
    problems, warnings = harness_install.diff(ROOT, home, addons_root=addons)
    assert warnings == [said] and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert harness_install.refresh(home, addons_root=addons)[1] == [said]
    lines = harness_install.apply(ROOT, home, addons_root=addons)
    assert f"  WARNING: {said}" in lines and not [line for line in lines if "removed" in line], lines
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES) and set(harness_install.load(home)["rendered"]) >= DEMO_ENTRIES
