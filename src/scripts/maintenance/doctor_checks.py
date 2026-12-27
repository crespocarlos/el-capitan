"""The checks `elcap doctor` runs against an install: links, hooks, blocks, auto-memory, tools, state.

Each check returns `Line`s; a `FAIL` line is a problem the command's exit code counts. A `WARN` is not one, but
needs the user to act, so its text names the action; `ok` and `note` are information. The checkout is the one this file resolves into, so a doctor run through `~/.agent/bin`
checks the install against the tree it links to. The block text is `harness.install.install_blocks`'s.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from core.memory.memory_claude import remaining
from harness.install import harness_install, install_blocks
from harness.runtime.config import shown as tilde
from harness.targets import adapters, claude_code
from lib.files import checkout
from lib.runtime import RuntimePaths
from scripts.maintenance.lint_catalog import installed_tool_names

ROOT = checkout()
SHOWN = 3
RERUN = " (re-run install.sh)"


@dataclass(frozen=True)
class Line:
    level: str  # "ok", "note", "WARN" or "FAIL"
    area: str
    text: str


def capped(items: list[str]) -> str:
    more = len(items) - SHOWN
    return "; ".join(items[:SHOWN]) + (f"; +{more} more" if more > 0 else "")


def links_under(directory: Path, depth: int) -> list[Path]:
    """Symlinks under `directory` to `depth` levels, never descending through a link."""
    found: list[Path] = []
    if depth < 1 or not directory.is_dir() or directory.is_symlink():
        return found
    for entry in sorted(directory.iterdir()):
        if entry.is_symlink():
            found.append(entry)
        elif entry.is_dir():
            found += links_under(entry, depth - 1)
    return found


def check_links(home: Path, root: Path = ROOT) -> list[Line]:
    """The `elcap` launcher is linked into ~/.agent/bin to its venv launcher and no retired `elcap-*.py` or `crew-*.py` link remains,
    no managed link broken; an unreadable catalog fails."""
    try:
        names = installed_tool_names(root, strict=True)
    except ValueError as error:
        return [Line("FAIL", "links", str(error)), *check_config_links(home, root)]
    paths = RuntimePaths.default(home)
    commands = {name: paths.venv / "bin" / name for name in sorted(names)}
    bin_dir = paths.bin
    retired = sorted(link.name for pattern in ("elcap-*.py", "crew-*.py") for link in bin_dir.glob(pattern)) if bin_dir.is_dir() else []
    unlinked = [name for name in commands if not (bin_dir / name).is_symlink()]
    layout = install_blocks.LINKS
    broken = sorted({link for directory, depth in layout for link in links_under(home / directory, depth) if not link.exists()})
    elsewhere = sorted(
        os.path.realpath(bin_dir / name)
        for name, source in commands.items()
        if name not in unlinked and os.path.realpath(bin_dir / name) != os.path.realpath(source)
    )
    lines = [
        Line(
            "ok" if not unlinked else "FAIL",
            "links",
            f"{len(commands) - len(unlinked)} of {len(commands)} commands linked in ~/.agent/bin"
            + (f"; missing: {capped(unlinked)}{RERUN}" if unlinked else ""),
        )
    ]
    if retired:
        lines.append(Line("FAIL", "links", f"retired launchers remain in ~/.agent/bin: {capped(retired)}{RERUN}"))
    if broken:
        shown = capped([f"{tilde(link, home)} -> {os.readlink(link)}" for link in broken])
        lines.append(Line("FAIL", "links", f"{len(broken)} broken: {shown}{RERUN}"))
    if elsewhere:
        lines.append(Line("note", "links", f"{len(elsewhere)} commands resolve outside {root} and ~/.agent/venv: {capped(elsewhere)}"))
    return lines + check_config_links(home, root)


def config_dir_links(directory: Path, source_dir: Path, root: Path) -> tuple[list[str], list[str]]:
    """The `agents`/`skills` entries of one config dir that are missing, and those the user owns (kept by install)."""
    missing, kept = [], []
    for name in ("agents", "skills"):
        path, source = directory / name, source_dir / name
        if path.is_symlink() and os.path.realpath(path) != os.path.realpath(source):
            kept.append(name)
        elif path.is_dir() and not path.is_symlink():
            for entry in sorted(p.name for p in (root / name).iterdir() if not p.name.startswith(".") and (name != "skills" or (p / "SKILL.md").is_file())):
                link = path / entry
                if os.path.realpath(link) == os.path.realpath(source / entry):
                    continue
                (kept if os.path.lexists(link) else missing).append(f"{name}/{entry}")
        elif os.path.realpath(path) != os.path.realpath(source):
            missing.append(name)
    return missing, kept


def check_config_links(home: Path, root: Path = ROOT) -> list[Line]:
    """Each other config dir links `agents` and `skills`, or each el-capitan entry inside a real one, to the default dir.

    An entry the user owns there (a link elsewhere, or a file of the same name) is kept by install: a note.
    """
    lines, default = [], home / claude_code.CONFIG
    for directory in install_blocks.config_dirs(home)[1:]:
        missing, kept = config_dir_links(directory, default, root)
        if missing:
            text = f"{tilde(directory, home)}: not linked to {tilde(default, home)}: {capped(missing)}{RERUN}"
            lines.append(Line("FAIL", "links", text))
        if kept:
            text = f"{tilde(directory, home)}: yours, so el-capitan entries are not linked there: {capped(kept)}"
            lines.append(Line("note", "links", text))
    return lines


def registrations(hooks: object) -> set[tuple[str, str, str]]:
    """(event, matcher, command) of a Claude-shaped `hooks` object. Within an event a command counts once, under its
    first matcher, as the settings merge registers it."""
    found: set[tuple[str, str, str]] = set()
    for event, entries in hooks.items() if isinstance(hooks, dict) else []:
        seen: set[str] = set()
        for entry in entries if isinstance(entries, list) else []:
            inner = entry.get("hooks", []) if isinstance(entry, dict) else []
            for hook in inner if isinstance(inner, list) else []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if isinstance(command, str) and command not in seen:
                    seen.add(command)
                    found.add((event, str(entry.get("matcher") or ""), command))
    return found


def check_hooks(home: Path, root: Path = ROOT) -> list[Line]:
    """Each Claude config dir registers every hook the claude-code adapter renders, under its event and matcher, and no
    registered hook script is missing (an earlier install's, which install retires)."""
    lines = []
    scripts = install_blocks.hook_scripts
    wanted = registrations(json.loads(claude_code.render(root, home)[claude_code.SETTINGS][1])["hooks"])
    for installed in adapters.hook_files(claude_code.ID, root, home):
        harness = f"Claude Code ({tilde(installed.parent, home)})"
        try:
            have = registrations(json.loads(installed.read_text(encoding="utf-8")).get("hooks"))
        except (OSError, ValueError, AttributeError):
            lines.append(Line("FAIL", "hooks", f"{harness}: {tilde(installed, home)} is missing or unreadable{RERUN}"))
            continue
        missing = sorted(f"{event} {matcher or '*'}: {command}" for event, matcher, command in wanted - have)
        text = f"{harness}: {len(wanted) - len(missing)} of {len(wanted)} registered as the adapter renders them"
        if missing:
            text += f"; missing or different {capped(missing)}{RERUN}"
        lines.append(Line("FAIL" if missing else "ok", "hooks", text))
        gone = sorted({f"~/{script}" for script in scripts([command for _, _, command in have], home) if not (home / script).exists()})
        if gone:
            lines.append(Line("FAIL", "hooks", f"{harness}: registered hook scripts are missing: {capped(gone)}{RERUN}"))
    return lines


def check_harness_files(home: Path, root: Path = ROOT) -> list[Line]:
    """The installed files equal what every adapter's `render()` returns now (harness.install.harness_install diff); the
    session-start refresh repairs a stale rendered file, a missing one needs install; a disabled add-on whose entries
    the manifest records is a WARN."""
    problems, found = harness_install.diff(root, home)
    warnings = [Line("WARN", "harness", line) for line in found]
    if problems:
        return [Line("FAIL", "harness", f"{len(problems)} installed files differ from render(): {capped(problems)}{RERUN}"), *warnings]
    return [Line("ok", "harness", f"every file {', '.join(adapters.IDS)} read matches render()"), *warnings]


def check_auto_memory(home: Path, root: Path = ROOT) -> list[Line]:
    """Claude Code auto-memory is off in each recorded config dir and the environment; entries left are named.

    el-capitan memory is the one store. A user's own `true` is kept by install, so it is a WARN, never a FAIL, as is
    each step left before install turns it off; project-level settings are not checked.
    """
    lines, switch = [], os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY")
    if switch == "0":
        lines.append(
            Line("WARN", "memory", "CLAUDE_CODE_DISABLE_AUTO_MEMORY=0 forces Claude Code auto-memory on; el-capitan memory is the only store, so unset it")
        )
    for directory in install_blocks.config_dirs(home):
        name, (pending, review) = tilde(directory, home), remaining([directory])
        left = pending or review
        try:
            value = json.loads((directory / "settings.json").read_text(encoding="utf-8")).get("autoMemoryEnabled")
        except (OSError, ValueError, AttributeError):
            value = None
        if pending:
            lines.append(
                Line(
                    "WARN",
                    "memory",
                    f"{name}: Claude auto-memory entries to import: {len(pending)}; run ~/.agent/bin/elcap mem import-claude --config-dir {directory}, import the drafts, then re-run install.sh",
                )
            )
        if review:
            lines.append(
                Line(
                    "WARN",
                    "memory",
                    f"{name}: Claude auto-memory entries for your review: {len(review)} (elcap mem import-claude --check --config-dir {directory} lists them); decide, then delete or move each file",
                )
            )
        if value is True:
            lines.append(
                Line(
                    "WARN",
                    "memory",
                    f"{name}/settings.json: autoMemoryEnabled is true (your value, kept); el-capitan memory is the only store, so set it to false",
                )
            )
        elif value is None and switch != "1" and not left:
            lines.append(Line("WARN", "memory", f"{name}: auto-memory is on (autoMemoryEnabled unset){RERUN}"))
    if not lines:
        text = "Claude Code auto-memory off in every config dir (project settings not checked)"
        lines.append(Line("ok", "memory", text))
    return lines


def check_blocks(home: Path, root: Path = ROOT) -> list[Line]:
    """Each managed block equals what install.sh would write today; each managed `@` import loads."""
    stale = []
    try:
        wanted_blocks = install_blocks.expected(root, home)
    except install_blocks.ManifestError as error:
        return [Line("FAIL", "blocks", f"{error}{RERUN}")]
    for path, wanted in wanted_blocks.items():
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        stale += [
            f"{tilde(path, home)} {name} block {'missing' if install_blocks.current(text, name) is None else 'stale'}"
            for name, body in wanted.items()
            if install_blocks.current(text, name) != body
        ]
    skipped = [f"~/{claude_code.INSTRUCTIONS} {problem}" for problem in claude_code.import_problems(home, root)]
    lines = [Line("FAIL", "blocks", capped(stale) + RERUN) if stale else Line("ok", "blocks", "managed blocks current")]
    return lines + ([Line("FAIL", "imports", capped(skipped) + RERUN)] if skipped else [])
