"""The command catalog and basename naming: entry fields, resolution, launchers, and the installed surface.

Every `tools` entry is an `elcap <command>` (`name` is the command; its module is `elcap_<snake_case>.py` in the directory
its audience fixes, listed in `COMMANDS` of `scripts/elcap.py`). `~/.agent/bin` links only `elcap`, the one pyproject launcher.
Everything else in the tree is a snake_case module or a data file, found on disk, never listed. A tree-wide check catches an
entry point or a hyphenated file the catalog does not list.
"""

from __future__ import annotations

import ast
import json
import re
import tomllib
from pathlib import Path

from scripts.maintenance.lint_files import rel

MANIFEST = "src/tools.json"
LAUNCHER = "elcap"
COMMAND_NAME = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
# A retired per-command launcher file name (a command with a `.py` suffix); a hyphen cannot appear in a Python import.
LAUNCHER_FILE = re.compile(r"^(?:elcap|crew)-[a-z0-9-]+\.py$")
MODULE_NAME = re.compile(r"^[a-z0-9_]+\.py$")
# A command's directory fixes its audience; install links every entry.
AUDIENCES = {"tools": "agent", "scripts": "owner", "harness": "hook"}
FIELDS = {"name", "dir", "agent_shell", "json_smoke", "disposition", "reason"}
DISPOSITIONS = {"enforce", "package", "specialized skill", "retained agent", "merged", "deleted"}
Findings = list[tuple[str, int, str, str]]
# What a release needs: release-please owns VERSION, CHANGELOG.md and the tags from its manifest.
RELEASE_FILES = (
    "VERSION",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "LICENSE",
    "release-please-config.json",
    ".release-please-manifest.json",
    ".github/workflows/release-please.yml",
    ".github/pull_request_template.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
)


def tool_tree_files(root: Path) -> list[Path]:
    """Every file in the tool tree, so a name is checked wherever it is filed."""
    directory = root / "src"
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.name != "__init__.py")


def read_catalog(root: Path) -> list[dict]:
    """The `tools` entries of the catalog; a missing or unparsable catalog raises ValueError naming the file."""
    path = root / MANIFEST
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))["tools"]
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise TypeError("tools must be a list of objects")
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    return entries


def installed_tool_names(root: Path, *, strict: bool = False) -> set[str]:
    """Basenames the installer links into `~/.agent/bin`: only `elcap`. Unreadable is empty unless `strict`."""
    try:
        read_catalog(root)
    except ValueError:
        if strict:
            raise
        return set()
    return {LAUNCHER}


def catalog_path(root: Path, entry: dict) -> Path:
    """The module a catalog entry's command runs under its `dir`: `elcap_<snake_case>.py`."""
    return root / "src" / str(entry.get("dir", ".")) / f"elcap_{str(entry.get('name')).replace('-', '_')}.py"


def command_module(entry: dict) -> str:
    """The dotted module `COMMANDS` maps the entry's command to."""
    return f"{str(entry['dir']).replace('/', '.')}.{catalog_path(Path(), entry).stem}"


def dispatch_table(root: Path) -> dict[str, str]:
    """`COMMANDS` of `scripts/elcap.py`, read without importing; empty when missing or not a literal dict."""
    try:
        tree = ast.parse((root / "src" / "scripts" / "elcap.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "COMMANDS" for t in node.targets):
            try:
                table = ast.literal_eval(node.value)
            except ValueError:
                return {}
            return {k: v for k, v in table.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(table, dict) else {}
    return {}


def lint_entry(root: Path, entry: dict, commands: dict[str, str]) -> Findings:
    """One entry: known fields, a command name, an audience directory, its module and its `COMMANDS` row."""
    name = entry.get("name")
    if not isinstance(name, str) or not isinstance(entry.get("dir"), str):
        return [(MANIFEST, 1, "invalid-tool-catalog", "every catalog entry needs a string name and dir")]
    findings: Findings = []
    if unknown := sorted(entry.keys() - FIELDS):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: unknown field {', '.join(unknown)}; the fields are {', '.join(sorted(FIELDS))}"))
    if "agent_shell" in entry and not isinstance(entry["agent_shell"], str):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: agent_shell names the owning skill, a string"))
    if "disposition" in entry and entry.get("disposition") not in DISPOSITIONS:
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: disposition is one of {', '.join(sorted(DISPOSITIONS))}"))
    if "reason" in entry and (not isinstance(entry.get("reason"), str) or not entry["reason"].strip()):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: reason explains why the disposition exists"))
    if not COMMAND_NAME.match(name):
        findings.append((MANIFEST, 1, "command-name", f"{name}: a command is lowercase words joined by hyphens, run as `elcap {name}`"))
    if entry["dir"].split("/")[0] not in AUDIENCES:
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: dir is one of {', '.join(AUDIENCES)}, which fixes its audience"))
    path = catalog_path(root, entry)
    if not path.is_file():
        findings.append((MANIFEST, 1, "cataloged-tool-unavailable", f"{name} has no module at {rel(root, path)}"))
    elif commands.get(name) != command_module(entry):
        findings.append(
            (
                MANIFEST,
                1,
                "cataloged-tool-unavailable",
                f'{name}: tools.json catalogs it, so COMMANDS in src/scripts/elcap.py needs "{name}": "{command_module(entry)}"',
            )
        )
    return findings


def tree_naming(root: Path, cataloged: set[Path]) -> Findings:
    """Every tree file is a snake_case module or a data file; an entry point the catalog does not list is reported."""
    findings: Findings = []
    for path in tool_tree_files(root):
        if path in cataloged or path.suffix not in {".py", ".sh"}:
            continue
        entry_point = path.name.startswith("elcap_") and rel(root, path.parent).removeprefix("src/") in AUDIENCES
        if LAUNCHER_FILE.match(path.name) or entry_point:
            findings.append((rel(root, path), 1, "uncataloged-tool", f"{path.name} is a command but absent from tools.json"))
        elif not MODULE_NAME.match(path.name):
            findings.append(
                (rel(root, path), 1, "tool-name", f"{path.name} is neither a cataloged command module nor a snake_case module; rename it like review_status.py")
            )
    return findings


def lint_tool_catalog(root: Path) -> Findings:
    """Validate the installed command surface without executing it."""
    manifest = root / MANIFEST
    if not manifest.exists():
        return [("src", 1, "missing-tool-catalog", "add tools.json")]
    try:
        entries = read_catalog(root)
    except ValueError as error:
        return [(MANIFEST, 1, "invalid-tool-catalog", str(error))]
    names = [entry.get("name") for entry in entries]
    findings: Findings = []
    if len(names) != len(set(map(str, names))):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", "command names must be unique"))
    pyproject = root / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["scripts"] if pyproject.is_file() else {}
    if pyproject.is_file() and scripts != {LAUNCHER: "scripts.elcap:main"}:
        findings.append(
            (
                "pyproject.toml",
                1,
                "cataloged-tool-unavailable",
                f'[project.scripts] is only {LAUNCHER} = "scripts.elcap:main"; commands run as `elcap <command>`',
            )
        )
    commands = dispatch_table(root)
    for entry in entries:
        findings.extend(lint_entry(root, entry, commands))
    findings.extend(tree_naming(root, {catalog_path(root, entry) for entry in entries}))
    return findings


def lint_release_files(root: Path) -> Findings:
    """The release files exist, VERSION equals the manifest, and release-please starts from a bootstrap commit.

    With no tag and no `bootstrap-sha`, release-please would build its first release from all of history.
    """
    findings: Findings = [(name, 1, "release-files", f"{name} is missing") for name in RELEASE_FILES if not (root / name).is_file()]
    try:
        config = json.loads((root / "release-please-config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        config = None
    if isinstance(config, dict) and not config.get("bootstrap-sha"):
        findings.append(("release-please-config.json", 1, "release-files", "no bootstrap-sha: the first release would cover the whole history"))
    try:
        recorded = json.loads((root / ".release-please-manifest.json").read_text(encoding="utf-8")).get(".")
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, json.JSONDecodeError, AttributeError):
        return findings
    if recorded != version:
        findings.append(("VERSION", 1, "release-files", f"VERSION {version} differs from the manifest's {recorded}"))
    return findings
