"""What a module under `src/` may import and call: the rules `lint_python` runs per module.

`package-direction` (the edges in TOOLS.md `package-edges`), `direct-git` (git argv only in `lib/git.py`),
`agent-root-literal` (the `.agent` root joined only in `lib/runtime.py`),
`no-cwd-git` (no tool reads git from the process cwd), `no-sibling-subprocess` (logic is imported, not run as a
process) and `no-systemexit-str` (exit messages through `lib.cli.fail`).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from lib.markdown import fenced_blocks
from scripts.maintenance.lint_files import rel

GIT_LIBRARY = Path("lib") / "git.py"
RUNTIME_LIBRARY = Path("lib") / "runtime.py"
AGENT_ROOT = ".agent"
PACKAGES = ("core", "harness", "lib", "scripts", "tools")  # the top-level modules of `src/`
SIBLING_COMMAND = re.compile(r"^(elcap-[a-z0-9-]+\.py|\w+\.elcap_\w+)$")
# A process is the point here, not a way to reach logic: the run must outlive its caller, or show as typed.
SIBLING_PROCESS_ALLOWED = {"tools/elcap_mcp.py": "a fresh interpreter so the server never serves old modules"}
NO_CWD_PACKAGES = ("core", "tools")
# The names `core` may import from each harness module (`package-direction`): core reads no adapter render itself, only
# the rendered skill set and the add-ons the install manifest enables (`guidance.run_skills`), through `adapters`.
HARNESS_GROUPS = ("targets", "install", "runtime")  # the subpackages of `harness`; the module name is what follows
CORE_HARNESS_NAMES = {
    "adapters": {"addon_dirs", "enabled", "skills"},
    "install_blocks": {"config_dirs"},
    "elcap_hook": {"capture_stalled"},
    "mcp_roles": {"NAMES_RULE", "ROLES", "SERVERS_HEADING", "repo_roles", "server_names", "servers_section"},
}
Finding = tuple[str, int, str, str]
Parsed = dict[Path, tuple[str, ast.Module]]


def declared_edges(root: Path) -> dict[str, set[str]] | None:
    """`{package: packages it may import}` from the `package-edges` block of TOOLS.md, or None without one."""
    try:
        found = fenced_blocks((root / "src/TOOLS.md").read_text(encoding="utf-8"), "package-edges")
    except OSError:
        return None
    if not found:
        return None
    edges: dict[str, set[str]] = {}
    for line in found[0].splitlines():
        source, _, targets = line.partition("->")
        if source.strip():
            edges[source.strip()] = set(targets.split())
    return edges


def absolute(tree: ast.AST, package: tuple[str, ...]) -> list[tuple[int, str, str]]:
    """`(line, module, name)` of every import, those inside functions included, a relative one resolved against the
    module's `package` (`("core", "review")`); `import a.b` has the name ""."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name, "") for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = list(package[: len(package) - node.level + 1]) if node.level else []
            module = ".".join([*base, *(node.module.split(".") if node.module else [])])
            found += [(node.lineno, module, alias.name) for alias in node.names]
    return found


def imported(tree: ast.AST, package: tuple[str, ...]) -> list[tuple[int, str]]:
    """`(line, package)` of every import of one of `PACKAGES`."""
    return [(line, module.split(".")[0]) for line, module, _ in absolute(tree, package) if module.split(".")[0] in PACKAGES]


def harness_names(tree: ast.AST, package: tuple[str, ...]) -> list[tuple[int, str, str]]:
    """`(line, harness module, name)` of every `harness` import, whichever of its `HARNESS_GROUPS` holds the module;
    a whole module has the name "", and `import harness` the module "" too."""
    found = []
    for line, module, name in absolute(tree, package):
        parts = module.split(".")
        if parts[:1] == ["harness"]:
            rest = parts[1:]
            if rest and rest[0] in HARNESS_GROUPS:
                rest = rest[1:]
            found.append((line, rest[0], name) if rest else (line, name, ""))
    return found


def core_harness_names(name: str, tree: ast.AST, package: tuple[str, ...]) -> list[Finding]:
    """`core` imports from `harness` only the names `CORE_HARNESS_NAMES` lists."""
    found = []
    for line, module, imported_name in harness_names(tree, package):
        allowed = CORE_HARNESS_NAMES.get(module, set())
        if imported_name not in allowed:
            what, source = imported_name or "the whole module", ".".join(["harness", module] if module else ["harness"])
            only = ", ".join(sorted(allowed)) or "nothing"
            found.append((name, line, "package-direction", f"core imports {what} from {source}; CORE_HARNESS_NAMES allows {only}"))
    return found


def check_package_direction(root: Path, parsed: Parsed) -> list[Finding]:
    """An import into another package follows an edge `package-edges` in TOOLS.md declares; `core` takes from `harness`
    only the names `CORE_HARNESS_NAMES` lists."""
    tools = root / "src"
    edges = declared_edges(root)
    if edges is None:
        return [("src/TOOLS.md", 1, "package-direction", "no ```package-edges block declares the imports")]
    found = []
    for path, (_, tree) in parsed.items():
        parts = path.relative_to(tools).parts
        source, package = parts[0], parts[:-1]
        for line, target in imported(tree, package):
            if target != source and target not in edges.get(source, set()):
                found.append(
                    (rel(root, path), line, "package-direction", f"{source} imports {target}; TOOLS.md package-edges does not allow {source} -> {target}")
                )
        if source == "core":
            found += core_harness_names(rel(root, path), tree, package)
    return found


def is_git_argv(node: ast.AST) -> bool:
    """True for a list or tuple literal whose first element is the string `git`."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return False
    first = node.elts[0]
    return isinstance(first, ast.Constant) and first.value == "git"


def check_direct_git(name: str, relative: Path, tree: ast.AST) -> list[Finding]:
    """No module outside `lib/git.py` writes a git argv; one runner owns the error shape."""
    if relative == GIT_LIBRARY:
        return []
    return [(name, node.lineno, "direct-git", "build the argv in lib/git.py instead") for node in ast.walk(tree) if is_git_argv(node)]


def check_agent_root(name: str, relative: Path, tree: ast.AST) -> list[Finding]:
    """No module outside `lib/runtime.py` joins the `.agent` root onto a path; `RuntimePaths` owns where it is
    (`ELCAP_AGENT_HOME`). A docstring or a message that names `~/.agent` is text, not a join."""
    if relative == RUNTIME_LIBRARY:
        return []
    return [
        (name, node.lineno, "agent-root-literal", "take the location from RuntimePaths (lib/runtime.py) instead of joining `.agent`")
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Div)
        and isinstance(node.right, ast.Constant)
        and isinstance(node.right.value, str)
        and (node.right.value == AGENT_ROOT or node.right.value.startswith(AGENT_ROOT + "/"))
    ]


def cwd_spellings(tree: ast.AST) -> set[str]:
    """The spellings that call the process cwd: `Path.cwd`, `os.getcwd`, and a `getcwd` imported by name."""
    imported = (node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == "os")
    return {"Path.cwd", "pathlib.Path.cwd", "os.getcwd"} | {alias.asname or alias.name for node in imported for alias in node.names if alias.name == "getcwd"}


def check_no_cwd_git(name: str, relative: Path, tree: ast.AST) -> list[Finding]:
    """A tool reads no process cwd, so its git and gh run in the call's root: an MCP server starts wherever the session
    did. lib/git's `root: Path` types keep a None root out; this catches the cwd read itself. The one exemption is an
    argparse option's `default=`, where the owner's cwd is the documented default."""
    if relative.parts[0] not in NO_CWD_PACKAGES:
        return []
    cwd = cwd_spellings(tree)
    options = (node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument")
    defaults = {id(item.value) for option in options for item in option.keywords if item.arg == "default"}
    calls = (node for node in ast.walk(tree) if isinstance(node, ast.Call) and id(node) not in defaults and ast.unparse(node.func) in cwd)
    return [(name, node.lineno, "no-cwd-git", f"{ast.unparse(node.func)}() reads the process cwd; pass the call's root") for node in calls]


def imports_subprocess(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Import)
        and any(alias.name == "subprocess" for alias in node.names)
        or isinstance(node, ast.ImportFrom)
        and node.module == "subprocess"
        for node in ast.walk(tree)
    )


def sibling_command_literals(tree: ast.AST) -> list[ast.Constant]:
    """`elcap-*.py` literals used as a path or an argv element, not as prose or a `prog=` keyword."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            candidates = [node.right]
        elif isinstance(node, ast.Call):
            candidates = list(node.args)
        elif isinstance(node, (ast.List, ast.Tuple)):
            candidates = list(node.elts)
        else:
            continue
        found.extend(item for item in candidates if isinstance(item, ast.Constant) and isinstance(item.value, str) and SIBLING_COMMAND.match(item.value))
    return found


def check_sibling_subprocess(name: str, relative: Path, tree: ast.AST) -> list[Finding]:
    """A module that runs subprocesses does not run a sibling command; it imports the logic."""
    if relative.as_posix() in SIBLING_PROCESS_ALLOWED or not imports_subprocess(tree):
        return []
    return [
        (name, node.lineno, "no-sibling-subprocess", f"{node.value} is run as a process; import the module that holds its logic")
        for node in sibling_command_literals(tree)
    ]


def called_name(node: ast.Call) -> str:
    """`SystemExit` for `builtins.SystemExit(...)` or `SystemExit(...)`, else ""."""
    function = node.func
    if isinstance(function, ast.Attribute):
        return function.attr
    return function.id if isinstance(function, ast.Name) else ""


def check_cli(name: str, tree: ast.AST) -> list[Finding]:
    """An exit message goes through `lib.cli.fail` (exit 2), never `raise SystemExit("message")` (exit 1)."""
    found: list[Finding] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Raise)
            and isinstance(node.exc, ast.Call)
            and called_name(node.exc) == "SystemExit"
            and node.exc.args
            and isinstance(node.exc.args[0], (ast.JoinedStr, ast.Constant))
            and isinstance(getattr(node.exc.args[0], "value", ""), str)
        ):
            found.append((name, node.lineno, "no-systemexit-str", "exits 1; use lib.cli.fail(message), which exits 2"))
    return found
