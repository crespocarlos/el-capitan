"""The path literals a Python snippet writes to, for the shell guard's source-edit rule; the snippet is parsed, never run.

`write_targets(snippet)` is the former `hooks/lib/py_write_targets.py` as a function: its lines, or None where that script
exited 3 (or crashed) and TooManyWords where it exited 4. A target is the literal path of `open(<p>, <mode
with w, a, x or +>)` (also `io.open`, `codecs.open` and `Path(<p>).open`), `Path(<p>).write_text`/`write_bytes`, the
destination of `shutil.copy*`/`shutil.move` and of `os.replace`/`os.rename`. `<p>` is a string literal, a
`Path(<literal>)`, or a name bound once, by plain assignment, to one of those. A write this cannot resolve (a path or
mode that is no literal: a loop variable, an f-string, a name bound twice; `os.open`/`os.write`, `fileinput` with
`inplace`, `subprocess`, `exec`, `eval`, `getattr`, `__import__`, or a write function imported or aliased by another
name) prints every string literal outside a dict display instead (a dict is data such as review JSON), then each word
inside it on a line of its own after a tab (a command or code string can name the path it writes; the guard's denial
then names the list-argv remedy), except a literal that is directly a read-only operand (`read_only_operands`): a
positional argument of a `print`, `len`, `str` or `repr` statement, a comparison operand, or an element of a
`subprocess.run`/`call`/`check_call`/`check_output`/`Popen` argv list or tuple that is the call's only positional
argument, with no `shell`, `stdout`, `stderr`, `executable` or `**` keyword, every element a string literal, none
`--output` or `--output=…`, and a first element in `READ_ONLY_PROGRAMS` or `git` with a verb in `READ_ONLY_GIT`.
None, and the guard counts every quoted literal, when the snippet does not parse; TooManyWords, and the guard denies, when
a literal holds more than `MAX_WORDS` unique words.
"""

from __future__ import annotations

import ast
import re
import warnings

WRITE_MODE = set("wax+")
PATH_NAMES = {"Path", "PosixPath", "PurePath"}
OPAQUE_CALLS = {"exec", "eval", "getattr", "__import__", "os.open", "os.write", "os.system", "os.popen", "os.fdopen"}
OPAQUE_NAMES = {"subprocess", "exec", "eval", "getattr", "__import__"}
READ_ONLY_CALLS = ("print", "len", "str", "repr")
SUBPROCESS_CALLS = tuple(f"subprocess.{name}" for name in ("run", "call", "check_call", "check_output", "Popen"))
# An argv running one of these cannot write, under the conditions `read_only_operands` checks.
READ_ONLY_PROGRAMS = ("cat", "wc", "head", "tail", "grep", "rg", "ls")
READ_ONLY_GIT = ("show", "diff", "log", "ls-files", "rev-parse", "status")
SEPARATORS = re.compile(r"[\s;|&<>(),=]+")
QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")
# Unique words checked per literal, so a large string cannot make the guard test thousands of paths; past it a word
# goes unchecked, so the snippet is unresolvable and denied rather than allowed with an unread path.
MAX_WORDS = 2000
# A write function imported bare from these modules is called under a name this parser does not follow.
OPAQUE_MODULES = {"subprocess", "fileinput", "shutil", "os", "io", "codecs"}
WRITE_NAMES = {"open", "copy", "copy2", "copyfile", "copytree", "move", "replace", "rename", "write", "system", "popen", "input", "FileInput", "*"}


class Unresolved(Exception):
    """A write whose target this parser cannot name."""


class TooManyWords(Exception):
    """A literal with more unique words than `MAX_WORDS`."""


def names(tree: ast.AST) -> dict[str, str]:
    """Names bound once, by plain assignment, to a path literal; any other binding of a name (a loop, a `with`, a
    second assignment, an augmented one) leaves it out."""
    seen: dict[str, str | None] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            bound, value = list(node.targets), node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor, ast.NamedExpr)):
            bound, value = [node.target], None
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            bound, value = [item.optional_vars for item in node.items if item.optional_vars is not None], None
        else:
            continue
        for target in bound:
            for name in ast.walk(target):
                if isinstance(name, ast.Name):
                    found = literal(value, {}) if value is not None and target is name else None
                    seen[name.id] = found if name.id not in seen else None
    return {name: value for name, value in seen.items() if value is not None}


def called(node: ast.Call) -> str:
    """`open`, `Path`, `shutil.copy`, ...: the dotted name of what is called, or ""."""
    func, parts = node.func, []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


def literal(node: ast.AST | None, known: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return known.get(node.id)
    if isinstance(node, ast.Call) and called(node).rsplit(".", 1)[-1] in PATH_NAMES and node.args:
        return literal(node.args[0], known)
    return None


def argument(node: ast.Call, index: int, keyword: str) -> ast.expr | None:
    if len(node.args) > index:
        return node.args[index]
    return next((item.value for item in node.keywords if item.arg == keyword), None)


def resolved(node: ast.AST | None, known: dict[str, str]) -> str:
    found = literal(node, known)
    if found is None:
        raise Unresolved
    return found


def writes(node: ast.Call, index: int, known: dict[str, str]) -> bool:
    """Whether an open call writes: no mode reads, and a mode that is no literal cannot be judged."""
    mode = argument(node, index, "mode")
    return mode is not None and bool(WRITE_MODE & set(resolved(mode, known)))


def imports_a_write(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] == "subprocess" for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        module = (node.module or "").split(".")[0]
        bare = any(alias.name in WRITE_NAMES for alias in node.names)
        return module == "subprocess" or (module in OPAQUE_MODULES and bare)
    return False


def opaque(tree: ast.AST) -> bool:
    """A construct that can write without a call this parser reads."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (
            called(node) in OPAQUE_CALLS or (called(node).startswith("fileinput.") and any(item.arg == "inplace" for item in node.keywords))
        ):
            return True
        if isinstance(node, ast.Name) and node.id in OPAQUE_NAMES or imports_a_write(node):
            return True
        if isinstance(node, (ast.Assign, ast.keyword)) and isinstance(node.value, ast.Name) and node.value.id == "open":
            return True
    return False


def targets(source: str) -> list[str]:
    tree = ast.parse(source)
    if opaque(tree):
        raise Unresolved
    known, found = names(tree), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = called(node)
        method = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
        if name in ("open", "io.open", "codecs.open") and writes(node, 1, known):
            found.append(resolved(argument(node, 0, "file"), known))
        elif method == "open" and isinstance(receiver, ast.Call) and writes(node, 0, known) or method in ("write_text", "write_bytes") and receiver is not None:
            found.append(resolved(receiver, known))
        elif name.startswith("shutil.copy") or name in ("shutil.move", "os.replace", "os.rename"):
            found.append(resolved(argument(node, 1, "dst"), known))
    return found


def read_only_operands(node: ast.AST, discarded: set[int]) -> list[ast.AST]:
    """The direct operands of a position that cannot write: a positional argument of a `print`/`len`/`str`/`repr` call
    whose value is discarded (a statement of its own; `exec(str(...))` or `p = str(...)` passes it on), a comparison
    operand, and each element of a read-only argv (the module docstring's conditions)."""
    if isinstance(node, ast.Compare):
        return [node.left, *node.comparators]
    if not isinstance(node, ast.Call):
        return []
    if called(node) in READ_ONLY_CALLS:
        return list(node.args) if id(node) in discarded else []
    argv = node.args[0] if called(node) in SUBPROCESS_CALLS and len(node.args) == 1 else None
    if not isinstance(argv, (ast.List, ast.Tuple)) or any(item.arg in (None, "shell", "stdout", "stderr", "executable") for item in node.keywords):
        return []
    argv_words = [item.value for item in argv.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    if not argv_words or len(argv_words) != len(argv.elts) or any(word == "--output" or word.startswith("--output=") for word in argv_words):
        return []
    verb = argv_words[1] if len(argv_words) > 1 else ""
    return list(argv.elts) if argv_words[0] in READ_ONLY_PROGRAMS or argv_words[0] == "git" and verb in READ_ONLY_GIT else []


def words(text: str) -> list[str]:
    """The paths a command or code string can name: its unique words split on whitespace and `; | & < > ( ) , =` with
    surrounding quotes stripped, and the contents of each quoted substring; more than `MAX_WORDS` raises."""
    found = [word.strip("'\"") for word in SEPARATORS.split(text)] + [a or b for a, b in QUOTED.findall(text)]
    unique = list(dict.fromkeys(word for word in found if word))
    if len(unique) > MAX_WORDS:
        raise TooManyWords
    return unique


def literals(tree: ast.AST) -> list[str]:
    """Every string literal, then each of its other `words` after a tab, but data and literals that cannot name a
    write. Data: a dict display's, and the path of a read (`open(<p>)` with no write mode, `<p>.read_text()`). No
    write: a literal that is itself one of the `read_only_operands`; one nested under any further call, or in a string
    or shell argv, stays."""
    data: list[ast.expr | None] = [part for item in ast.walk(tree) if isinstance(item, ast.Dict) for part in item.keys + item.values]
    discarded = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    direct = {id(part) for node in ast.walk(tree) for part in read_only_operands(node, discarded) if isinstance(part, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and called(node) in ("open", "io.open", "codecs.open"):
            mode = argument(node, 1, "mode")
            if not WRITE_MODE & set((literal(mode, {}) or "w") if mode else "r"):
                data.append(argument(node, 0, "file"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("read_text", "read_bytes"):
            data.append(node.func.value)
    skip = {id(node) for part in data if part for node in ast.walk(part)} | direct
    kept = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip]
    return [candidate for value in kept for candidate in (value, *(f"\t{word}" for word in words(value) if word != value))]


def write_targets(source: str) -> list[str] | None:
    """The script's output lines for `source`; None where it failed (a snippet that does not parse, any crash, or output that
    cannot be encoded), raises TooManyWords where it exited 4."""
    try:
        with warnings.catch_warnings():  # the script discarded its stderr
            warnings.simplefilter("ignore")
            try:
                found = targets(source)
            except Unresolved:
                found = literals(ast.parse(source))
        "\n".join(found).encode("utf-8")  # `print` failed on a lone surrogate
    except TooManyWords:
        raise
    except Exception:  # elcap-lint: allow-swallow
        return None
    return found
