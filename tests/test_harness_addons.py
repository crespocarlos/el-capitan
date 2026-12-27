"""The add-ons: they render only when enabled and replace a same-named core entry, survive install, refresh and doctor,
and go at uninstall; a manifest from an earlier layout keeps its yes, or warns rather than fails. install.sh's question
is in `hooks/fixtures/install.sh`."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from harness.install import harness_install, install_blocks
from harness.targets import adapters, cursor

ROOT = Path(__file__).resolve().parents[1]

# The fixture add-ons: one always-on rule, one skill of its own, and a `voice` that replaces the core one.
DEMO = ROOT / "tests" / "fixtures" / "addon"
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
    """With the add-ons off nothing of the fixture renders; on, its rule and skill render once each, its rule is always
    on, and its `voice` replaces the core one wherever a skill is linked or preloaded."""
    home = addon_home(tmp)
    plain = harness_install.entries(ROOT, home, addon=DEMO)
    assert not DEMO_ENTRIES & set(plain) and plain[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "skills" / "voice")
    found = harness_install.entries(ROOT, home, True, DEMO)
    assert set(found) - set(plain) == DEMO_ENTRIES
    assert found[f"{adapters.SKILLS}/voice"][1] == str(DEMO / "skills" / "voice")
    assert found[".claude/el-capitan/demo.md"][1] == str(DEMO / "rules" / "demo.mdc")
    assert "<!-- demo.mdc -->\n# Demo add-on rule" in found[adapters.ALWAYS_ON][1]
    assert "@~/.claude/el-capitan/demo.md" in install_blocks.global_rule_imports(ROOT, [DEMO])
    assert "The demo add-on voice body." in found[f"{cursor.AGENTS}/pr-resolver.md"][1]


def test_an_enabled_addon_stays_through_install_refresh_and_doctor_and_goes_at_uninstall(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A yes in a dry run lists the entries and writes nothing; installed, the manifest records it, so a later install
    that asked nobody, the refresh and doctor keep and check them like core; uninstall removes them."""
    from harness.install import uninstall
    from lib.files import Writes

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, Writes(dry=True), True, DEMO)
    assert f"link {home / adapters.SKILLS / 'demo-skill'} -> {DEMO / 'skills' / 'demo-skill'}" in capsys.readouterr().out
    assert not (home / adapters.SKILLS).exists()
    harness_install.apply(ROOT, home, answer=True, addon=DEMO)
    harness_install.apply(ROOT, home, addon=DEMO)
    manifest = harness_install.load(home)
    assert manifest["addon"] is True and set(manifest["rendered"]) >= DEMO_ENTRIES
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    assert harness_install.refresh(home, DEMO) == (0, [])
    assert harness_install.diff(ROOT, home, DEMO) == ([], [])
    uninstall.remove_rendered(ROOT, home, manifest, {str(ROOT)}, [], "removed", dry_run=False)
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)


def test_a_no_removes_the_addon_entries_and_is_remembered(tmp: Path) -> None:
    """A no after a yes removes each entry with the reason and no warning, restores core's `voice`, and stays the answer
    of a later install that asked nobody."""
    home = addon_home(tmp)
    harness_install.apply(ROOT, home, answer=True, addon=DEMO)
    lines = harness_install.apply(ROOT, home, answer=False, addon=DEMO)
    assert len([line for line in lines if line.endswith(": the add-ons are off")]) == len(DEMO_ENTRIES), lines
    assert not [line for line in lines if "add-on" in line and "WARNING" in line], lines
    harness_install.apply(ROOT, home, addon=DEMO)
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)
    assert (home / adapters.SKILLS / "voice").readlink() == ROOT / "skills" / "voice"


@pytest.mark.parametrize("legacy,on", [(["owner"], True), (["mine", "owner"], True), (["mine"], False)])
def test_an_earlier_manifests_named_addons_carry_over_only_for_owner(tmp: Path, legacy: list[str], on: bool) -> None:
    """`addons/owner` became `addon/`, so its name is a yes; another name was a folder `addon/` does not hold, and must
    not turn the maintainer's files on."""
    home = addon_home(tmp)
    harness_install.save(home, {"version": 1, "addons": legacy})
    harness_install.apply(ROOT, home, addon=DEMO)
    manifest = harness_install.load(home)
    assert manifest["addon"] is on and "addons" not in manifest
    assert os.path.lexists(home / ".claude/skills/demo-skill") is on


def test_an_addon_replacing_the_hard_constraints_is_refused(tmp: Path) -> None:
    """`rules/core.mdc` among the add-ons is refused, since it would replace core's precedence and hard constraints;
    with the add-ons off, it is a warning."""
    home, evil = addon_home(tmp), tmp / "addon"
    (evil / "rules").mkdir(parents=True)
    (evil / "rules" / "core.mdc").write_text('---\ndescription: "Mine"\nalwaysApply: true\n---\n', encoding="utf-8")
    with pytest.raises(ValueError, match="rules/core.mdc"):
        harness_install.entries(ROOT, home, True, evil)
    harness_install.save(home, {"version": 1, "rendered": [".claude/skills/stale"]})
    warnings = harness_install.diff(ROOT, home, evil)[1]
    assert len(warnings) == 1 and "rules/core.mdc" in warnings[0], warnings


def test_the_core_rule_loads_before_an_addon_rule_that_sorts_ahead_of_it(tmp: Path) -> None:
    (tmp / "rules").mkdir()
    (tmp / "rules" / "a.mdc").write_text("---\nalwaysApply: true\n---\n", encoding="utf-8")
    assert adapters.always_on(ROOT, [tmp]) == ["core", "a"]


def test_a_manifest_recording_addon_entries_with_no_answer_warns_and_only_install_removes_them(tmp: Path) -> None:
    """An install from before add-ons recorded entries that now come only from the add-ons, with no answer: doctor (a WARN,
    no FAIL) and refresh print one warning in place of a line per entry and remove nothing; an install that asked nobody,
    dry or not, prints the warning first, then each entry it removes."""
    from lib.files import Writes
    from scripts.maintenance.doctor_checks import check_harness_files

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, answer=True, addon=DEMO)
    manifest = harness_install.load(home)
    del manifest["addon"]
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    problems, warnings = harness_install.diff(ROOT, home, DEMO)
    assert len(warnings) == 1 and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert harness_install.refresh(home, DEMO)[1] == warnings
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)
    for fs, verb in ((Writes(dry=True), "would remove"), (Writes(), "removed")):
        lines = harness_install.apply(ROOT, home, fs, addon=DEMO)
        named = [line for line in lines if line.endswith(": the add-ons are off")]
        assert lines[0] == f"  WARNING: {warnings[0]}" and len(named) == len(DEMO_ENTRIES), lines
        assert all(line.startswith(f"  {verb} ~/") for line in named) and not [line for line in lines if "no adapter renders it" in line], lines
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)

    before = addon_home(tmp / "pre-addon")
    harness_install.apply(ROOT, before)
    manifest = harness_install.load(before)
    addon_only = set(harness_install.entries(ROOT, before, True)) - set(harness_install.entries(ROOT, before))
    manifest["rendered"] = sorted({*manifest["rendered"], *addon_only})  # what an install before the move recorded
    harness_install.save(before, manifest)
    assert [line.level for line in check_harness_files(before, ROOT)] == ["ok", "WARN"]


def test_enabled_addons_whose_folder_is_empty_warn_and_keep_their_entries(tmp: Path) -> None:
    """The manifest enables add-ons the checkout no longer holds: install, refresh and doctor each give one warning
    naming the folder, in place of a line per entry, and install removes none of the entries."""
    addon = tmp / "addon"
    shutil.copytree(DEMO, addon)
    home = addon_home(tmp)
    harness_install.apply(ROOT, home, answer=True, addon=addon)
    manifest = harness_install.load(home)
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    shutil.rmtree(addon)
    addon.mkdir()
    (said,) = harness_install.missing_addon(ROOT, home, addon=addon)
    assert str(addon) in said
    problems, warnings = harness_install.diff(ROOT, home, addon)
    assert warnings == [said] and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert harness_install.refresh(home, addon)[1] == [said]
    lines = harness_install.apply(ROOT, home, addon=addon)
    assert f"  WARNING: {said}" in lines and not [line for line in lines if "removed" in line], lines
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES) and set(harness_install.load(home)["rendered"]) >= DEMO_ENTRIES
