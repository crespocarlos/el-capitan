"""Rules that keep the persona registry the one place agents are named: `engine-names-no-persona` and `agent-headings`.

`personas.json` names every lens and worker. The engine (Python under `src/`, and `hooks/`) reads it and never spells an
agent name, so a new persona needs no code change. The forbidden set is derived from the registry at lint time: each
lens's agent name (`reviewer-<lens>`) and each worker's agent name. Bare lens keys (`core`, `prompts`) and the
workers' job keys (`probe`, `verifier`) are the engine's own vocabulary and ordinary words, so they are out of scope.
Docstrings and comments are prose and skipped; the data files are not scanned. `lint_declared.json` is the only
escape: one allowlist entry per (path, name) with its reason, for a hook that cannot import the registry.
The same file declares the headings each agent class keeps (`agent-headings`).
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from core.review import review_personas as registry
from lib.markdown import after_frontmatter, atx_headings
from scripts.maintenance.lint_files import rel, sources
from scripts.maintenance.lint_python import docstring_ids, module_files

Findings = list[tuple[str, int, str, str]]
DECLARED = Path(__file__).with_name("lint_declared.json")
HOOKS = "hooks"
TRAILING_COMMENT = re.compile(r"\s#\s.*$")


def declared() -> dict:
    return json.loads(DECLARED.read_text(encoding="utf-8"))


def agent_names() -> set[str]:
    """Every agent file name the registry declares: the lenses' `reviewer-<lens>` and the workers' `agent`."""
    return {f"reviewer-{lens}" for lens in registry.NAMES} | {worker.agent for worker in registry.WORKERS}


def name_pattern(names: set[str]) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])(" + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True)) + r")(?![\w-])")


def code_text(line: str) -> str:
    """A shell line without its comment: a whole-line one, or a trailing one when its quotes balance before it."""
    if line.lstrip().startswith("#"):
        return ""
    cut = TRAILING_COMMENT.search(line)
    if cut and all(line[: cut.start()].count(quote) % 2 == 0 for quote in "'\""):
        return line[: cut.start()]
    return line


def python_hits(path: Path, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    """(line, name) for each non-docstring string literal embedding an agent name."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    skipped = docstring_ids(tree)
    return [
        (node.lineno, found.group(1))
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped and (found := pattern.search(node.value))
    ]


def shell_hits(path: Path, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [(number, found.group(1)) for number, line in enumerate(lines, 1) if (found := pattern.search(code_text(line)))]


def engine_files(root: Path) -> list[Path]:
    """The engine: every module under `src/`, and the hooks (Python and shell, their fixtures excluded)."""
    hooks = root / HOOKS
    found = [path for path in sorted(hooks.rglob("*")) if hooks.is_dir() and path.suffix in (".py", ".sh") and "fixtures" not in path.parts]
    return [*module_files(root), *found]


def lint_engine_names(root: Path) -> Findings:
    """No string literal of the engine embeds an agent name of `personas.json`, unless `lint_declared.json` allowlists it with a reason."""
    allowed = {(entry["path"], entry["name"]): entry.get("reason", "") for entry in declared()["engine_names_allowlist"]}
    pattern, findings, used = name_pattern(agent_names()), [], set()
    for path in engine_files(root):
        name = rel(root, path)
        for line, found in python_hits(path, pattern) if path.suffix == ".py" else shell_hits(path, pattern):
            if allowed.get((name, found)):
                used.add((name, found))
                continue
            message = f"`{found}` is named in code: read it from personas.json (core.review.review_personas), or allowlist it in lint_declared.json"
            findings.append((name, line, "engine-names-no-persona", message))
    config = rel(root, DECLARED) if DECLARED.is_relative_to(root) else DECLARED.name
    findings += [
        (config, 1, "engine-names-no-persona", f"allowlist entry {key[0]} / {key[1]} matches nothing: drop it")
        for key in sorted(allowed.keys() - used)
        if allowed[key] and (root / key[0]).is_file()
    ]
    return findings


def required_headings(stem: str) -> list[str] | None:
    """The headings an agent file keeps: its own `except` entry, else its lens's or its worker's class; None when the registry does not name it."""
    data = declared()["agent_headings"]
    if stem in data["except"]:
        return data["except"][stem]
    if stem in {f"reviewer-{lens}" for lens in registry.NAMES}:
        return data["lens"]
    return next((data["workers"].get(worker.name) for worker in registry.WORKERS if worker.agent == stem), None)


def lint_agent_headings(root: Path) -> Findings:
    """Each agent the registry names keeps its class's declared headings (any level; text compared as written)."""
    findings: Findings = []
    for path in sources(root, "agents/*.md"):
        wanted = required_headings(path.stem)
        if wanted is None:
            continue
        have = {found.words.strip() for found in atx_headings(after_frontmatter(path.read_text(errors="replace")))}
        findings += [
            (rel(root, path), 1, "agent-headings", f"keep the heading `{heading}`, declared for {path.stem} in lint_declared.json")
            for heading in wanted
            if heading not in have
        ]
    return findings
