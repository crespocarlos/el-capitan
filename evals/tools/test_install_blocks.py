#!/usr/bin/env python3
"""What install.sh writes into the harness config, and `crew-doctor.py`'s check of it.

The block helpers are `crew.harness.install_blocks`, the module install.sh runs, so a change that breaks
idempotency, removal or user prose fails here first. The permission rules (the claude-code manifest's) must not let an
allow rule shadow an ask rule (the outcome would depend on evaluation order), gate commands must prompt, and the
settings merge of the claude-code adapter's fragment retires a rule an earlier install added and the fragment dropped
while keeping the user's own. The doctor runs against a fake HOME installed by install.sh, with a fake `gh` first on
PATH.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from cli_runner import load as cli_load
from cli_runner import run as cli

from crew.harness import adapters, claude_code, harness_install, install_blocks, mcp_roles, uninstall
from crew.harness.claude_code import import_problems
from crew.tools.crew_tool import VERBS, Access

# The fixture installs into a fake HOME: more than the suite's 60 s per test on a loaded runner.
pytestmark = pytest.mark.timeout(300)
PROJECT = Path(__file__).resolve().parents[2]
INSTALL = PROJECT / "install.sh"
OUTWARD = ("git push", "gh pr create")  # each push and PR creation asks the owner (crew_task_ship, crew_review_close)
MERGE = [sys.executable, "-m", "crew.harness.merge_claude_settings"]
# The install record's unmerge of one settings file (argv: the file, the manifest, the fragment), as uninstall runs it.
UNMERGE = ("import json, sys; from crew.harness import settings_record as m; d = json.load(open(sys.argv[1])); "
           "r = next(v for k, v in json.load(open(sys.argv[2])).items() if k.startswith('claude_settings')); ")
DOCTOR = PROJECT / "src" / "crew" / "scripts" / "crew_doctor.py"
MEMORY = "<!-- el-capitan:memory -->\nMEMORY\n<!-- /el-capitan:memory -->"
IMPORTS = "<!-- el-capitan:imports -->\n@~/.claude/el-capitan/x.md\n<!-- /el-capitan:imports -->"
SEEDED = "# a\n\n<!-- el-capitan:memory -->\nstale\n<!-- /el-capitan:memory -->\n\n# b\n"


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def fragment(tmp: Path) -> Path:
    """The claude-code adapter's settings fragment, the source install merges, written to a file."""
    path = tmp / "fragment.json"
    path.write_text(claude_code.render(PROJECT, tmp)[".claude/settings.json"][1], encoding="utf-8")
    return path


def test_managed_blocks() -> None:
    blocks = install_blocks
    upsert, remove = blocks.upsert, blocks.remove
    once = upsert("# notes\n", "memory", MEMORY)
    check("a block is appended to a file without one, keeping its text",
          "<!-- el-capitan:memory -->" in once and "# notes" in once)
    first = upsert(SEEDED, "memory", MEMORY)
    again = upsert(first, "memory", MEMORY)
    check("upsert replaces a stale block, keeps the text around it, is idempotent, and grows no blank lines",
          first == again == upsert(again, "memory", MEMORY) and "stale" not in first and "# a" in first
          and "# b" in first and not first.endswith("\n\n\n"), repr(first))
    both = upsert(upsert(SEEDED, "memory", MEMORY), "imports", IMPORTS)
    check("two blocks coexist and the two-block document is idempotent",
          "<!-- el-capitan:memory -->" in both and "@~/.claude/el-capitan/x.md" in both
          and upsert(upsert(both, "memory", MEMORY), "imports", IMPORTS) == both)
    removed = remove(remove(both, "memory"), "imports")
    check("removing both blocks gives back the text around them", removed == "# a\n\n# b", repr(removed))


def test_rule_imports_follow_always_apply(tmp: Path) -> None:
    """The global imports block lists the rules marked `alwaysApply: true`, `personal` first and the rest sorted; the
    project CLAUDE.md is not read."""
    rule_dir = tmp / "rules"
    rule_dir.mkdir()
    for stem, always in (("b-on", "true"), ("personal", "true"), ("a-on", "true"), ("off", "false")):
        (rule_dir / f"{stem}.mdc").write_text(f"---\ndescription: \"r\"\nalwaysApply: {always}\n---\n", encoding="utf-8")
    (tmp / ".claude").mkdir()
    (tmp / ".claude/CLAUDE.md").write_text("@~/.claude/el-capitan/off.md\n", encoding="utf-8")

    def imported() -> list[str]:
        generated = install_blocks.global_rule_imports(tmp)
        check("the block is fenced", not generated or (generated.startswith("<!-- el-capitan:imports -->")
                                                       and generated.endswith("<!-- /el-capitan:imports -->")), generated)
        return re.findall(r"^@(\S+)$", generated, re.M)

    check("only the always-on rules are imported, personal first, whatever the project file names",
          imported() == ["~/.claude/el-capitan/personal.md", "~/.claude/el-capitan/a-on.md", "~/.claude/el-capitan/b-on.md"], imported())
    (rule_dir / "off.mdc").write_text("---\ndescription: \"r\"\nalwaysApply: true\n---\n", encoding="utf-8")
    (rule_dir / "a-on.mdc").write_text("---\ndescription: \"r\"\nalwaysApply: false\n---\n", encoding="utf-8")
    after = ["~/.claude/el-capitan/personal.md", "~/.claude/el-capitan/b-on.md", "~/.claude/el-capitan/off.md"]
    check("flipping alwaysApply adds and removes an import", imported() == after, imported())
    (tmp / ".claude/CLAUDE.md").unlink()
    check("the project file's absence changes nothing", imported() == after, imported())


def broken_claude_md(blocks: ModuleType) -> str:
    """The file an older install left: a marker mentioned in prose became the block start, opening a code span."""
    imports = blocks.global_rule_imports(PROJECT)
    return f"# Shared rules\n\nRule imports are managed: `install.sh` writes the `{imports}\n{blocks.MEMORY}\n"


def test_block_marker_in_prose(tmp: Path) -> None:
    """A marker counts only at the start of a line; install repairs the older mid-line block once, with a backup."""
    blocks, home = install_blocks, tmp / "home"
    prose = "Install writes the `<!-- el-capitan:memory -->` block.\n"
    check("a marker in prose is not a block, so the block is appended after it",
          blocks.upsert(prose, "memory", MEMORY) == prose + "\n" + MEMORY + "\n")
    for target in re.findall(r"^@~/(\S+)$", blocks.global_rule_imports(PROJECT), re.M):
        (home / target).parent.mkdir(parents=True, exist_ok=True)
        (home / target).write_text("rule\n", encoding="utf-8")
    claude = home / ".claude/CLAUDE.md"
    claude.parent.mkdir(exist_ok=True)
    claude.write_text(broken_claude_md(blocks), encoding="utf-8")
    blocks.install(home, PROJECT)
    repaired = claude.read_text(encoding="utf-8")
    backups = list(claude.parent.glob("CLAUDE.md.bak.*"))
    check("install repairs it with one backup of the original, and its imports load",
          len(backups) == 1 and backups[0].read_text() == broken_claude_md(blocks)
          and "Rule imports are managed" in repaired and import_problems(home, PROJECT) == [], repaired)
    blocks.install(home, PROJECT)
    check("a second install changes nothing and writes no backup",
          claude.read_text() == repaired and len(list(claude.parent.glob("CLAUDE.md.bak.*"))) == 1)
    (home / ".claude/el-capitan/personal.md").unlink()
    check("an import naming a missing file is reported",
          import_problems(home, PROJECT) == ["@~/.claude/el-capitan/personal.md names a missing file"])


def test_install_backups_keep_the_original_and_the_newest(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Install prunes only its own epoch backups, ordered by epoch, to the oldest (the pre-install original) and the
    newest, saying so; every other `.bak.` file stays; the new one is stamped above a future epoch (clock skew) and
    survives; a reinstall that would back up the newest backup's text writes none."""
    blocks = install_blocks

    def names(directory: Path) -> set[str]:
        return {old.name for old in directory.glob("settings.json.bak.*")}

    mixed = tmp / "mixed" / "settings.json"
    mixed.parent.mkdir()
    foreign = {f"settings.json.bak.{suffix}" for suffix in ("1", "113122", "20261122112622", "orig")}
    for name in foreign | {f"settings.json.bak.{stamp}" for stamp in (1700000000, 1700000001, 1700000002, 1700000003)}:
        (mixed.parent / name).write_text(name)
    added = blocks.backup(mixed, "{}")
    check("only epoch backups are pruned; digit and .orig foreign files stay",
          names(mixed.parent) == foreign | {"settings.json.bak.1700000000", "settings.json.bak.1700000003", added.name},
          names(mixed.parent))
    check("install says what it removed", f"removed 2 older backups of {mixed}" in capsys.readouterr().out)
    check("an identical reinstall writes no backup", blocks.backup(mixed, "{}") == added and added.name in names(mixed.parent))

    shuffled = tmp / "shuffled" / "settings.json"
    shuffled.parent.mkdir()
    # the newest epoch has the oldest mtime, as after a copy that resets times in reverse
    for mtime, stamp in enumerate((1700000003, 1700000002, 1700000001, 1700000000), start=1):
        old = shuffled.parent / f"settings.json.bak.{stamp}"
        old.write_text(str(stamp))
        os.utime(old, (mtime, mtime))
    added = blocks.backup(shuffled, "{}")
    check("shuffled mtimes do not change which epoch is kept as the original",
          names(shuffled.parent) == {"settings.json.bak.1700000000", "settings.json.bak.1700000003", added.name},
          names(shuffled.parent))

    skewed = tmp / "skewed" / "settings.json"
    skewed.parent.mkdir()
    for stamp in (1700000000, 1700000001, 10**10, 10**10 + 5):
        (skewed.parent / f"settings.json.bak.{stamp}").write_text(str(stamp))
    added = blocks.backup(skewed, "{}")
    check("a future-skewed epoch stamps the new backup above it and the new backup survives",
          added.name == f"settings.json.bak.{10**10 + 6}" and added.exists()
          and names(skewed.parent) == {"settings.json.bak.1700000000", f"settings.json.bak.{10**10 + 5}", added.name},
          names(skewed.parent))


def command_of(rule: str) -> str | None:
    """The command a `Bash(<command> *)` rule names (it may contain spaces), or None for a non-Bash rule."""
    if not rule.startswith("Bash(") or not rule.endswith(")"):
        return None
    body = rule[len("Bash("):-1]
    return body[:-2] if body.endswith(" *") else body.rstrip(":*")


def pre_approves_outward(command: str) -> bool:
    """A rule's command covers a push or a PR creation: it names one, or a prefix of one (`git`, `gh pr`)."""
    return any(outward.startswith(command) or command.startswith(outward) for outward in OUTWARD)


@pytest.mark.parametrize("rule, outward", [
    ("Bash(git push *)", True), ("Bash(gh pr create --repo *)", True),
    ("Bash(git *)", True), ("Bash(gh *)", True), ("Bash(gh pr *)", True),
    ("Bash(git commit *)", False), ("Bash(gh pr view *)", False),
])
def test_outward_rule_detection(rule: str, outward: bool) -> None:
    assert pre_approves_outward(command_of(rule) or "") is outward


def test_permission_rules() -> None:
    permissions = adapters.manifest("claude-code")["permissions"]
    allow_rules, ask_rules = permissions.get("allow", []), permissions.get("ask", [])
    allow = [c for c in map(command_of, allow_rules) if c]
    ask = [c for c in map(command_of, ask_rules) if c]
    check("the config has an allow list, and no ask rule uses the literal-colon form",
          bool(allow) and not any(":" in c.split(" ")[0] for c in ask), ask_rules)
    shadowed = [(a, s) for s in ask for a in allow if a.startswith(s) or s.startswith(a)]
    check("no allow rule shadows an ask rule", not shadowed, shadowed)
    check("an ask rule on a task directory targets a file, not its whole tree",
          all(not r.endswith("/**") for r in ask_rules if ".agent/tasks" in r), ask_rules)
    ops = {rule.removeprefix("mcp__crew-ops__") for rule in allow_rules if rule.startswith("mcp__crew-ops")}
    check("no crew script is allowed: the read server and named ops tools are, never the whole ops server",
          not [c for c in allow if "agent/bin" in c] and "mcp__crew" in allow_rules and "mcp__crew-ops" not in allow_rules, allow_rules)
    tier = {access: {f"crew_{verb.replace('-', '_')}" for verb, (_, given) in VERBS.items() if given == access} for access in Access}
    check("every ops verb is classified: the allowlist names the routine tier, OWNER_ONLY the gated one",
          (ops, set(adapters.OWNER_ONLY)) == (tier[Access.ROUTINE], tier[Access.GATED]), (ops, adapters.OWNER_ONLY))
    outward = [c for c in allow if pre_approves_outward(c)]
    check("nothing that pushes or opens a PR is pre-approved", not outward, outward)
    check("hook fixtures are allowed without elevation", any("fixtures" in c for c in allow), allow)
    broad = {"Bash(~/.agent/bin/*)", "Bash(python3 *)", "Bash(node *)", "Bash(npx *)", "Bash(chmod *)"}
    broad &= set(allow_rules)
    prefixes = ("Bash(R=", "Bash(V=", "Bash(T=", "Bash(P=", "Bash(OUT=", "Bash(REVIEW_ROOT=")
    hidden = [r for r in allow_rules if r.startswith(prefixes) or (command_of(r) or "").endswith("=*")]
    check("no allow rule skips the command check or hides it behind an assignment",
          not broad and not hidden, (broad, hidden))


def test_project_settings_register_no_hooks(tmp: Path) -> None:
    """Claude Code and Cursor load the checkout's `.claude/settings.json` as project settings, and Cursor runs a hook
    each file registers, so it holds no hooks; its other keys are the adapter's fragment's, which install merges."""
    project = json.loads((PROJECT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    template = json.loads(fragment(tmp).read_text(encoding="utf-8"))
    check("the project settings register no hooks", "hooks" not in project, sorted(project))
    check("the project settings keep the template's other keys",
          project == {key: value for key, value in template.items() if key != "hooks"}, sorted(project))


def test_settings_merge(tmp: Path) -> None:
    """The installer retires the ask rules on task specs an earlier install recorded and the template dropped (the file
    guard's status rule holds a Status move), and keeps the user's own rules."""
    spec_rules = ["Write(~/.agent/tasks/*/SPEC.md)", "Edit(~/.agent/tasks/*/SPEC.md)"]
    user = {"permissions": {"allow": ["Bash(git *)", "Bash(my-own *)"],
                            "ask": [*spec_rules, "Edit(~/.agent/tasks/**)", "Edit(~/.claude/**)"]},
            "hooks": {}}
    home, dest = tmp / "home", tmp / "home" / "cfg" / "settings.json"
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps(user), encoding="utf-8")
    section = f"claude_settings:{dest.parent}"
    (home / ".agent").mkdir()
    manifest = {"version": 1, section: {"rules": {"ask": spec_rules}}}
    (home / ".agent/install-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    files = {path: path.read_text(encoding="utf-8") for path in (dest, home / ".agent/install-manifest.json")}
    dry = subprocess.run([*MERGE, str(fragment(tmp)), "--dry-run", str(dest), "--manifest", str(home)],
                         capture_output=True, text=True)
    check("a dry run, its flag anywhere, says what it would retire and write, and changes nothing",
          dry.returncode == 0 and "would retire ask rule" in dry.stdout and f"[dry-run] write {dest}" in dry.stdout
          and all(path.read_text(encoding="utf-8") == text for path, text in files.items())
          and not any(dest.parent.glob("*.bak.*")), (dry.stdout[-300:], dry.stderr[-200:]))
    result = subprocess.run([*MERGE, str(fragment(tmp)), str(dest), "--manifest", str(home)],
                            capture_output=True, text=True)
    merged = json.loads(dest.read_text(encoding="utf-8"))["permissions"]
    recorded = json.loads((home / ".agent/install-manifest.json").read_text(encoding="utf-8"))[section]
    check("the merge retires the recorded ask rules, forgets them, and keeps the user's own rules",
          result.returncode == 0 and merged["ask"] == ["Edit(~/.agent/tasks/**)", "Edit(~/.claude/**)"]
          and "Bash(my-own *)" in merged["allow"] and not recorded.get("rules", {}).get("ask"),
          (result.stderr[-200:], merged, recorded))


def test_settings_merge_task_directory(tmp: Path) -> None:
    """The task directory, written as an absolute path under HOME, and its Edit rule are merged beside the
    user's own; the unmerge of the record takes back only them."""
    home, dest = tmp / "home", tmp / "home" / "cfg" / "settings.json"
    dest.parent.mkdir(parents=True)
    before = {"permissions": {"allow": ["Bash(my-own *)"], "additionalDirectories": ["~/mine"]}}
    dest.write_text(json.dumps(before), encoding="utf-8")
    merged = subprocess.run([*MERGE, str(fragment(tmp)), str(dest), "--manifest", str(home)],
                            capture_output=True, text=True, env={**os.environ, "HOME": str(home)})
    permissions = json.loads(dest.read_text(encoding="utf-8"))["permissions"]
    unmerge = UNMERGE + "print(json.dumps(m.unmerge(d, r, json.load(open(sys.argv[3])), print)['permissions']))"
    undone = subprocess.run([sys.executable, "-c", unmerge, str(dest), str(home / ".agent/install-manifest.json"),
                             str(fragment(tmp))], capture_output=True, text=True)
    check("both keys merged beside the user's directory, and uninstall leaves only the user's",
          merged.returncode == 0 and permissions["additionalDirectories"] == ["~/mine", f"{home}/.agent/tasks", f"{home}/.agent/reviews"]
          and "Edit(~/.agent/tasks/**)" in permissions["allow"] and undone.returncode == 0
          and json.loads(undone.stdout.splitlines()[-1]) == before["permissions"],
          (merged.stderr[-300:], permissions, undone.stdout[-300:], undone.stderr[-300:]))


@pytest.mark.parametrize("case, before, flag, after", [
    ("the key is written only with --auto-memory-off", {}, True, False),
    ("without the flag nothing is written", {}, False, None),
    ("a user's own true is kept", {"autoMemoryEnabled": True}, True, True),
    ("a user's own false is kept", {"autoMemoryEnabled": False}, True, False),
])
def test_settings_merge_auto_memory(tmp: Path, case: str, before: dict, flag: bool, after: object) -> None:
    """The merge writes `autoMemoryEnabled: false` only on request and never over a user's value; the unmerge of
    the install's record takes back only the false it added."""
    home, dest = tmp / "home", tmp / "home" / "cfg" / "settings.json"
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps(before), encoding="utf-8")
    flags = ["--auto-memory-off"] if flag else []
    merged = subprocess.run([*MERGE, str(fragment(tmp)), str(dest), "--manifest", str(home), *flags],
                            capture_output=True, text=True)
    value = json.loads(dest.read_text(encoding="utf-8")).get("autoMemoryEnabled")
    unmerge = UNMERGE + "print(json.dumps(m.unmerge(d, r, json.load(open(sys.argv[3])), print).get('autoMemoryEnabled')))"
    undone = subprocess.run([sys.executable, "-c", unmerge, str(dest), str(home / ".agent/install-manifest.json"),
                             str(fragment(tmp))], capture_output=True, text=True)
    check(f"{case}: merged as expected, and uninstall leaves the user's value",
          (merged.returncode, value, undone.returncode) == (0, after, 0)
          and json.loads(undone.stdout.splitlines()[-1]) == before.get("autoMemoryEnabled"),
          (merged.stderr[-300:], value, undone.stdout, undone.stderr[-300:]))


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One HOME install.sh installed into, with a second config dir `~/.claude-work` whose `skills` is a real directory,
    and a skill of the user's own in `~/.claude/skills`; each doctor case copies it, and every xdist worker of the run
    shares it (the first to take the lock installs), so install.sh runs once per run."""
    base = tmp_path_factory.getbasetemp()
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base  # the run's directory, above each worker's
    home = shared / "installed" / "home"
    with (shared / "installed.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (home.parent / "done").exists():
            shutil.rmtree(home.parent, ignore_errors=True)
            (home / ".claude-work" / "skills").mkdir(parents=True)
            (home / ".claude" / "skills" / "my-notes").mkdir(parents=True)
            (home / ".claude" / "skills" / "my-notes" / "SKILL.md").write_text("---\nname: my-notes\n---\n", encoding="utf-8")
            env ={**{k: v for k, v in os.environ.items() if not k.startswith("CREW_")}, "HOME": str(home),
                   "CLAUDE_CONFIG_DIR": str(home / ".claude-work")}
            done = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True, env=env)
            assert done.returncode == 0, done.stderr[-400:]
            (home.parent / "done").touch()
    return home


def copy_install(installed: Path, home: Path) -> None:
    """A copy of the install whose manifest and links name the copy's directories, not the original's. The venv, which
    no case damages and whose launchers name the original's interpreter anyway, is linked rather than copied."""
    shutil.copytree(installed, home, symlinks=True, ignore=lambda top, _: ["venv"] if Path(top) == installed / ".agent" else [])
    links = [Path(top) / name for top, dirs, files in os.walk(home) for name in dirs + files
             if (Path(top) / name).is_symlink()]
    for link in links:
        target = os.readlink(link)
        if target.startswith(str(installed) + os.sep):
            link.unlink()
            link.symlink_to(str(home) + target[len(str(installed)):])
    (home / ".agent" / "venv").symlink_to(installed / ".agent" / "venv")
    for name in (".agent/install-manifest.json", ".claude.json", ".cursor/mcp.json", ".codex/config.toml"):  # MCP servers name the launcher
        path = home / name
        path.write_text(path.read_text(encoding="utf-8").replace(str(installed), str(home)), encoding="utf-8")


def doctor(home: Path) -> tuple[int, list[tuple[str, str]]]:
    """The exit code and the (area, text) of each FAIL line; tools and gh are left out (they depend on the machine)."""
    done = cli(DOCTOR, "--offline", env={"HOME": str(home), "CREW_MEMORY_DIR": None})
    fails = [tuple(line.split(None, 2)[1:]) for line in done.stdout.splitlines() if line.split()[:1] == ["FAIL"]]
    return done.returncode, [(area, text) for area, text in fails if area not in ("tools", "gh")]


def edit_json(path: Path, change: Callable[[dict], None]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def unmatch(data: dict) -> None:
    for entry in data["hooks"]["PreToolUse"]:
        entry["matcher"] = "NoSuchTool"


def drop_guard(data: dict) -> None:
    del data["hooks"]["beforeShellExecution"]


def drop_claude_guard(data: dict) -> None:
    for entry in data["hooks"]["PreToolUse"]:
        entry["hooks"] = [hook for hook in entry["hooks"] if "PreToolUse" not in hook["command"]]


def tilde_hook(home: Path) -> None:
    edit_json(home / ".claude/settings.json", lambda data: data["hooks"]["Stop"].append(
        {"hooks": [{"type": "command", "command": "bash ~/.claude/hooks/tilde-gone.sh"}]}))


CURSOR_HOOKS = ".cursor/hooks.json"


def over_limit(home: Path) -> None:
    (home / ".agent" / "config.json").write_text(json.dumps({"doctor": {"tasks_mb": 0}}), encoding="utf-8")
    (home / ".agent" / "tasks" / "t").mkdir(parents=True)
    (home / ".agent" / "tasks" / "t" / "SPEC.md").write_text("x" * 2000, encoding="utf-8")


def telemetry(home: Path) -> None:
    (home / ".agent" / "telemetry").mkdir()
    (home / ".agent" / "telemetry" / "raw.jsonl").write_text('{"command": "x"}\n', encoding="utf-8")


STALE_BLOCK = "<!-- el-capitan:memory -->\nx\n<!-- /el-capitan:memory -->\n"
BAD_CONFIG = '{"gc": {"artifact_days": 1}}'


@pytest.mark.parametrize("case, damage, area, text", [
    ("fresh install", lambda home: None, None, None),
    ("broken link", lambda home: (home / ".claude/el-capitan/gone.md").symlink_to(PROJECT / "rules/gone.mdc"),
     "links", "gone.md"),
    ("edited block", lambda home: (home / ".claude/CLAUDE.md").write_text(STALE_BLOCK),
     "blocks", "CLAUDE.md memory block stale"),
    ("imports in a code span", lambda home: (home / ".claude/CLAUDE.md").write_text(broken_claude_md(install_blocks)),
     "imports", "inside a code span or fence"),
    ("a hook rule edited after install", lambda home: (home / ".agent/hooks/guard/shell.sh").write_text("exit 0\n"),
     "harness", "~/.agent/hooks/guard/shell.sh differs from its render"),
    ("missing script, ~/ form", tilde_hook,
     "hooks", "Claude Code (~/.claude): registered hook scripts are missing: ~/.claude/hooks/tilde-gone.sh"),
    ("missing hook in the second config dir",
     lambda home: edit_json(home / ".claude-work/settings.json", drop_claude_guard),
     "hooks", "Claude Code (~/.claude-work): "),
    ("second config dir without agents", lambda home: (home / ".claude-work/agents").unlink(),
     "links", "~/.claude-work: not linked to ~/.claude: agents"),
    ("wrong matcher", lambda home: edit_json(home / ".claude/settings.json", unmatch),
     "hooks", "missing or different PreToolUse Bash"),
    ("a Cursor registration missing", lambda home: edit_json(home / CURSOR_HOOKS, drop_guard),
     "harness", "~/.cursor/hooks.json does not register el-capitan's hooks as rendered"),
    ("over-limit state", over_limit, "state", "tasks 0.0 MB (limit 0 MB); crew gc"),
    ("telemetry", telemetry, "state", "crew-task.py gc --only telemetry --apply"),
    ("bad config", lambda home: (home / ".agent/config.json").write_text(BAD_CONFIG), "config", "artifact_days"),
    ("a rendered agent stale after a config change",
     lambda home: (home / ".agent/config.json").write_text(json.dumps({"mcp": {"docs": ["docs-a"]}})),
     "harness", "reviewer-adversarial.md differs from its render"),
])
def test_doctor(installed: Path, tmp: Path, case: str, damage: Callable[[Path], object],
                area: str | None, text: str | None) -> None:
    """A fresh install is healthy; each damage is one FAIL line naming it, the other checks still run, exit 1."""
    home = tmp / "home"
    copy_install(installed, home)
    damage(home)
    code, fails = doctor(home)
    if area is None:
        check(case, fails == [], fails)
        return
    check(f"{case}: one FAIL line names it, the exit is 1",
          code == 1 and any(a == area and text in t for a, t in fails), (code, fails))
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("CREW_")}, "HOME": str(home)}
    real = subprocess.run([str(home / ".agent/bin/crew-doctor.py"), "--offline"],
                          capture_output=True, text=True, env=env)
    check(f"{case}: the installed command, run as a process, exits 1", real.returncode == 1, real.stdout[-600:])


WANTED = {"docs": ["docs-a", "docs-b"], "code_search": ["search-x"]}


def servers(*names: str, **projects: dict) -> str:
    """An MCP config: `names` at user level, and each project path's entry (its own keys as given)."""
    return json.dumps({"mcpServers": {name: {} for name in names},
                       "projects": {f"@TMP@/w/{key}": value for key, value in projects.items()}})


def own(*names: str) -> dict:
    """A projects entry holding its own servers."""
    return {"mcpServers": {name: {} for name in names}}


def origin(url: str, *paths: str) -> dict[str, str]:
    """A git config whose `remote.origin.url` is `url` in each path; CREW is the remote the temp task names."""
    return {f"{path}/.git/config": f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {url}\n' for path in paths}


def plugin(*installs: dict, **others: list) -> dict[str, str]:
    """~/.claude's installed_plugins.json listing the `srch` plugin with these installs, and other plugins by name."""
    named = {f"{name}@mkt": value for name, value in others.items()}
    listing = {"version": 2, "plugins": {"srch@mkt": list(installs), **named}}
    return {"home/.claude/plugins/installed_plugins.json": json.dumps(listing)}


def crew_project(path: str, url: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """A projects entry at `path` that disables docs-a (so a matched project WARNs), its repository's origin at
    `url` (the config one level up for a `/sub` path), and any extra files."""
    entry = {path.removeprefix("w/"): {"disabledMcpServers": ["docs-a"]}}
    return {"home/.claude.json": servers("docs-a", "search-x", **entry), **origin(url, path.removesuffix("/sub")),
            **(extra or {})}


CREW = "git@example.com:o/crew.git"
CREW_WARN = "docs server (docs-a, docs-b) missing for 1 of 1 projects with crew work: /w/"
DOCS, SEARCH = "docs server (docs-a, docs-b)", "code search (search-x)"
PLUGIN_WANTED = {"docs": ["docs-a"], "code_search": ["plugin_srch_srch"]}
PLUGIN_SEARCH = "code search (plugin_srch_srch)"
UNCHECKED = ("note", "servers from claude.ai connectors are not checked")
NONE_NOTE = ("note", "no configured MCP servers in ~/.claude-work: crew agents in sessions on it use text search")
REPO = {"repo/.git/HEAD": "ref\n", **origin(CREW, "repo"),
        "repo/.mcp.json": json.dumps({"mcpServers": {"docs-b": {}, "search-x": {}}})}
# The repo project of the unapproved case: docs-b approved but disabled, search-x never approved.
UNAPPROVED = {"enabledMcpjsonServers": ["docs-b"], "disabledMcpjsonServers": ["docs-b"]}
# (case, files under the temp root (`@TMP@` is that root), `mcp` config (None: invalid), CLAUDE_CONFIG_DIR under it,
#  cwd under it, (level, text) lines that must appear, texts no line may contain). HOME is `home/`, with
#  `home/.claude` and one task whose remote is CREW; every config file is a temp one; the temp root is cut from lines.
MCP_CASES = (
    ("both servers at user level",
     {"home/.claude.json": servers("docs-a", "search-x"), "home/.cursor/mcp.json": servers("docs-b", "search-x")},
     WANTED, None, ".", [("ok", f"Claude Code ~/.claude: {DOCS} at user level"), ("ok", f"Cursor: {SEARCH}")],
     ["WARN"]),
    ("the docs server only in a projects entry",
     {"home/.claude.json": servers("search-x", kibana=own("docs-a"), other={}), **origin(CREW, "w/kibana", "w/other")},
     WANTED, None, ".",
     [("WARN", f"{DOCS} missing for 1 of 2 projects with crew work: /w/other"),
      ("ok", f"{SEARCH} at user level"),
      ("WARN", "Cursor: docs server missing: none of docs-a, docs-b in ~/.cursor/mcp.json")],
     ["/w/kibana"]),
    ("a project without crew work is not checked",
     {"home/.claude.json": servers("docs-a", "search-x", other={"disabledMcpServers": ["docs-a"]}),
      **origin("git@example.com:o/elsewhere.git", "w/other")}, WANTED, None, ".",
     [("ok", f"{DOCS} at user level")], ["WARN Claude", "/w/other"]),
    ("a worktree resolves to its main repository's origin",
     {"home/.claude.json": servers("docs-a", "search-x", wt={"disabledMcpServers": ["docs-a"]}),
      "w/wt/.git": "gitdir: ../main/.git/worktrees/wt\n", "w/main/.git/worktrees/wt/commondir": "../..\n",
      **origin(CREW, "w/main")}, WANTED, None, ".",
     [("WARN", f"{DOCS} missing for 1 of 1 projects with crew work: /w/wt")], []),
    ("an insteadOf rule in ~/.gitconfig rewrites the origin before the match",
     crew_project("w/iof", "crew:crew.git", {"home/.gitconfig": '[url "git@example.com:o/"]\n\tinsteadOf = crew:\n'}),
     WANTED, None, ".", [("WARN", CREW_WARN + "iof")], []),
    ("an origin without the .git suffix matches", crew_project("w/bare", "git@example.com:o/crew"),
     WANTED, None, ".", [("WARN", CREW_WARN + "bare")], []),
    ("an https origin matches the task's ssh remote", crew_project("w/https", "https://example.com/o/crew.git"),
     WANTED, None, ".", [("WARN", CREW_WARN + "https")], []),
    ("a project in a subdirectory reads the repository above it", crew_project("w/up/sub", CREW),
     WANTED, None, ".", [("WARN", CREW_WARN + "up/sub")], []),
    ("a server only in the repo's approved .mcp.json",
     {**REPO, "repo/.cursor/mcp.json": servers("docs-a", "search-x"),
      "home/.claude/settings.json": json.dumps({"enableAllProjectMcpServers": True})}, WANTED, None, "repo",
     [("ok", f"{DOCS} in every project (1)"), ("ok", "Cursor: docs server (docs-a)")], ["WARN"]),
    ("an unapproved or disabled repo server does not count; the primary dir keeps its WARNs",
     {**REPO, "home/.claude.json": json.dumps({"projects": {"@TMP@/repo": UNAPPROVED}})}, WANTED, None, "repo",
     [("WARN", f"{DOCS} missing for 1 of 1 projects with crew work"),
      ("WARN", f"{SEARCH} missing for 1 of 1 projects with crew work")], ["no configured MCP servers"]),
    ("an extra config dir with no configured server gets one note",
     {"home/.claude.json": servers("docs-a", "search-x"), "home/.claude-work/.claude.json": servers()},
     WANTED, "home/.claude-work", ".", [NONE_NOTE], ["WARN Claude"]),
    ("a user-level server disabled in a project",
     {"home/.claude.json": servers("docs-a", "search-x", kibana={"disabledMcpServers": ["docs-a"]}),
      **origin(CREW, "w/kibana")}, WANTED, None, ".",
     [("WARN", f"{DOCS} missing for 1 of 1 projects with crew work: /w/kibana"),
      ("ok", f"{SEARCH} at user level")], []),
    ("a plugin installed at user scope provides its server",
     {"home/.claude.json": servers("docs-a"), **plugin({"scope": "user"})}, PLUGIN_WANTED, None, ".",
     [("ok", f"Claude Code ~/.claude: {PLUGIN_SEARCH} at user level")], ["WARN Claude"]),
    ("a plugin disabled in settings.json provides nothing",
     {"home/.claude.json": servers("docs-a"), **plugin({"scope": "user"}),
      "home/.claude/settings.json": json.dumps({"enabledPlugins": {"srch@mkt": False}})}, PLUGIN_WANTED, None, ".",
     [("WARN", f"Claude Code ~/.claude: {PLUGIN_SEARCH} missing at user level")], []),
    ("no plugins file: the plugin server is missing",
     {"home/.claude.json": servers("docs-a")}, PLUGIN_WANTED, None, ".",
     [("WARN", f"Claude Code ~/.claude: {PLUGIN_SEARCH} missing at user level")], []),
    ("without manifests plugin_a_b_srv belongs to a_b, the longest name, not a",
     {"home/.claude.json": servers("docs-a"), **plugin(a=[{"scope": "user"}], a_b=[{"scope": "user"}]),
      "home/.claude/settings.json": json.dumps({"enabledPlugins": {"a_b@mkt": False}})},
     {"docs": ["docs-a"], "code_search": ["plugin_a_b_srv"]}, None, ".",
     [("WARN", "code search (plugin_a_b_srv) missing at user level")], []),
    ("a manifest names the servers exactly: a prefix match it does not declare is missing",
     {"home/.claude.json": servers("docs-a"), **plugin({"scope": "user", "installPath": "@TMP@/inst"}),
      "inst/.claude-plugin/marketplace.json": json.dumps({"plugins": [{"name": "srch", "mcpServers": {"other": {}}}]})},
     PLUGIN_WANTED, None, ".", [("WARN", f"{PLUGIN_SEARCH} missing at user level")], []),
    ("a project's .claude/settings.json disables a user plugin there",
     {"home/.claude.json": servers("docs-a", kibana={}), **origin(CREW, "w/kibana"), **plugin({"scope": "user"}),
      "w/kibana/.claude/settings.json": json.dumps({"enabledPlugins": {"srch@mkt": False}})}, PLUGIN_WANTED, None, ".",
     [("WARN", f"{PLUGIN_SEARCH} missing for 1 of 1 projects with crew work: /w/kibana")], []),
    ("a project's settings.local.json enables a plugin the user level disabled",
     {"home/.claude.json": servers("docs-a", kibana={}), **origin(CREW, "w/kibana"), **plugin({"scope": "user"}),
      "home/.claude/settings.json": json.dumps({"enabledPlugins": {"srch@mkt": False}}),
      "w/kibana/.claude/settings.local.json": json.dumps({"enabledPlugins": {"srch@mkt": True}})},
     PLUGIN_WANTED, None, ".", [("ok", f"{PLUGIN_SEARCH} in every project (1)")], ["WARN Claude"]),
    ("the docs server missing in a second config dir",
     {"home/.claude.json": servers("docs-a", "search-x"), "home/.claude-work/.claude.json": servers("search-x")},
     WANTED, "home/.claude-work", ".",
     [("ok", f"Claude Code ~/.claude: {DOCS} at user level"),
      ("WARN", f"Claude Code ~/.claude-work: {DOCS} missing at user level"),
      ("ok", f"Claude Code ~/.claude-work: {SEARCH} at user level")],
     [f"~/.claude: {DOCS} missing"]),
    ("CLAUDE_CONFIG_DIR at ~/.claude reads the file inside it",
     {"home/.claude.json": servers("docs-a", "search-x"), "home/.claude/.claude.json": servers("search-x")},
     WANTED, "home/.claude", ".", [("WARN", f"Claude Code ~/.claude: {DOCS} missing at user level")], []),
    ("a config dir that does not exist is skipped",
     {"home/.claude.json": servers("docs-a", "search-x")}, WANTED, "home/.claude-gone", ".",
     [("ok", f"Claude Code ~/.claude: {DOCS} at user level")], ["~/.claude-gone"]),
    ("no mcp section", {"home/.claude.json": servers()}, {"docs": [], "code_search": []}, None, ".",
     [("note", "no MCP server has a role, so none is checked or allowlisted; owner: run crew-doctor.py --mcp")],
     ["Claude Code", "Cursor", UNCHECKED[1]]),
    ("an invalid mcp section", {"home/.claude.json": servers()}, None, None, ".",
     [("note", "the mcp section of ~/.agent/config.json is not valid")], ["Claude Code", "no mcp section"]),
)


@pytest.mark.parametrize("case, files, wanted, config_dir, cwd, expected, absent", MCP_CASES,
                         ids=[row[0] for row in MCP_CASES])
def test_doctor_mcp(tmp: Path, case: str, files: dict[str, str], wanted: dict | None, config_dir: str | None, cwd: str,
                    expected: list[tuple[str, str]], absent: list[str]) -> None:
    """Each capability is found by the configured names at user level, from an enabled plugin, per crew project or
    in the approved repo file, minus disabled servers, in each existing config dir; a gap is a WARN naming the server
    and the place, never a FAIL and never a setup instruction."""
    cli_load(DOCTOR)
    from crew.scripts.maintenance.doctor_mcp import check_mcp
    (tmp / "home" / ".claude").mkdir(parents=True)
    files = {"home/.agent/tasks/t1/.task-id": json.dumps({"repo_remote_url": CREW}), **files}
    for name, text in files.items():
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp / name).write_text(text.replace("@TMP@", str(tmp)), encoding="utf-8")
    environ = {"CLAUDE_CONFIG_DIR": str(tmp / config_dir)} if config_dir else {}
    lines = check_mcp(tmp / "home", wanted, tmp / cwd, environ)
    shown = [(line.level, line.text.replace(str(tmp), "")) for line in lines]
    check(f"{case}: the expected lines appear, none is a FAIL or says 'add it', and the absent texts do not",
          all(any(level == got and text in body for got, body in shown) for level, text in expected)
          and all(level != "FAIL" and "add it" not in body for level, body in shown)
          and not any(text in f"{level} {body}" for text in absent for level, body in shown), shown)
    check(f"{case}: one note with no names configured, else the unchecked sources named last",
          len(shown) == 1 if not wanted or not any(wanted.values()) else shown[-1] == UNCHECKED, shown)


def tools_lines(home: Path, directory: str) -> dict[str, str]:
    """The `tools:` line of each regular (rendered) agent file under `directory` of HOME that has one (an inheriting
    agent rendered only to carry its skills has none)."""
    files = [path for path in sorted((home / directory).glob("*.md")) if path.is_file() and not path.is_symlink()]
    lines = {path.name: [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("tools:")] for path in files}
    return {name: found[0] for name, found in lines.items() if found}


def home_env(home: Path) -> dict[str, str]:
    """The environment for an install into `home`: no crew or config-dir variable from the caller."""
    drop = ("CREW_", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "CLAUDE_JOB_DIR")
    return {**{k: v for k, v in os.environ.items() if not k.startswith(drop)}, "HOME": str(home)}


def install_with_config(home: Path, mcp: dict | None) -> None:
    (home / ".agent").mkdir(parents=True, exist_ok=True)
    (home / ".agent" / "config.json").write_text(json.dumps({"mcp": mcp} if mcp else {}), encoding="utf-8")


AGENT_DIRS = (".claude/agents", ".cursor/agents")


def test_rendered_agents(tmp: Path) -> None:
    """Install renders each read-only agent's allowlist from the mcp config, for Claude Code and Cursor,
    and records the files; the session-start refresh re-renders the stale ones; a re-install with no mcp section
    renders the plain list; uninstall removes them."""
    home = tmp / "home"
    install_with_config(home, {"docs": ["docs-a", "docs-b"], "code_search": ["search-x"]})
    config, env = home / ".agent" / "config.json", home_env(home)
    templated = sorted(path.name for path in (PROJECT / "agents").glob("*.md") if "{{mcp_servers}}" in path.read_text())
    servers_part = ", mcp__crew__*, mcp__docs-a__*, mcp__docs-b__*, mcp__search-x__*"  # the read server, never crew-ops
    done = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True, env=env)
    recorded = json.loads((home / ".agent/install-manifest.json").read_text())["rendered"]
    for directory in AGENT_DIRS:
        lines = tools_lines(home, directory)
        check(f"{directory}: every templated agent is a rendered file ending with the three servers, recorded",
              done.returncode == 0 and sorted(lines) == templated and len(templated) == 12
              and lines["reviewer-adversarial.md"] == f"tools: Read, Grep, Glob{servers_part}"
              and lines["reviewer-probe.md"] == f"tools: Read, Grep, Glob, Write, Bash{servers_part}"
              and lines["crew-pr-resolver.md"] == f"tools: Read, Grep, Glob{servers_part}"
              and (home / directory / "crew-builder.md").is_symlink() == (directory == AGENT_DIRS[0])  # Cursor's carries its skills
              and all(f"{directory}/{name}" in recorded for name in templated), (done.stderr[-400:], lines))
    check("install warns once that no local config registers the role map's servers",
          done.stdout.count("WARNING: MCP roles name servers no local config registers (docs: docs-a; docs: docs-b; code_search: search-x)") == 1,
          done.stdout[-600:])
    config.write_text(json.dumps({"mcp": {"docs": ["docs-a"]}}), encoding="utf-8")
    always_on = home / adapters.ALWAYS_ON
    always_on.write_text("rules before a pull\n", encoding="utf-8")
    hook = PROJECT / "hooks" / "agents-refresh.sh"
    first, second = (subprocess.run(["bash", str(hook)], capture_output=True, text=True, env=env, timeout=60) for _ in range(2))
    check("the session-start refresh re-renders every stale file, the always-on copy included, once, in one line, and exits 0",
          first.returncode == second.returncode == 0 and second.stdout == "" and first.stderr == ""
          and first.stdout.strip() == "crew: re-rendered 25 stale file(s) (agents, always-on rules)"
          and always_on.read_text(encoding="utf-8") == adapters.shared(PROJECT)[adapters.ALWAYS_ON][1]
          and tools_lines(home, AGENT_DIRS[1])["reviewer-adversarial.md"] == "tools: Read, Grep, Glob, mcp__crew__*, mcp__docs-a__*", (first, second))
    config.write_text(json.dumps({"gc": {"artifacts_days": 7}}), encoding="utf-8")
    done = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True, env=env)
    lines = tools_lines(home, AGENT_DIRS[0])
    check("a re-install with no mcp section renders the read server alone",
          done.returncode == 0 and lines["reviewer-adversarial.md"] == "tools: Read, Grep, Glob, mcp__crew__*"
          and lines["crew-pr-resolver.md"] == "tools: Read, Grep, Glob, mcp__crew__*" and sorted(lines) == templated
          and "WARNING: MCP roles" not in done.stdout, lines)
    servers = json.loads((home / ".claude.json").read_text())["mcpServers"]
    check("install registers both servers; no rendered agent is granted crew-ops",
          sorted(servers) == ["crew", "crew-ops"] and servers["crew-ops"]["args"] == ["crew-ops"]
          and not any("crew-ops" in line for line in lines.values()), (servers, lines))
    done = subprocess.run(["bash", str(INSTALL), "--uninstall"], capture_output=True, text=True, env=env)
    check("uninstall removes the rendered files and the servers (a config holding nothing else goes)",
          done.returncode == 0 and not any((home / d).exists() for d in AGENT_DIRS) and not (home / ".claude.json").exists(), done.stdout[-600:])


def test_doctor_warns_on_an_allowlisted_owner_only_tool_and_an_empty_revision(tmp: Path) -> None:
    from crew.scripts.maintenance.doctor_mcp import check_crew_servers

    (tmp / ".claude").mkdir()
    (tmp / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["mcp__crew", "mcp__crew-ops__crew_task_ship"]}}))
    (tmp / ".claude.json").write_text(json.dumps({"mcpServers": {"crew": {"command": "c", "env": {"CREW_REVISION": ""}}}}))
    found = " | ".join(line.text for line in check_crew_servers(tmp, {}))
    check("both are named", "mcp__crew-ops__crew_task_ship" in found and "empty CREW_REVISION" in found, found)
    (tmp / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["mcp__crew-ops__crew_task_lock"]}}))
    (tmp / ".claude.json").write_text(json.dumps({"mcpServers": {"crew": {"command": "c", "env": {"CREW_REVISION": "abc"}}}}))
    check("a named ops tool and a recorded revision pass", check_crew_servers(tmp, {}) == [], check_crew_servers(tmp, {}))


@pytest.mark.parametrize("catalog", [None, "{not json", '{"tools": "crew-ls.py"}'], ids=["missing", "unparsable", "tools not a list"])
def test_doctor_fails_on_an_unreadable_catalog(tmp: Path, catalog: str | None) -> None:
    """A checkout whose tools.json is missing or unparsable is a FAIL row naming the file, never zero commands."""
    from crew.scripts.maintenance.doctor_checks import check_links

    root = tmp / "checkout"
    (root / "src" / "crew").mkdir(parents=True)
    for name in (".claude", "agents", "skills"):
        (root / name).symlink_to(PROJECT / name)
    if catalog is not None:
        (root / "src" / "crew" / "tools.json").write_text(catalog, encoding="utf-8")
    fails = [line.text for line in check_links(tmp / "home", root) if line.level == "FAIL"]
    check("the catalog failure names tools.json", any("src/crew/tools.json" in text for text in fails), fails)


def test_doctor_shows_each_harness_installed_beside_tested_version(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One row per harness; a WARN naming its fix only when a dotted installed version differs from the one tested live;
    an installed but never-tested harness is ok, and a CLI that fails reads `broken`, never `not found`."""
    from crew.scripts.maintenance.doctor_env import check_harnesses

    specs = {harness: adapters.manifest(harness) for harness in adapters.IDS}
    same, other = [harness for harness in adapters.IDS if specs[harness]["tested"]["version"]][:2]
    # the rest, whatever the manifests record: one installed and never tested, then one whose CLI fails
    rest = [harness for harness in adapters.IDS if harness not in (same, other)]
    for harness in rest:
        specs[harness]["tested"] = {"version": None, "command": specs[harness]["tested"]["command"]}
    monkeypatch.setattr(adapters, "manifest", specs.__getitem__)
    untested, broken = rest[0], rest[1:2]
    printed = {same: f"echo {specs[same]['tested']['version']}", other: "echo 999.0.1", untested: "echo 1.2.3"}
    for harness, body in {**printed, **dict.fromkeys(broken, "exit 1")}.items():
        stub = tmp / specs[harness]["tested"]["command"][0]
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp))
    rows = {line.text.split(":")[0]: line for line in check_harnesses()}
    assert sorted(rows) == sorted(spec["name"] for spec in specs.values()) and {line.area for line in rows.values()} == {"harness"}
    version = specs[same]["tested"]["version"]
    assert rows[specs[same]["name"]].level == "ok" and f"installed {version}, tested {version}" in rows[specs[same]["name"]].text
    warned = rows[specs[other]["name"]]
    assert warned.level == "WARN" and "installed 999.0.1" in warned.text and f"update `tested` in src/crew/harness/{other}.json" in warned.text
    assert rows[specs[untested]["name"]].level == "ok" and "installed 1.2.3, tested never" in rows[specs[untested]["name"]].text
    assert all("installed broken" in rows[specs[harness]["name"]].text for harness in broken)


def test_doctor_names_registered_hooks_and_subagent_stops_that_never_ran(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Per harness whose hooks file registers el-capitan's hooks (Claude Code's in any config dir), doctor reports apart
    whether any hook ran since install and whether its subagent_stop did: a harness whose other hooks run but whose
    subagent_stop does not is named, a stamp older than the install counts as never, and Codex's cause (hooks not
    reviewed in /hooks) is named only while none of its hooks ran."""
    from task_fixture import register_hooks

    from crew.harness.crew_hook import HEARTBEAT
    from crew.lib.files import checkout, utc_stamp
    from crew.scripts.maintenance.doctor_env import check_hooks_ran

    home, root, installed = tmp / "home", checkout(), 1_800_000_000
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude-work"))  # a second config dir; ~/.claude holds no hooks
    register_hooks(home, {"claude-code": ".claude-work/settings.json", "codex": ".codex/hooks.json", "cursor": ".cursor/hooks.json"})
    (home / ".agent" / "state").mkdir(parents=True)
    (home / ".agent" / "install-manifest.json").write_text("{}")
    os.utime(home / ".agent" / "install-manifest.json", (installed, installed))
    after, before = utc_stamp(installed + 300), utc_stamp(installed - 300)  # 300 s either side of the install

    def doctor(stamps: dict) -> tuple[dict, dict, list]:
        (home / HEARTBEAT).write_text(json.dumps(stamps))
        lines = check_hooks_ran(home, root)
        named = [(*line.text.split(": ", 1), line) for line in lines]
        ran = {harness: line.level for harness, text, line in named if not text.startswith("subagent_stop")}
        return ran, {harness: line for harness, text, line in named if text.startswith("subagent_stop")}, lines

    ran, capture, lines = doctor({"cursor": {"stop": after, "subagent_stop": after}, "claude-code": {"pre_shell": after, "subagent_stop": before}})
    assert ran == {"claude-code": "ok", "codex": "WARN", "cursor": "ok"}, lines
    assert {harness: line.level for harness, line in capture.items()} == {"claude-code": "WARN", "codex": "WARN", "cursor": "ok"}, lines
    assert "cause" not in capture["claude-code"].text and "/hooks" in capture["codex"].text, capture
    assert any(line.level == "WARN" and "~/.codex/hooks.json never ran" in line.text and "/hooks" in line.text for line in lines), lines
    ran, capture, lines = doctor({"codex": {"stop": after}})  # Codex's stop ran: its hooks were reviewed, only subagent_stop is silent
    assert ran["codex"] == "ok" and capture["codex"].level == "WARN" and "cause" not in capture["codex"].text, lines


APPROVAL = '[mcp_servers.crew-ops.tools.crew_review_prepare]\napproval_mode = "approve"\n'
# Codex's own rewrite of an install (a header with the owner's `enabled`, an `.env` subtable, the owner's `.tools`
# approvals); a bare table with an inline `env`; a header whose comment holds `]`; the quoted form an earlier install
# wrote; and the file that stopped Codex: orphaned `.env` tables, then quoted tables with inline `env`.
CODEX_FORMS = {
    "codex-rewrite": '[mcp_servers.crew]\ncommand = "old"\nargs = ["crew"]\nenabled = false\n\n[mcp_servers.crew.env]\nCREW_REVISION = "a"\n\n'
    '[mcp_servers.crew-ops]\ncommand = "old"\nargs = ["crew-ops"]\n\n[mcp_servers.crew-ops.env]\nCREW_REVISION = "a"\n\n' + APPROVAL,
    "bare-inline-env": '[mcp_servers.crew]\ncommand = "old"\nargs = ["x"]\nenv = { A = "1" }\n',
    "commented-header": '[mcp_servers.crew] # el-capitan [managed]\ncommand = "old"\nargs = ["crew"]\n',
    "quoted": '[mcp_servers."crew"]\ncommand = "old"\nargs = ["crew"]\nenv = { CREW_REVISION = "a" }\n\n'
    "[mcp_servers.'crew-ops']\ncommand = \"old\"\nargs = [\"crew-ops\"]\n\n" + APPROVAL,
    "duplicate-env": '[mcp_servers.crew.env]\nCREW_REVISION = "a"\n\n[mcp_servers.crew-ops.env]\nCREW_REVISION = "a"\n\n' + APPROVAL
    + '\n[mcp_servers."crew"]\ncommand = "old"\nargs = ["crew"]\nenv = { CREW_REVISION = "b" }\n\n'
    '[mcp_servers."crew-ops"]\ncommand = "old"\nargs = ["crew-ops"]\nenv = { CREW_REVISION = "b" }\n',
}


@pytest.mark.parametrize("form", CODEX_FORMS)
def test_codex_config_is_rewritten_in_codex_form(tmp: Path, form: str) -> None:
    """Install over each form writes valid TOML in the form Codex writes (so its rewrite changes nothing), where the
    first of el-capitan's tables was, keeps the owner's keys, tables and approvals (a following header whose comment
    holds `]` too), and is idempotent; uninstall takes el-capitan's servers with their subtables."""
    import tomllib

    from crew.harness.codex import el_capitan_keys
    from crew.harness.harness_install import registered, set_servers

    config, docs = tmp / "config.toml", '[mcp_servers.docs] # see [docs]\ncommand = "d"\n'
    config.write_text(f'model = "m"\n\n{CODEX_FORMS[form]}\n{docs}')
    servers = {name: {"command": "/py", "args": [name], "env": {"CREW_REVISION": "r"}} for name in ("crew", "crew-ops")}
    assert set_servers(config, servers) and not set_servers(config, servers)
    text = config.read_text()
    assert text.startswith('model = "m"\n\n[mcp_servers.crew]\n') and "[mcp_servers.crew-ops.env]\n" in text and '[mcp_servers."' not in text
    have = tomllib.loads(text)["mcp_servers"]
    assert {name: el_capitan_keys(have[name]) for name in servers} == servers and have["docs"] == {"command": "d"}
    if APPROVAL in CODEX_FORMS[form]:
        assert have["crew-ops"]["tools"] == {"crew_review_prepare": {"approval_mode": "approve"}}
    if "enabled = false" in CODEX_FORMS[form]:
        assert have["crew"]["enabled"] is False
    assert set_servers(config, servers, remove=True) and registered(config) == {"docs": {"command": "d"}}
    assert config.read_text() == f'model = "m"\n\n{docs}'


def test_mcp_config_that_stays_invalid_is_refused(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A Codex config broken outside el-capitan's tables, and a Cursor mcp.json that does not parse, are left byte for
    byte; the doctor names the TOML line, and install and uninstall warn naming each file and carry on."""
    from crew.harness.harness_install import apply, diff, set_servers

    config, cursor_mcp = tmp / ".codex" / "config.toml", tmp / ".cursor" / "mcp.json"
    broken = {config: 'model = "m"\nmodel = "n"\n\n[mcp_servers.crew]\ncommand = "old"\n', cursor_mcp: '{"mcpServers": '}
    for path, text in broken.items():
        path.parent.mkdir()
        path.write_text(text)
    with pytest.raises(ValueError, match="line 2"):
        set_servers(config, {"crew": {"command": "/py", "args": ["crew"]}})
    assert any("config.toml" in line and "line 2" in line for line in diff(PROJECT, tmp)[0])
    installed = [line for line in apply(PROJECT, tmp) if line.startswith("  WARNING:")]
    uninstall.remove_rendered(PROJECT, tmp, {}, set(), [], "removed", dry_run=False)
    removed = [line for line in capsys.readouterr().out.splitlines() if line.startswith("  WARNING:")]
    for warned in (installed, removed):
        assert any(f"{config} is left as it is" in line and "line 2" in line for line in warned), warned
        assert any(f"{cursor_mcp} does not parse" in line for line in warned), warned
    assert all(path.read_text() == text for path, text in broken.items())


def test_render_rules(tmp: Path) -> None:
    """Server names keep only the characters a tool id keeps, matched whole; only the frontmatter `tools:` line is
    templated, so the placeholder in prose is text."""
    cli_load(DOCTOR)
    from crew.core.task.task_gc import ConfigError, load_config
    for bad in ("elastic.docs", "docs\n", "docs a"):
        install_with_config(tmp, {"docs": [bad]})
        check(f"{bad!r} is rejected by install and by the config", mcp_roles.mcp_server_names(tmp)[0] == []
              and mcp_roles.mcp_server_names(tmp)[1] is not None)
        with pytest.raises(ConfigError):
            load_config(tmp / ".agent")
    source = "---\nname: x\ntools: Read, Grep, Glob  # {{mcp_servers}}\n---\nWrite `{{mcp_servers}}` in prose.\n"
    prose = "---\nname: y\n---\nThe line ends in `  # {{mcp_servers}}`.\n"
    check("only the frontmatter line is rendered, and an agent with the placeholder only in prose is not templated",
          adapters.render_agent(source, ["s"]) == source.replace("Glob  # {{mcp_servers}}", "Glob, mcp__s__*")
          and adapters.render_agent(source, []) == source.replace("Glob  # {{mcp_servers}}", "Glob")
          and adapters.render_agent(prose, ["s"]) == prose and adapters.placeholder_line(prose) is None)


def test_mcp_config_section(tmp: Path) -> None:
    """The shared defaults name no server; a list of names is accepted and anything else is a config error."""
    cli_load(DOCTOR)
    from crew.core.task.task_gc import ConfigError, load_config
    check("the defaults are empty", load_config(tmp)["mcp"] == {"docs": [], "code_search": []})
    (tmp / "config.json").write_text(json.dumps({"mcp": {"docs": ["docs-a"]}}), encoding="utf-8")
    check("a list of names is merged over the defaults",
          load_config(tmp)["mcp"] == {"docs": ["docs-a"], "code_search": []})
    for bad in ({"docs": "docs-a"}, {"docs": [""]}, {"search": ["x"]}):
        (tmp / "config.json").write_text(json.dumps({"mcp": bad}), encoding="utf-8")
        with pytest.raises(ConfigError):
            load_config(tmp)


def claude_memory_entry(home: Path, folder: str) -> None:
    """One auto-memory entry in the second config dir, under project folder `folder`."""
    memory = home / ".claude-work" / "projects" / folder / "memory"
    memory.mkdir(parents=True)
    (memory / "feedback_lesson.md").write_text("---\ntype: feedback\n---\nA lesson.\n", encoding="utf-8")


@pytest.mark.parametrize("case, damage, level, words", [
    ("auto-memory off everywhere", lambda home: None, "ok", ("auto-memory off",)),
    ("the user's own true",
     lambda home: edit_json(home / ".claude/settings.json", lambda d: d.update(autoMemoryEnabled=True)),
     "WARN", ("~/.claude/settings.json", "autoMemoryEnabled")),
    ("an entry to import", lambda home: claude_memory_entry(home, re.sub(r"[^A-Za-z0-9]", "-", str(home))),
     "note", ("~/.claude-work:", "import-claude --config-dir")),
    ("an entry for review", lambda home: claude_memory_entry(home, "-gone"),
     "note", ("~/.claude-work:", "delete or move")),
])
def test_doctor_auto_memory(installed: Path, tmp: Path, case: str, damage: Callable[[Path], object],
                            level: str, words: tuple[str, ...]) -> None:
    """A user's `true` is a WARN, entries to import or to review are notes, each naming its dir; none counts."""
    home = tmp / "home"
    copy_install(installed, home)
    damage(home)
    done = cli(DOCTOR, "--offline", env={"HOME": str(home), "CREW_MEMORY_DIR": None})
    lines = [line.split(None, 2) for line in done.stdout.splitlines() if len(line.split(None, 2)) == 3]
    machine = any(found[0] == "FAIL" and found[1] in ("tools", "gh") for found in lines)
    check(f"{case}: a {level} memory line names the dir, no other FAIL, and the exit counts only FAIL lines",
          any(found[:2] == [level, "memory"] and all(word in found[2] for word in words) for found in lines)
          and not any(found[0] == "FAIL" and found[1] not in ("tools", "gh") for found in lines)
          and done.returncode == (1 if machine else 0), done.stdout)


def test_installed_hook_python_runs_under_the_system_python_without_crew(installed: Path, tmp: Path) -> None:
    """The hooks run their Python as `python3 -I` from `~/.agent/hooks`, outside the venv: no file there imports a
    `crew.*` module (a moved package would break every guard), and spec_guard answers a payload from the copy."""
    hooks = installed / ".agent" / "hooks"
    scripts = sorted(hooks.rglob("*.py"))
    crew = [str(p) for p in scripts if re.search(r"^\s*(from|import) crew\b", p.read_text(encoding="utf-8"), re.M)]
    check("no installed hook Python imports crew", bool(scripts) and not crew, crew)
    python = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else "python3"
    payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(tmp / "x.md"), "content": "x"}})
    done = subprocess.run([python, "-I", str(hooks / "lib" / "spec_guard.py"), str(tmp / "tasks")], input=payload, capture_output=True, text=True)
    check("spec_guard runs from the installed copy", done.returncode == 0 and done.stdout.strip() and "Traceback" not in done.stderr, done)


def test_installed_venv_carries_the_prompt_templates(installed: Path) -> None:
    """The venv's non-editable `crew` package holds every `prompts/*.md` template the checkout has, as package data, and
    the Jinja2 that renders them."""
    source = PROJECT / "src" / "crew"
    wanted = sorted(path.relative_to(source).as_posix() for path in source.glob("**/prompts/*.md"))
    listing = ("import crew, jinja2, pathlib; root = pathlib.Path(crew.__file__).parent; "
               "print(*sorted(p.relative_to(root).as_posix() for p in root.glob('**/prompts/*.md')))")
    done = subprocess.run([str(installed / ".agent" / "venv" / "bin" / "python"), "-I", "-c", listing], capture_output=True, text=True)
    check("the installed package lists the checkout's templates", bool(wanted) and done.stdout.split() == wanted, (wanted, done))


def test_an_extra_config_dir_links_the_rendered_skills_and_not_the_users_own(installed: Path) -> None:
    """A real `skills` directory in another config dir gets one link per skill the manifest records as rendered under
    `~/.claude/skills`, never the user's own entry there."""
    linked = installed / ".claude-work" / "skills"
    assert os.readlink(linked / "voice") == str(installed / ".claude" / "skills" / "voice")
    assert (installed / ".claude" / "skills" / "my-notes").is_dir() and not os.path.lexists(linked / "my-notes")


@pytest.mark.parametrize("case, link, target, left", [
    ("a user's own dangling skill link", ".claude/skills/mine", "{tmp}/dotfiles/skills/mine", 0),
    ("an old-layout hook link", ".claude/hooks/guard.sh", "{tmp}/moved/.claude/hooks/guard.sh", 1),
    ("a new-layout skill link into the neutral home", ".claude/skills/crew", "{home}/.agent/skills/crew", 1),
    ("a skill link into an unrecorded checkout's skills/", ".agent/skills/crew", "{tmp}/other/skills/crew", 1),
])
def test_uninstall_counts_only_el_capitan_dangling_links(tmp: Path, case: str, link: str, target: str, left: int) -> None:
    """Uninstall's leftover report counts a dangling link into an el-capitan layout, old or new, and exits 1 for it; a
    user's own dangling link is not counted, so uninstall still finishes."""
    home = tmp / "home"
    (tmp / "other" / "src" / "crew").mkdir(parents=True)
    (tmp / "other" / "install.sh").write_text("", encoding="utf-8")
    (tmp / "other" / "src" / "crew" / "tools.json").write_text("{}", encoding="utf-8")
    (home / link).parent.mkdir(parents=True)
    (home / link).symlink_to(target.format(tmp=tmp, home=home))
    check(case, uninstall.report_leftovers(home, set(), {}, dry_run=False) == left)


@pytest.mark.parametrize("case, link, target, keep, removed", [
    ("a dangling link into a moved hooks path", ".claude/lib", "{checkout}/.claude/hooks/lib", frozenset(), True),
    ("a dangling link that the render keeps", ".claude/lib", "{checkout}/.claude/hooks/lib", frozenset({".claude/lib"}), False),
    ("a user's own dangling link outside the checkout", ".claude/mine", "{tmp}/elsewhere/mine", frozenset(), False),
    ("a user's own dangling link into a checkout path the layout never used", ".agent/notes", "{checkout}/notes/old", frozenset(), False),
])
def test_retire_dangling_removes_only_moved_source_links(tmp: Path, case: str, link: str, target: str, keep: frozenset[str], removed: bool) -> None:
    """Install retires a dangling link directly under ~/.claude, ~/.cursor or ~/.agent only when it pointed at a source
    path the layout moved (`.claude/hooks`, `.cursor/agents|skills`) and no adapter renders it now."""
    home, checkout = tmp / "home", tmp / "checkout"
    checkout.mkdir()
    (home / link).parent.mkdir(parents=True)
    (home / link).symlink_to(target.format(tmp=tmp, checkout=checkout))
    harness_install.retire_dangling(home, harness_install.roots_of(checkout, {}), keep)
    check(case, (home / link).is_symlink() != removed)
