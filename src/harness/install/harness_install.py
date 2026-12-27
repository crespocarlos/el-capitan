"""Install what each adapter's `render()` returns: `python -m harness.install.harness_install apply|diff <home> <checkout>`,
`refresh <home>` or `show <harness> <path> <home> <checkout>`; `apply --addon <name>` enables an add-on. `apply` retires the layout before the adapters
(registrations first), writes each link and file, records them (`rendered`), removes a recorded one no adapter renders
(none while an enabled add-on is missing) and keeps a user's own with one line; a `deny` entry adds tokens to an existing config, a `servers` or `hooks` entry
registers el-capitan's beside the user's own, a `merge` entry is install.sh's (`show`). `refresh` re-renders the
recorded agent files and the always-on copy; `diff` (elcap doctor) names each mismatch.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from harness.install import install_blocks
from harness.install.hooks_retirement import retired
from harness.runtime import mcp_roles
from harness.targets import adapters, claude_code, codex, cursor
from lib.files import REAL, Writes, atomic_write, stale_install

# Where the layout before the adapters linked rule and hook files (each a directory under HOME); the cursor adapter
# renders ~/.cursor/agents now, and retires only the links into its old plugin there.
LEGACY_LINKS = (".cursor/rules", ".claude/hooks")
# Where an earlier layout linked a checkout path that has since moved (`~/.claude/lib` into `.claude/hooks/lib`): a
# dangling link there into one of the checkout's `MOVED` source paths is retired.
DANGLING = (".claude", ".cursor", ".agent")
MOVED = re.compile(r"(\.claude/hooks|\.cursor/(agents|skills))(/|$)")
MAINTAINER_ADDON = "owner"  # an install from before add-ons rendered its entries for every user, who rarely wants them
KEPT_DEPTH = 2  # `remove` never empties `<home>/<a>/<b>` or above: a harness directory and its kind (`.claude/agents`)


def entries(checkout: Path, home: Path, extra: Sequence[str] = (), addons_root: Path | None = None) -> dict[str, tuple[str, str]]:
    """Every adapter's render plus the shared reference store, by path under HOME, with the add-ons the manifest
    enables and `extra` (`adapters.enabled`), found under `addons_root` (default the checkout's `addons/`)."""
    addons = adapters.addon_dirs(checkout, adapters.enabled(home, extra), addons_root)
    found = adapters.shared(checkout, addons)
    for harness in adapters.IDS:
        found.update(adapters.adapter(harness).render(checkout, home, addons))
    return found


def disabled_addons(checkout: Path, home: Path, wanted: dict, addons_root: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """One warning per add-on in the checkout that is not enabled while the manifest records entries only it renders
    (an install from before add-ons), and those entries with the add-on's name: a plain install removes them. An add-on
    install would refuse (it holds `PROTECTED_RULE`) is a warning too."""
    stale, on = set(load(home).get("rendered", [])) - set(wanted), adapters.enabled(home)
    base = addons_root or checkout / adapters.ADDONS
    lines, covered = [], {}
    for addon in sorted(base.iterdir()) if stale and base.is_dir() else []:
        try:
            theirs = stale & set(entries(checkout, home, [addon.name], addons_root)) if addon.is_dir() and addon.name not in on else set()
        except ValueError as error:
            lines.append(f"the `{addon.name}` add-on cannot be enabled: {error}")
            continue
        if theirs:
            covered |= dict.fromkeys(theirs, addon.name)
            whose = " (the maintainer's own)" if addon.name == MAINTAINER_ADDON else ""
            lines.append(
                f"the install manifest records entries of the `{addon.name}` add-on{whose}, which is not enabled: a plain "
                f"./install.sh removes these entries; run ./install.sh --addon {addon.name} only if you use that add-on"
            )
    return lines, covered


def missing_addons(checkout: Path, home: Path, extra: Sequence[str] = (), addons_root: Path | None = None) -> list[str]:
    """One warning per enabled add-on (the manifest's and `extra`) whose directory the checkout does not hold: install
    keeps the stale entries while any is missing, since none of them can be told apart from that add-on's."""
    base = addons_root or checkout / adapters.ADDONS
    return [
        f"add-on {name} is enabled but {base / name} is missing: restore the folder, or delete the name from `addons` in "
        "~/.agent/install-manifest.json and re-run install.sh"
        for name in adapters.enabled(home, extra)
        if not (base / name).is_dir()
    ]


def load(home: Path) -> dict:
    path = install_blocks.manifest_path(home)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"version": 1}


def save(home: Path, manifest: dict, fs: Writes = REAL) -> None:
    fs.write(install_blocks.manifest_path(home), json.dumps(manifest, indent=2) + "\n")


def roots_of(checkout: Path, manifest: dict) -> set[str]:
    return {os.path.realpath(checkout), str(checkout), *manifest.get("checkouts", [])}


def into(link: Path, roots: set[str]) -> bool:
    """True for a link whose target, existing or not, lies in an install checkout."""
    target = os.path.realpath(link)
    return any(target == root or target.startswith(root + os.sep) for root in roots)


def moved(link: Path, roots: set[str]) -> bool:
    """True for a link whose target lies in an install checkout at a source path the layout moved (`MOVED`)."""
    target = os.path.realpath(link)
    return any(target.startswith(root + os.sep) and MOVED.match(target[len(root) + 1 :]) for root in roots)


def tilde(path: Path, home: Path) -> str:
    return "~/" + str(path.relative_to(home)) if path.is_relative_to(home) else str(path)


def remove(path: Path, home: Path, fs: Writes = REAL) -> None:
    """Unlink `path`, then each parent it left empty, never above `<home>/<a>/<b>`."""
    fs.unlink(path)
    parent = path.parent
    while len(parent.relative_to(home).parts) > KEPT_DEPTH and fs.empty(parent):
        fs.rmdir(parent)
        parent = parent.parent


def make_parents(path: Path, home: Path, created: list[str], fs: Writes = REAL) -> None:
    missing = [parent for parent in reversed(path.parents) if parent.is_relative_to(home) and not fs.lexists(parent)]
    for parent in missing:
        fs.mkdir(parent)
        created.append(str(parent.relative_to(home)))


def add_tokens(path: Path, tokens: list[str], fs: Writes = REAL) -> None:
    """Add the tokens `permissions.deny` of an existing JSON config lacks; no file, no change."""
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        deny = data.setdefault("permissions", {}).setdefault("deny", [])
        if missing := [token for token in tokens if token not in deny]:
            deny.extend(missing)
            fs.write(path, json.dumps(data, indent=2) + "\n")


def registered(path: Path) -> dict:
    """The MCP servers a harness's own config registers: JSON `mcpServers`, TOML `[mcp_servers.<name>]`."""
    if not path.is_file():
        return {}
    if path.suffix == ".toml":
        import tomllib

        return tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {})
    return json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {})


def comparable(server: object, toml: bool) -> object:
    """A registered server as install compares it: TOML (Codex keeps the owner's keys) its el-capitan keys, JSON whole."""
    return codex.el_capitan_keys(server) if toml else server


def set_servers(path: Path, servers: dict, remove: bool = False, fs: Writes = REAL) -> bool:
    """Register (with `remove`, unregister) el-capitan's servers in a harness's config, keeping every other entry;
    True when the file changed. A TOML config is rewritten by `codex.with_servers`, and left as it is when the result
    would not parse (ValueError naming the line)."""
    # Routed by suffix: the one TOML config is Codex's; a harness id here would mean threading it through every caller.
    toml, wanted = path.suffix == ".toml", {} if remove else servers
    names = [*servers, *(name for name in adapters.LEGACY_SERVERS if name not in servers)]  # the pre-rename names go too
    try:
        have = registered(path)
    except ValueError as error:
        if not toml:
            raise ValueError(f"{path} does not parse: {error}") from error
        have = None  # a TOML config that does not parse is rewritten, when removing el-capitan's tables repairs it
    if have is not None and all((have.get(name) if remove else comparable(have.get(name), toml)) == wanted.get(name) for name in names):
        return False
    fs.mkdir(path.parent)
    if toml:
        try:
            text = codex.with_servers(path.read_text(encoding="utf-8") if path.is_file() else "", set(names), wanted, remove)
        except ValueError as error:
            raise ValueError(f"{path} is left as it is: {error}") from error
    else:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        table = data.setdefault("mcpServers", {})
        for name in names:
            table.pop(name, None)
        table.update(wanted)
        text = "" if data == {"mcpServers": {}} else json.dumps(data, indent=2) + "\n"
    if text.strip():
        fs.write(path, text)
    else:  # nothing but el-capitan's servers was there: uninstall leaves no file install made
        fs.unlink(path)
    return True


def write(rel: str, kind: str, value: str, home: Path, ours: bool, roots: set[str], created: list[str], fs: Writes = REAL) -> str | None:
    """Write one entry; "" when it is in place, a line when the user's file or link keeps the path, else None."""
    path = home / rel
    if kind == "link" and path.is_symlink() and str(path.readlink()) == value:
        return ""
    if kind == "file" and path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") == value:
        return ""
    if os.path.lexists(path):
        if not (ours or (path.is_symlink() and into(path, roots))):
            return f"  kept {tilde(path, home)}: yours, so el-capitan's is not installed there"
        if path.is_dir() and not path.is_symlink():
            return f"  kept {tilde(path, home)}: a directory where el-capitan writes a {kind}"
        fs.unlink(path)
    make_parents(path, home, created, fs)
    if kind == "link":
        fs.symlink(path, value)
    else:
        fs.write(path, value)
    return None


def retire_legacy(checkout: Path, home: Path, roots: set[str], manifest: dict, keep: frozenset[str] = frozenset(), fs: Writes = REAL) -> list[str]:
    """Remove what earlier layouts registered, so no harness loads a rule, agent or hook twice: the registrations before
    the scripts they run. A path in `keep` (relative to HOME) is rendered now and stays."""
    lines, gone = retire_cursor_hooks(home, manifest, fs), 0
    for name in LEGACY_LINKS:
        directory = home / name
        links = [directory] if directory.is_symlink() else sorted(directory.iterdir()) if directory.is_dir() else []
        for link in links:
            if link.is_symlink() and into(link, roots):
                fs.unlink(link)
                gone += 1
    # ~/.cursor/agents: a link of the whole folder into a checkout, each link into the retired plugin, and each link into
    # a checkout that no adapter renders now (an agent that became a skill).
    agents, plugin = home / cursor.AGENTS, str(home / cursor.RETIRED_PLUGIN) + os.sep
    if agents.is_symlink() and into(agents, roots):
        fs.unlink(agents)
        gone += 1
    for link in sorted(agents.iterdir()) if agents.is_dir() and not agents.is_symlink() else []:
        stale = into(link, roots) and f"{cursor.AGENTS}/{link.name}" not in keep
        if link.is_symlink() and (stale or os.path.normpath(link.parent / link.readlink()).startswith(plugin)):
            fs.unlink(link)
            gone += 1
    gone += retire_plugin(home, fs) + retire_dangling(home, roots, keep, fs)
    for name in manifest.pop("rendered_agents", []):
        path = home / name
        if path.is_file() and not path.is_symlink():
            fs.unlink(path)
            gone += 1
    manifest.pop("rendered_from", None)
    for name in ("agents", "skills"):
        link = home / ".claude" / name
        if link.is_symlink() and os.path.realpath(link) == os.path.realpath(home / ".cursor" / name):
            fs.unlink(link)
            gone += 1
    if gone:
        verb = "would retire" if fs.dry else "retired"
        earlier = "~/.cursor/rules, ~/.cursor/agents, ~/.claude/hooks, the Cursor plugin, dangling links into the checkout"
        lines.append(f"  {verb} {gone} link(s) and copies of earlier layouts ({earlier})")
    return lines


def retire_dangling(home: Path, roots: set[str], keep: frozenset[str], fs: Writes = REAL) -> int:
    """Remove each dangling link into an install checkout that no adapter renders now: in ~/.cursor/skills at any depth (a
    skill or reference deleted from the checkout, with the folders it alone filled), and directly under `DANGLING` when
    it points at a source path the layout moved (`MOVED`)."""
    deep = [
        Path(top) / name
        for base in (home / cursor.SKILLS, home / claude_code.CONFIG / "skills")
        for top, directories, names in os.walk(base)
        for name in [*directories, *names]
    ]
    flat = [link for name in DANGLING if (home / name).is_dir() for link in sorted((home / name).iterdir()) if moved(link, roots)]
    stale = [link for link in [*deep, *flat] if link.is_symlink() and not link.exists() and into(link, roots) and str(link.relative_to(home)) not in keep]
    for link in stale:
        if link in deep:
            remove(link, home, fs)
        else:
            fs.unlink(link)
    return len(stale)


def retire_plugin(home: Path, fs: Writes = REAL) -> int:
    """Remove the retired plugin by its own plugin.json name, whatever the install manifest records, and the folders it
    alone filled; 1 when it was there. A plugin of another name stays."""
    retired = home / cursor.RETIRED_PLUGIN
    try:
        name = json.loads((retired / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8")).get("name")
    except (OSError, ValueError):
        return 0
    if name != "el-capitan" or retired.is_symlink():
        return 0
    fs.rmtree(retired)
    for parent in (retired.parent, retired.parent.parent):  # ~/.cursor/plugins/local, then ~/.cursor/plugins
        if not fs.empty(parent):
            break
        fs.rmdir(parent)
    return 1


def retire_cursor_hooks(home: Path, manifest: dict, fs: Writes = REAL) -> list[str]:
    """el-capitan's entries in ~/.cursor/hooks.json, by the settings merger's own match (`hooks_retirement.retired`); the
    file goes when install created it and nothing else is left. A file that is not JSON is left as it is: the merge of
    the cursor adapter's `hooks` entry warns about it once."""
    hooks = home / ".cursor" / "hooks.json"
    if not hooks.is_file():
        return []
    try:
        data = json.loads(hooks.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    lines: list[str] = []
    recorded = manifest.get("cursor_hooks") or {}
    if isinstance(data, dict) and isinstance(data.get("hooks"), dict):
        before = json.dumps(data)
        cursor.drop(data["hooks"], retired)
        if json.dumps(data) != before:
            if not data["hooks"] and recorded.get("created") and not hooks.is_symlink():
                fs.unlink(hooks)
            else:
                fs.write(hooks.resolve(), json.dumps(data, indent=2) + "\n")
            verb = "would remove" if fs.dry else "removed"
            lines.append(f"  {verb} the earlier layout's registrations from ~/.cursor/hooks.json (`elcap hook`'s entries replace them)")
    return lines


def still_guarding(home: Path) -> str:
    """What guards Cursor while ~/.cursor/hooks.json cannot take el-capitan's hooks: Cursor's copy of the Claude-format
    registrations in ~/.claude/settings.json, judged with no deny rules (claude_code.normalize), when there are any."""
    try:
        data = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    events = data.get("hooks") if isinstance(data, dict) else None
    groups = [group for entries in (events.values() if isinstance(events, dict) else []) if isinstance(entries, list) for group in entries]
    commands = [hook.get("command") for group in groups if isinstance(group, dict) for hook in group.get("hooks") or [] if isinstance(hook, dict)]
    if any(adapters.ours(command) for command in commands):
        return "until it is fixed and install.sh re-run, Cursor runs only its copy of ~/.claude/settings.json's el-capitan hooks, with no deny rules"
    return "no el-capitan hook runs in Cursor until it is fixed and install.sh re-run"


def apply(checkout: Path, home: Path, fs: Writes = REAL, extra: Sequence[str] = (), addons_root: Path | None = None) -> list[str]:
    """Install every adapter's render, with the add-ons the manifest enables and `extra`, which it records (`addons`);
    with a dry `fs`, print each change instead of making it."""
    manifest = load(home)
    roots, recorded = roots_of(checkout, manifest), set(manifest.get("rendered", []))
    wanted = entries(checkout, home, extra, addons_root)
    if names := adapters.enabled(home, extra):
        manifest["addons"] = names
    warnings, disabled = disabled_addons(checkout, home, wanted, addons_root)
    missing = missing_addons(checkout, home, extra, addons_root)
    kept = sorted(recorded - set(wanted)) if missing else []
    lines = [f"  WARNING: {line}" for line in [*warnings, *missing]]
    lines += retire_legacy(checkout, home, roots, manifest, frozenset([*wanted, *kept]), fs)
    for rel in sorted(recorded - set(wanted) - set(kept)):
        path = home / rel
        if path.is_symlink() or path.is_file():
            remove(path, home, fs)
            name = disabled.get(rel)
            why = f"the {name} add-on is not enabled (./install.sh --addon {name} keeps it)" if name else "no adapter renders it any more"
            lines.append(f"  {'would remove' if fs.dry else 'removed'} {tilde(path, home)}: {why}")
    written, created = [], []
    for rel, (kind, value) in sorted(wanted.items()):
        if kind == "deny":
            add_tokens(home / rel, json.loads(value), fs)
        elif kind == "servers":
            try:
                set_servers(home / rel, json.loads(value), fs=fs)
            except ValueError as error:
                lines.append(f"  WARNING: {error}: el-capitan's MCP servers are not registered there; fix it and re-run install.sh")
        elif kind == "hooks":
            path, rendered = home / rel, json.loads(value)
            try:
                # With no record (an install before it was kept), a file of only el-capitan's hooks is one install created.
                empty = {"version": rendered["version"], "hooks": {}}
                alone = "cursor_hooks" not in manifest and cursor.our_hooks(path) and cursor.merged(path, rendered, remove=True) == empty
                new = (manifest.get("cursor_hooks") or {}).get("created") or not os.path.lexists(path) or alone
                if cursor.merge_hooks(path, rendered, fs=fs):
                    lines.append(f"  {'would register' if fs.dry else 'registered'} el-capitan's hooks in ~/{rel}")
                manifest["cursor_hooks"] = {"created": bool(new)}
            except (OSError, ValueError) as error:
                lines.append(f"  WARNING: ~/{rel} is left as it is ({error}): el-capitan's hooks are not registered; {still_guarding(home)}")
        elif kind in ("link", "file"):
            line = write(rel, kind, value, home, rel in recorded, roots, created, fs)
            if line:
                lines.append(line)
            else:
                written.append(rel)
    manifest["rendered"] = [*kept, *written]
    manifest["dirs"] = list(dict.fromkeys([*manifest.get("dirs", []), *created]))
    save(home, manifest, fs)
    lines.append(f"  {'would install' if fs.dry else 'installed'} {len(written)} rendered entries for {', '.join(adapters.IDS)}")
    if missing := mcp_roles.unregistered(home, dict(os.environ)):
        listed = "; ".join(missing)
        lines.append(f"  WARNING: MCP roles name servers no local config registers ({listed}): a claude.ai connector, or a typo; `elcap doctor` lists them")
    return lines


def refresh(home: Path, addons_root: Path | None = None) -> tuple[int, list[str]]:
    """Rewrite each recorded agent file, and the always-on rules' copy, that differs from its render from the installed
    checkout (a pull, a persona edit, a config change); the count, and the `disabled_addons` and `missing_addons`
    warnings. The hook rules
    and registrations change only at install."""
    manifest = load(home)
    recorded, changed, checkout = set(manifest.get("rendered", [])), 0, Path(manifest["venv"]["checkout"])
    wanted = entries(checkout, home, addons_root=addons_root)
    for rel, (kind, value) in wanted.items():
        path = home / rel
        prose = ("/agents/" in f"/{rel}" and rel.endswith(".md")) or rel == adapters.ALWAYS_ON
        if prose and kind == "file" and rel in recorded and path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") != value:
            atomic_write(path, value)
            changed += 1
    return changed, disabled_addons(checkout, home, wanted, addons_root)[0] + missing_addons(checkout, home, addons_root=addons_root)


def diff(checkout: Path, home: Path, addons_root: Path | None = None) -> tuple[list[str], list[str]]:
    """The problems: each rendered link or file the installed one does not match (the hook rules included), and each
    recorded entry no adapter renders; and the warnings: one per `disabled_addons`, in place of its entries, and one per
    `missing_addons`, in place of every stale entry."""
    problems: list[str] = []
    wanted = entries(checkout, home, addons_root=addons_root)
    for rel, (kind, value) in sorted(wanted.items()):
        path = home / rel
        if kind == "link" and not (path.is_symlink() and str(path.readlink()) == value):
            problems.append(f"~/{rel} is not a link to {value}")
        elif kind == "file" and not (path.is_file() and path.read_text(encoding="utf-8") == value):
            problems.append(f"~/{rel} differs from its render")
        elif kind == "servers":
            try:
                have = registered(path)
            except ValueError as error:
                problems.append(f"~/{rel} does not parse: {error}")
                continue
            if any(comparable(have.get(name), path.suffix == ".toml") != server for name, server in json.loads(value).items()):
                problems.append(f"~/{rel} does not register el-capitan's MCP servers (elcap, elcap-ops) as rendered")
        elif kind == "hooks" and cursor.our_hooks(path) != json.loads(value)["hooks"]:
            problems.append(f"~/{rel} does not register el-capitan's hooks as rendered")
    warnings, covered = disabled_addons(checkout, home, wanted, addons_root)
    missing = missing_addons(checkout, home, addons_root=addons_root)
    stale = [] if missing else sorted(set(load(home).get("rendered", [])) - set(wanted) - set(covered))
    return problems + [f"~/{rel} is installed but no adapter renders it" for rel in stale], warnings + missing


def main(argv: list[str]) -> int:
    # `--dry-run` at any position; `refresh`, which writes through no sink, refuses it
    fs, argv = Writes(dry="--dry-run" in argv), [argument for argument in argv if argument != "--dry-run"]
    addons, argv = adapters.addon_flags(argv)  # `--addon <name>`, repeatable: `apply` only
    try:
        match argv:
            case ["show", harness, path, home, checkout]:
                print(adapters.adapter(harness).render(Path(checkout), Path(home))[path][1], end="")
                return 0
            case ["servers", file, home, *flag] if flag in ([], ["--remove"]):  # <dir>/.claude.json
                servers = json.loads(adapters.elcap_servers(Path(home), claude_code.ID))
                set_servers(Path(file), servers, remove=flag == ["--remove"], fs=fs)
                return 0
            case ["refresh", home] if not fs.dry and not addons:
                changed, warnings = refresh(Path(home))
                lines = [f"elcap: re-rendered {changed} stale file(s) (agents, always-on rules)"] if changed else []
                lines += [f"elcap: warning: {line}" for line in warnings]
                if code := stale_install(load(Path(home)).get("venv") or {}):
                    lines.append(f"elcap: warning: the tools and hooks run older code than the checkout's HEAD; {code}")
                print("\n".join(lines), end="\n" if lines else "")
                return 0
            case ["apply", home, checkout]:
                print("\n".join(apply(Path(checkout), Path(home), fs, addons)))
                return 0
            case ["diff", home, checkout] if not addons:
                problems, warnings = diff(Path(checkout), Path(home))
                lines = problems + [f"warning: {line}" for line in warnings]
                print("\n".join(lines), end="\n" if lines else "")
                return 1 if problems else 0
    except (OSError, ValueError, KeyError) as error:
        print(f"harness_install: {error}", file=sys.stderr)
        return 2
    usage = (
        "apply <home> <checkout> [--addon <name> ...] [--dry-run] | diff <home> <checkout> | refresh <home> "
        "| show <harness> <path> <home> <checkout> | servers <file> <home> [--remove] [--dry-run]"
    )
    print(f"usage: harness_install {usage}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
