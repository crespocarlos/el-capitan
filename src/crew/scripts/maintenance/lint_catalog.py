"""The command catalog and basename naming: entry fields, resolution, launchers, and the installed surface.

Every `tools` entry is a command `~/.agent/bin` links (`crew-` prefix; its module is `crew_<snake_case>.py` in the directory
its audience fixes, with a pyproject launcher). Everything else in the tree is a snake_case module or a data file,
found on disk, never listed. A tree-wide check catches an entry point or a hyphenated file the catalog does not list.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from crew.scripts.maintenance.lint_files import rel

MANIFEST = "src/crew/tools.json"
# A hyphen cannot appear in a Python import, so a command basename and a module name never collide.
COMMAND_NAME = re.compile(r"^crew-[a-z0-9-]+\.py$")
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
    directory = root / "src/crew"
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
    """Basenames the installer links into `~/.agent/bin`: every catalog entry. Unreadable is empty unless `strict`."""
    try:
        entries = read_catalog(root)
    except ValueError:
        if strict:
            raise
        entries = []
    return {entry["name"] for entry in entries if isinstance(entry.get("name"), str)}


def catalog_path(root: Path, entry: dict) -> Path:
    """The file a catalog entry names under its `dir`; a Python command's module is snake_case."""
    name = str(entry.get("name"))
    if name.endswith(".py"):
        name = name.replace("-", "_")
    return root / "src/crew" / str(entry.get("dir", ".")) / name


def launcher_target(entry: dict) -> str:
    """The `[project.scripts]` value that makes a Python command's launcher."""
    return f"crew.{str(entry['dir']).replace('/', '.')}.{catalog_path(Path(), entry).stem}:main"


def lint_entry(root: Path, entry: dict, scripts: dict) -> Findings:
    """One entry: known fields, a command basename, an audience directory, its module and its launcher."""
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
        findings.append((MANIFEST, 1, "command-name", f"{name}: a command matches ^crew-[a-z0-9-]+\\.py$"))
    if entry["dir"].split("/")[0] not in AUDIENCES:
        findings.append((MANIFEST, 1, "invalid-tool-catalog", f"{name}: dir is one of {', '.join(AUDIENCES)}, which fixes its audience"))
    path = catalog_path(root, entry)
    if not (name.endswith(".py") and path.is_file()):
        findings.append((MANIFEST, 1, "cataloged-tool-unavailable", f"{name} is not a Python command at {rel(root, path)}"))
    elif scripts.get(name) != launcher_target(entry):
        needed = f'"{name}" = "{launcher_target(entry)}"'
        findings.append((MANIFEST, 1, "cataloged-tool-unavailable", f"{name}: tools.json catalogs it, so pyproject.toml [project.scripts] needs {needed}"))
    return findings


def tree_naming(root: Path, cataloged: set[Path]) -> Findings:
    """Every tree file is a snake_case module or a data file; an entry point the catalog does not list is reported."""
    findings: Findings = []
    for path in tool_tree_files(root):
        if path in cataloged or path.suffix not in {".py", ".sh"}:
            continue
        entry_point = path.name.startswith("crew_") and rel(root, path.parent).removeprefix("src/crew/") in AUDIENCES
        if COMMAND_NAME.match(path.name) or entry_point:
            findings.append((rel(root, path), 1, "uncataloged-tool", f"{path.name} is a command but absent from tools.json"))
        elif not MODULE_NAME.match(path.name):
            findings.append(
                (rel(root, path), 1, "tool-name", f"{path.name} is neither a crew- command nor a snake_case module; rename it like review_status.py")
            )
    return findings


def lint_tool_catalog(root: Path) -> Findings:
    """Validate the installed command surface without executing it."""
    manifest = root / MANIFEST
    if not manifest.exists():
        return [("src/crew", 1, "missing-tool-catalog", "add tools.json")]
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
    for entry in entries:
        findings.extend(lint_entry(root, entry, scripts))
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
