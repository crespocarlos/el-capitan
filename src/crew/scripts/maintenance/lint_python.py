#!/usr/bin/env python3
"""Repository-specific rules for the Python under `src/crew/`; Ruff owns the generic ones.

`module-size` and `small-module` (a module holds 100 to 400 lines), `single-owner`, `prose-in-code` (model-facing
prose lives in templates), `one-renderer` (documents are `lib.markdown` Sections), `pipe-read-eof` (`evals/` too),
and the import and call rules of `lint_imports`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from crew.scripts.maintenance.lint_files import rel
from crew.scripts.maintenance.lint_imports import (
    Finding,
    Parsed,
    check_cli,
    check_direct_git,
    check_no_cwd_git,
    check_package_direction,
    check_sibling_subprocess,
)

MAX_MODULE_LINES = 400
MIN_MODULE_LINES = 100
# A module under the floor that stays its own file, and why.
SMALL_MODULE_ALLOWED = {
    "core/task/vocabulary.py": "the py39 status guard loads task_status.py by path, so this cannot join it",
    "harness/hooks_retirement.py": "the removed-command-form exemption (`lint_writing.RETIRED_LIST`) covers this list and nothing else",
}
HARNESS = "harness"  # a harness adapter is `harness/<id>.py` beside its `<id>.json`: `adapters.adapter` imports it by id
SINGLE_OWNER_FUNCTIONS = (
    "atomic_write",
    "gh",
    "read_json_object",
    "slug_from_url",
    "utc_stamp",
    "parse_stamp",
    "fenced_blocks",
    "frontmatter",
    "front_lines",
    "spec_meta",
    "status_of",
    "with_status",
)
# A string in code (not a docstring) only its owner may hold: the PROGRESS.md path, a remote-URL regex, and the
# fence, frontmatter, hunk-header and spec-status patterns.
SINGLE_OWNER_TEXT = (
    ("lib/markdown.py", re.compile(r"\^`{3}|\\A-{3}|-\{3,"), "fences and frontmatter are read by lib.markdown"),
    ("core/review/review_parse.py", re.compile(r"\^@{2} -"), "a hunk header is parsed by review_parse.HUNK_HEADER"),
    ("core/task/task_status.py", re.compile(r"\^statu[s]:"), "a spec's status: is read by task_status.status_of"),
    ("core/task/task_progress.py", re.compile(r"^(?:.*/)?PROGRESS\.md$"), "PROGRESS.md is read and appended through task_progress"),
    ("lib/git.py", re.compile(r"\[:/\].*\(\?:\\\.git\)\?"), "owner/repo is parsed by lib.git.slug_from_url"),
)
# A literal this long with two sentences is prose a model reads: it belongs in a `prompts/*.md` template (`lib.markdown.fill`).
PROSE_CHARS = 200
PROSE_SENTENCES = 2
# A phrase that addresses the model marks a prompt line at any length.
PROSE_PHRASES = re.compile(r"(?i)\bread\s+it\s+in\s+full\b|\byour\s+reply\b|\breply\s+as\b|\bdeliver\s+now\b")
SENTENCE_END = re.compile(r"[\w)`'\"][.!?](?:\s|$)")
RENDERER = Path("lib") / "markdown.py"
SEPARATOR = "\n" + "-" * 3 + "\n"  # a `---` line; spelled in parts so this file passes its own check
HEADING_WITH_TEXT = re.compile(r"(?:\A|\n)#{1,6} [^\n]*\n")  # a heading line ended by its newline, bare or with text after it
HEADING_START = re.compile(r"\A#{1,6} ")
MARKER_ONLY = re.compile(r"\A(?:#{1,6} [^\n]*|---)\Z")  # a heading line, or the separator, alone in a literal
CONSTANT_NAME = re.compile(r"\A_?[A-Z][A-Z0-9_]*\Z")
ENUM_BASE = re.compile(r"(?:Enum|Flag)\Z")  # an Enum class is a declaration, so it does not end the constants block


def module_files(root: Path) -> list[Path]:
    """Every Python file under `src/crew/`, in every package, so a new package is covered."""
    tools = root / "src/crew"
    if not tools.is_dir():
        return []
    return sorted(path for path in tools.rglob("*.py") if "__pycache__" not in path.parts)


def parse_modules(root: Path) -> Parsed:
    """Source and tree for every module that parses; Ruff reports the ones that do not."""
    parsed: Parsed = {}
    for path in module_files(root):
        source = path.read_text(encoding="utf-8", errors="replace")
        try:
            parsed[path] = (source, ast.parse(source, filename=str(path)))
        except SyntaxError:
            continue
    return parsed


def line_count(source: str) -> int:
    return source.count("\n") + (0 if source.endswith("\n") or not source else 1)


def check_module_size(name: str, source: str) -> list[Finding]:
    """Every module, entry points included, stays at or under the ceiling."""
    lines = line_count(source)
    if lines <= MAX_MODULE_LINES:
        return []
    return [(name, 1, "module-size", f"{lines} lines (>{MAX_MODULE_LINES}); split it by responsibility")]


def under_floor_allowed(path: Path, relative: Path) -> bool:
    """An entry point (`crew_*.py`), a package `__init__.py`, a harness adapter, or a `SMALL_MODULE_ALLOWED` module."""
    adapter = relative.parts[0] == HARNESS and path.with_name(f"{path.stem.replace('_', '-')}.json").is_file()
    return path.stem.startswith("crew_") or path.stem == "__init__" or adapter or relative.as_posix() in SMALL_MODULE_ALLOWED


def check_small_module(name: str, path: Path, relative: Path, source: str) -> list[Finding]:
    """A module under `MIN_MODULE_LINES` merges into its nearest cohesive sibling, unless `under_floor_allowed`."""
    lines = line_count(source)
    if lines >= MIN_MODULE_LINES or under_floor_allowed(path, relative):
        return []
    return [(name, 1, "small-module", f"{lines} lines (<{MIN_MODULE_LINES}); merge it into its nearest cohesive sibling")]


def bound_names(node: ast.stmt) -> set[str]:
    """The module-level names a statement binds; a compound statement (`if`, `try`, `with`, `for`) binds every name its body
    binds."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {alias.asname or alias.name.split(".")[0] for alias in node.names}
    if isinstance(node, (ast.If, ast.Try, ast.With, ast.For)):
        return {bound for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt) for bound in bound_names(child)}
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
    return {name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)}


def check_constants_at_top(name: str, tree: ast.Module) -> list[Finding]:
    """An UPPER_CASE module constant after the first non-Enum `def` or `class`, unless it is built from a name bound after that def or class."""
    found: list[Finding] = []
    late: set[str] = set()
    for node in tree.body:
        enum = isinstance(node, ast.ClassDef) and any(ENUM_BASE.search(ast.unparse(base)) for base in node.bases)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not enum:
            late.add(node.name)
        elif late and isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            constants = sorted(target for target in bound_names(node) if CONSTANT_NAME.match(target))
            read = [node.value, *([node.annotation] if isinstance(node, ast.AnnAssign) else [])]
            if constants and not {part.id for expr in read for part in ast.walk(expr) if isinstance(part, ast.Name)} & late:
                found.append((name, node.lineno, "constants-at-top", f"{', '.join(constants)} after the first def or class; move it above"))
            else:
                late |= bound_names(node)
        elif late:
            late |= bound_names(node)
    return found


def docstring_ids(tree: ast.AST) -> set[int]:
    """The ids of every docstring constant, so prose can name a file its code may not touch."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def check_owned_text(name: str, relative: Path, tree: ast.AST) -> list[Finding]:
    """A string in code that names an owned resource, outside its owner."""
    prose = docstring_ids(tree)
    strings = [node for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose]
    return [
        (name, node.lineno, "single-owner", what)
        for owner, marker, what in SINGLE_OWNER_TEXT
        if relative.as_posix() != owner
        for node in strings
        if marker.search(node.value)
    ]


def check_prose_in_code(name: str, tree: ast.AST) -> list[Finding]:
    """A string literal (an f-string's literal parts counted together) over `PROSE_CHARS` with two sentences, or one
    with a `PROSE_PHRASES` phrase, outside a docstring: model-facing prose belongs in a template."""
    docstrings, inner = docstring_ids(tree), set()
    found: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = [value for value in node.values if isinstance(value, ast.Constant)]
            inner.update(id(part) for part in parts)
            text = "".join(str(part.value) for part in parts)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings | inner:
            text = node.value
        else:
            continue
        if (len(text) > PROSE_CHARS and len(SENTENCE_END.findall(text)) >= PROSE_SENTENCES) or PROSE_PHRASES.search(text):
            found.append((name, node.lineno, "prose-in-code", f"{len(text)}-character prose literal; move it to a prompts/*.md template (lib.markdown.fill)"))
    return found


def literal_text(node: ast.AST) -> str | None:
    """A string literal's text, an f-string's fields as `{}`; None for any other node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(str(value.value) if isinstance(value, ast.Constant) else "{}" for value in node.values)
    return None


def added_items(node: ast.AST, names: set[str]) -> list[ast.expr]:
    """What `node` puts in a list named in `names` (a method call's arguments, or an assignment's list literals)."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in names:
        return [item for arg in node.args for item in (arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg])]
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else []
    if not isinstance(node, (ast.Assign, ast.AugAssign)) or not any(isinstance(target, ast.Name) and target.id in names for target in targets):
        return []
    return [item for part in ast.walk(node.value) if isinstance(part, ast.List) for item in part.elts]


def listed_markers(tree: ast.Module) -> list[ast.expr]:
    """Heading-only and `---` literals listed in, or added to, a list that a function joins on newlines (`"\\n\\n".join`)."""
    found: dict[int, ast.expr] = {}
    for nodes in (list(ast.walk(node)) for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        joined = [n.args[0] for n in nodes if isinstance(n, ast.Call) and n.args and re.fullmatch(r"'(\\n)+'\.join", ast.unparse(n.func))]
        items = [item for argument in joined if isinstance(argument, (ast.List, ast.Tuple)) for item in argument.elts]
        items += [item for node in nodes for item in added_items(node, {argument.id for argument in joined if isinstance(argument, ast.Name)})]
        found.update((id(item), item) for item in items if MARKER_ONLY.match(literal_text(item) or ""))
    return list(found.values())


def check_one_renderer(name: str, relative: Path, tree: ast.Module) -> list[Finding]:
    """Outside `lib/markdown.py`: no `\\n---\\n` literal, heading-line literal, concatenated heading, imported `RULE`, or
    heading-only or `---` line in a list a newline-only string's `.join` writes."""
    if relative == RENDERER:
        return []
    skipped = docstring_ids(tree) | {id(value) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for value in node.values}
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == "crew.lib.markdown"]
    flagged = [(node, "heading or `---` line in a newline join: make it a Section") for node in listed_markers(tree)]
    imported = [node for node in imports if any(alias.name == "RULE" for alias in node.names)]
    flagged += [(node, "imported RULE: join Sections with render_joined or render_document") for node in imported]
    for node in (node for node in ast.walk(tree) if isinstance(node, ast.expr)):
        text = None if id(node) in skipped else literal_text(node)
        sides = (node.left, node.right) if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) else ()
        if any(HEADING_START.match(literal_text(side) or "") for side in sides):
            flagged.append((node, "concatenated heading: make it a Section heading"))
        elif text is not None and (SEPARATOR in text or HEADING_WITH_TEXT.search(text)):
            flagged.append((node, "`---` literal: join Sections with render_joined" if SEPARATOR in text else "heading literal: make it a Section heading"))
    return [(name, node.lineno, "one-renderer", message) for node, message in flagged]


def check_single_owner(root: Path, parsed: Parsed) -> list[Finding]:
    """Each shared helper is defined exactly once in the whole tree."""
    found = []
    for wanted in SINGLE_OWNER_FUNCTIONS:
        defining = [
            (path, node.lineno)
            for path, (_, tree) in parsed.items()
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == wanted
        ]
        if len(defining) != 1:
            where = ", ".join(f"{rel(root, path)}:{line}" for path, line in defining) or "nowhere"
            found.append(("src/crew", 0, "single-owner", f"def {wanted} is defined {len(defining)} times ({where}); expected once"))
    return found


def reads_a_pipe(node: ast.AST) -> bool:
    """`os.read(<...stdout...>)`, or `.read()`/`.readline()` on something named stdout or stderr."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    func, streams = node.func, ("stdout", "stderr")
    if func.attr == "read" and isinstance(func.value, ast.Name) and func.value.id == "os":
        return bool(node.args) and any(stream in ast.unparse(node.args[0]) for stream in streams)
    return func.attr in ("read", "readline") and any(stream in ast.unparse(func.value) for stream in streams)


def stops_at_eof(test: ast.expr, chunks: set[str]) -> bool:
    """`not <chunk>`, or `<chunk> == b""` / `""`, for a name a pipe read was assigned to."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return isinstance(test.operand, ast.Name) and test.operand.id in chunks
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id in chunks
        and isinstance(test.ops[0], (ast.Eq, ast.Is))
        and any(isinstance(side, ast.Constant) and side.value in (b"", "") for side in test.comparators)
    )


def check_pipe_reads(name: str, tree: ast.AST) -> list[Finding]:
    """A `while` loop that reads a subprocess's stdout or stderr leaves at end of file: an `if` on the variable the
    read was assigned to breaks or returns. A read of a closed pipe returns empty forever, so the loop would spin."""
    found: list[Finding] = []
    for loop in (node for node in ast.walk(tree) if isinstance(node, ast.While)):
        if not any(reads_a_pipe(node) for node in ast.walk(loop)):
            continue
        chunks = {
            target.id
            for node in ast.walk(loop)
            if isinstance(node, ast.Assign) and any(reads_a_pipe(inner) for inner in ast.walk(node.value))
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        exits = (
            isinstance(node, ast.If) and stops_at_eof(node.test, chunks) and any(isinstance(item, (ast.Break, ast.Return)) for item in node.body)
            for node in ast.walk(loop)
        )
        if not any(exits):
            found.append((name, loop.lineno, "pipe-read-eof", "assign the pipe read to a name and leave the loop on `if not <name>: break`"))
    return found


def pipe_read_files(root: Path) -> list[Path]:
    """The Python of the tools and the tests: the tests are where subprocess output is read in a loop."""
    bases = [root / base for base in ("src/crew", "evals") if (root / base).is_dir()]
    return sorted(path for base in bases for path in base.rglob("*.py") if "__pycache__" not in path.parts and ".venv" not in path.parts)


def lint_python(root: Path) -> list[Finding]:
    """The repository rules over every module; a tree with no Python has nothing to judge."""
    found: list[Finding] = []
    for path in pipe_read_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        found.extend(check_pipe_reads(rel(root, path), tree))
    parsed = parse_modules(root)
    if not parsed:
        return found
    for path, (source, tree) in parsed.items():
        name, relative = rel(root, path), path.relative_to(root / "src/crew")
        found.extend(check_module_size(name, source))
        found.extend(check_small_module(name, path, relative, source))
        found.extend(check_constants_at_top(name, tree))
        found.extend(check_direct_git(name, relative, tree))
        found.extend(check_no_cwd_git(name, relative, tree))
        found.extend(check_sibling_subprocess(name, relative, tree))
        found.extend(check_owned_text(name, relative, tree))
        found.extend(check_prose_in_code(name, tree))
        found.extend(check_one_renderer(name, relative, tree))
        found.extend(check_cli(name, tree))
    found.extend(check_single_owner(root, parsed))
    found.extend(check_package_direction(root, parsed))
    return found
