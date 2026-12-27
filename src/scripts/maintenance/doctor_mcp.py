"""`elcap doctor`'s MCP checks: the role map against the discovered servers (`mcp_roles`), and each role per harness.

A role naming a server no local config registers is a WARN `check_mcp` skips (a note for a claude.ai connector, which
none registers); a server with no role, or one the repo's `mcp:` line names outside the map, a note; a missing
capability a WARN naming server and place, but a note for Cursor, which install covers whether or not it is used; each
fix the owner's to run. A Claude Code config dir is checked at user level, from its plugin manifests,
and for projects with elcap work (a task's `repo_remote_url` against the origin). Unreadable files count as empty.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from core.memory.memory_paths import known_repositories
from harness.runtime import mcp_roles
from harness.runtime.config import shown as tilde
from harness.targets import claude_code, cursor
from harness.targets.adapters import OWNER_ONLY, REVISION_ENV, names_in, read_object
from harness.targets.claude_code import config_files as claude_files
from lib import env
from lib.files import agents_setting
from lib.git import repo_name_from_url
from lib.runtime import RuntimePaths
from scripts.maintenance.doctor_checks import RERUN, Line, capped

CAPABILITIES = tuple(mcp_roles.ROLES.items())
SET_ROLES = "owner: run elcap doctor --mcp docs=<server>,... code_search=<server>,..."
MCP_HOWTO = f"no MCP server has a role, so none is checked or allowlisted; {SET_ROLES}"
MCP_INVALID = "the mcp section of ~/.agent/config.json is not valid (see the config line), so no MCP server is checked"
UNCHECKED = "servers from claude.ai connectors are not checked"
NONE_IN_DIR = "no configured MCP servers in {}: el-capitan agents in sessions on it use text search"


def assigned(wanted: dict[str, list[str]]) -> frozenset[str]:
    """Every server name the role map gives a role."""
    return frozenset(name for role in mcp_roles.ROLES for name in wanted.get(role) or [])


def check_roles(home: Path, wanted: dict[str, list[str]] | None, cwd: Path, environ: dict[str, str]) -> list[Line]:
    """Each role name no local config registers (WARN, with the registered names; a note for a connector), the registered servers with no
    role, and the servers the repo's AGENTS.md `mcp:` line names outside the role map (notes). Nothing with an
    invalid map."""
    if wanted is None:
        return []
    repo, names = repo_root(cwd), assigned(wanted)
    found = mcp_roles.discover(home, environ, repo, names)
    listed = ", ".join(found) or "none"
    lines = [
        Line("note", "mcp", f"mcp.{role} names {name}, a claude.ai connector, which no local config registers")
        if name.startswith(claude_code.CONNECTOR)
        else Line("WARN", "mcp", f"mcp.{role} names {name}, which {mcp_roles.UNLISTED}; registered: {listed}; register it, or {SET_ROLES}")
        for role in mcp_roles.ROLES
        for name in wanted.get(role) or []
        if name not in found
    ]
    if spare := sorted(set(found) - names):
        lines.append(Line("note", "mcp", f"registered with no role, so no el-capitan agent uses them: {', '.join(spare)}; to use one, {SET_ROLES}"))
    try:
        declared = mcp_roles.parse(agents_setting(repo, "mcp")) if repo else None
    except ValueError as error:
        return [*lines, Line("WARN", "mcp", f"{repo}/AGENTS.md: {error}; the home role map applies until you fix the `mcp:` line")]
    if outside := sorted({name for given in (declared or {}).values() for name in given} - names):
        text = f"{repo}/AGENTS.md mcp: names {', '.join(outside)}, outside the home role map, so no agent is allowlisted for it; {SET_ROLES}"
        lines.append(Line("note", "mcp", text))
    return lines


def check_role_servers(home: Path, wanted: dict[str, list[str]] | None, cwd: Path, environ: dict[str, str]) -> list[Line]:
    """`check_roles`, then `check_mcp` over the role names some harness registers: a name `check_roles` reports is not
    reported again per config dir."""
    if wanted is None:
        return check_mcp(home, None, cwd, environ)
    found = mcp_roles.discover(home, environ, repo_root(cwd), assigned(wanted))
    seen = {role: [name for name in wanted.get(role) or [] if name in found] for role in mcp_roles.ROLES}
    checked = check_mcp(home, seen, cwd, environ) if any(seen.values()) or not assigned(wanted) else []
    return [*check_roles(home, wanted, cwd, environ), *checked]


def elcap_repositories(home: Path) -> set[str]:
    """The repositories el-capitan keeps memory for: the ones it has worked in."""
    return known_repositories(None, RuntimePaths.default(home))


def available(
    config: dict, settings: dict, repo: Path | None, installs: list[tuple[str, str | None, set[str]]], home: Path
) -> tuple[set[str], dict[str, set[str]]]:
    """The user-level servers, and per project with elcap work the servers it can reach: user ones it did not
    disable, its own, its enabled plugins', and the repo `.mcp.json` ones that are approved (by name, or all) and
    not disabled."""
    known, projects = elcap_repositories(home), config.get("projects")
    user = names_in(config, "mcpServers") | provided(installs, enabled_plugins(settings, None), None)
    pairs = projects.items() if isinstance(projects, dict) else []
    entries = {key: value for key, value in pairs if isinstance(value, dict)}
    if repo:
        entries.setdefault(str(repo), {})
    shared = claude_code.shared_servers(repo)
    reach = {}
    for project, entry in entries.items():
        url = origin_url(Path(project), home)
        if url is None or repo_name_from_url(url) not in known:
            continue
        approve_all = True in (entry.get("enableAllProjectMcpServers"), settings.get("enableAllProjectMcpServers"))
        approved = shared if approve_all else shared & (names_in(entry, "enabledMcpjsonServers") | names_in(settings, "enabledMcpjsonServers"))
        approved = approved - names_in(entry, "disabledMcpjsonServers") if project == str(repo) else set()
        enabled = enabled_plugins(settings, Path(project))
        plugged = provided(installs, enabled, None) | provided(installs, enabled, os.path.realpath(project))
        inherited = (names_in(config, "mcpServers") | plugged) - names_in(entry, "disabledMcpServers")
        reach[project] = inherited | names_in(entry, "mcpServers") | approved
    return user, reach


def claude_capability(where: str, names: set[str], user: set[str], reach: dict[str, set[str]]) -> Line:
    """One capability in one config dir: ok when every el-capitan project (or, with none, the user level) reaches a
    server; otherwise a WARN naming the server and the projects that lack it."""
    missing = sorted(project for project, servers in reach.items() if not servers & names)
    if not missing and (reach or user & names):
        found = "at user level" if user & names else f"in every project ({len(reach)})"
        return Line("ok", "mcp", f"{where} {found}")
    gaps = f" for {len(missing)} of {len(reach)} projects with elcap work: {capped(missing)}" if reach else " at user level"
    return Line("WARN", "mcp", f"{where} missing{gaps}; register one of them there, or change the role map ({SET_ROLES})")


def check_elcap_servers(home: Path, environ: dict[str, str]) -> list[Line]:
    """No owner-only elcap tool is allowlisted, and every el-capitan server registration carries the installed revision."""
    banned = {"mcp__elcap-ops", "mcp__crew-ops", "mcp__elcap-ops__*", *(f"mcp__elcap-ops__{tool}" for tool in OWNER_ONLY)}
    lines, registered = [], [read_object(home / cursor.MCP)]
    for directory, config_file in claude_files(home, environ):
        permissions = read_object(directory / "settings.json").get("permissions")
        allowed = sorted(banned & names_in(permissions, "allow")) if isinstance(permissions, dict) else []
        if allowed:
            text = f"{tilde(directory, home)}/settings.json allowlists owner-only tools: {', '.join(allowed)}; remove them so each call asks"
            lines.append(Line("WARN", "mcp", text))
        registered.append(read_object(config_file))
    servers = [config.get("mcpServers") or {} for config in registered]
    if any(
        not env.read("REVISION", environ=entry.get("env") or {})
        for found in servers
        for name, entry in found.items()
        if name in ("elcap", "elcap-ops", "crew", "crew-ops")
    ):
        lines.append(Line("WARN", "mcp", f"an el-capitan server is registered with an empty {REVISION_ENV}, so a new install does not restart it{RERUN}"))
    stale = sorted({name for found in servers for name, entry in found.items() if name in ("elcap", "elcap-ops") and not serves_through_elcap(name, entry)})
    if stale:
        lines.append(Line("WARN", "mcp", f"{', '.join(stale)} not registered as `elcap mcp <server>` (a retired launcher or other arguments){RERUN}"))
    return lines


def serves_through_elcap(name: str, entry: object) -> bool:
    """A registration runs the `elcap` launcher with the arguments `mcp <name>`."""
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    return isinstance(command, str) and Path(command).name == "elcap" and entry.get("args") == ["mcp", name]


def check_mcp(home: Path, wanted: dict[str, list[str]] | None, cwd: Path, environ: dict[str, str]) -> list[Line]:
    """The docs and code-search capabilities by the `mcp` config's server names, per harness; a gap is a WARN, in Cursor a note.

    `wanted` is None when the config is invalid: one note says so and nothing is checked.
    """
    if wanted is None:
        return [Line("note", "mcp", MCP_INVALID)]
    capabilities = [(label, set(wanted.get(key) or [])) for key, label in CAPABILITIES if wanted.get(key)]
    if not capabilities:
        return [Line("note", "mcp", MCP_HOWTO)]
    repo = repo_root(cwd)
    configured = set().union(*(names for _, names in capabilities))
    lines = []
    for index, (directory, config_file) in enumerate(claude_files(home, environ)):
        settings = read_object(directory / "settings.json")
        installs = plugin_installs(directory, configured)
        user, reach = available(read_object(config_file), settings, repo, installs, home)
        # The primary dir keeps its WARNs; an extra dir with nothing configured is a note.
        if index and not (user | set().union(*reach.values())) & configured:
            lines.append(Line("note", "mcp", NONE_IN_DIR.format(tilde(directory, home))))
            continue
        lines += [
            claude_capability(f"Claude Code {tilde(directory, home)}: {label} ({', '.join(sorted(names))})", names, user, reach)
            for label, names in capabilities
        ]
    reachable = cursor.registered_servers(home, environ, repo, frozenset(configured))
    sources = f"~/{cursor.MCP}" + (f" or the repo's {cursor.MCP}" if repo else "")
    lines += [
        Line("ok", "mcp", f"Cursor: {label} ({', '.join(sorted(reachable & names))})")
        if reachable & names
        else Line("note", "mcp", f"Cursor: {label} missing: none of {', '.join(sorted(names))} in {sources}")
        for label, names in capabilities
    ]
    return [*lines, Line("note", "mcp", UNCHECKED)]


def plugin_installs(directory: Path, names: set[str]) -> list[tuple[str, str | None, set[str]]]:
    """(plugin id, project path or None for user scope, the configured names it provides) per install in the dir's
    `plugins/installed_plugins.json` (`claude_code.plugin_provides`)."""
    pairs = claude_code.installs(directory)
    plugins = {plugin_id.split("@")[0] for plugin_id, _ in pairs}
    found = []
    for plugin_id, install in pairs:
        served = names & claude_code.plugin_provides(plugin_id, install, plugins, frozenset(names))
        scope = None if install.get("scope") == "user" else install.get("projectPath")
        if served and (scope is None or isinstance(scope, str)):
            found.append((plugin_id, os.path.realpath(scope) if scope else None, served))
    return found


def enabled_plugins(settings: dict, project: Path | None) -> dict:
    """`enabledPlugins` for one place: the config dir's settings, overridden for a project by its
    project settings (`settings.json`, then `settings.local.json`, in its `claude_code.CONFIG` folder). A plugin absent
    from every one is enabled."""
    local = ("settings.json", "settings.local.json")
    layers = [settings] + ([read_object(project / claude_code.CONFIG / name) for name in local] if project else [])
    merged: dict = {}
    for layer in layers:
        value = layer.get("enabledPlugins")
        merged.update(value if isinstance(value, dict) else {})
    return merged


def provided(installs: list[tuple[str, str | None, set[str]]], enabled: dict, project: str | None) -> set[str]:
    """The names the enabled installs provide at user level (`project` None) or in that project."""
    return set().union(*(served for plugin_id, scope, served in installs if enabled.get(plugin_id) is not False and scope in (None, project)))


def repo_root(cwd: Path) -> Path | None:
    """The nearest directory at or above `cwd` holding `.git`, without running git."""
    return next((path for path in (cwd, *cwd.parents) if (path / ".git").exists()), None)


def config_rows(path: Path) -> list[tuple[str, str, str]]:
    """(section, key, value) rows of one git config file, the section as `name` or `name "sub"`; [] when unreadable."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows, section = [], ""
    for line in text.splitlines():
        if header := re.match(r'\s*\[\s*([\w.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]', line):
            name, sub = header.group(1).lower(), header.group(2)
            section = f'{name} "{sub}"' if sub is not None else name
        elif entry := re.match(r"\s*([\w-]+)\s*=\s*(.*?)\s*$", line):
            rows.append((section, entry.group(1).lower(), entry.group(2).strip('"')))
    return rows


def git_dir_of(project: Path) -> Path | None:
    """The git directory holding the config for `project` or its nearest parent with `.git`; a worktree's `.git`
    file is followed to the main repository through its `commondir`."""
    top = repo_root(project)
    if top is None:
        return None
    dot = top / ".git"
    if not dot.is_file():
        return dot
    try:
        pointer = re.match(r"gitdir:\s*(.+)", dot.read_text(encoding="utf-8"))
        git_dir = top / pointer.group(1).strip() if pointer else None
        if git_dir and (git_dir / "commondir").is_file():
            git_dir = git_dir / (git_dir / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return git_dir


def origin_url(project: Path, home: Path) -> str | None:
    """`remote.origin.url` as git would use it, read without running git: the repository's config, with the
    `url.<base>.insteadOf` rules of that config and the user's (`~/.gitconfig`, `~/.config/git/config`) applied."""
    git_dir = git_dir_of(project)
    rows = config_rows(git_dir / "config") if git_dir else []
    urls = [value for section, key, value in rows if section == 'remote "origin"' and key == "url"]
    if not urls:
        return None
    rules = [
        (value, section[5:-1])
        for config in (home / ".gitconfig", home / ".config" / "git" / "config")
        for section, key, value in config_rows(config) + rows
        if section.startswith('url "') and key == "insteadof"
    ]
    matches = [(prefix, base) for prefix, base in rules if urls[-1].startswith(prefix)]
    if not matches:
        return urls[-1]
    prefix, base = max(matches, key=lambda rule: len(rule[0]))
    return base + urls[-1][len(prefix) :]
