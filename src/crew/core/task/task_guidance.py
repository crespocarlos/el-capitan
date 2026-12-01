"""The context a dispatched agent starts from: repository guidance per path, ranked per agent kind, and memory.

`collect` is the `guidance` verb's record: per directory from the root to a target, `AGENTS.md`, else `CLAUDE.md`,
each file once. `narrow` fills one byte cap per kind (`KINDS`) with sections: those naming the agent's paths first,
then by the kind's topics, nearest file first; the note names every section the cap dropped or cut. `memory_context`
is the ranked recall, or `(None, reason)`; `skills_section` the bodies of the path skills a run's paths match.
"""

from __future__ import annotations

import re
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from crew.lib.markdown import Section, frontmatter, headed, render_joined, render_round_trip, sections, skill_body

# A topic is a set of heading words, matched at a word start and case-insensitively.
TOPICS = {
    "verify": r"test|verif|run\b|command|bootstrap|gate|lint|\bci\b|check|build|validat",
    "edit": r"edit|commit",
    "code": r"convention|style|naming|language|import|exit|output|error|logging",
    "layout": r"layout|structure|module|architect|package|catalog|stack|area|feature|director",
    "contract": r"contract|status|security|privacy|auth\b|authenticat|authoriz|data|migration|hook|environment"
    r"|\benv\b|api\b|schema|setting",
    "prompt": r"prompt|author|agent|skill|glossary|writing",
    "product": r"\bux\b|\bui\b|frontend|design|navigation|copy|glossary|accessib|user|screen",
}
# Each kind: its topics in priority order (the order sections fill the cap), and its cap in bytes.
KINDS: dict[str, tuple[tuple[str, ...], int]] = {
    "reviewer-adversarial": (("contract", "code", "edit"), 16000),
    "reviewer-architecture": (("layout", "contract"), 12000),
    "reviewer-code-quality": (("code", "edit", "verify", "layout"), 16000),
    "reviewer-product-flow": (("product", "contract"), 12000),
    "reviewer-prompt-quality": (("prompt", "edit"), 14000),
    "builder": (("verify", "edit", "contract", "code", "layout"), 24000),
    "explorer": (("verify", "layout", "code"), 10000),
    "resolver": (("verify", "edit", "code"), 14000),
}
# These kinds rank the prompt-authoring rules second when a path they work on is a prompt file.
PROMPT_PROMOTED = ("builder", "explorer", "resolver")
PROMPT_PATH = re.compile(r"(^|/)(\.cursor|\.claude|rules|agents|skills|prompts?)/.*\.mdc?$|prompt")
# The frontmatter key by which a skill names the paths that call for it (a regex over a repository-relative path): a
# builder prompt carries it by its tasks' paths, the code-quality package by its diff's files. Not `paths`, which
# Claude Code reads as globs that hide a skill until a matching file is touched.
PATH_KEY = "skill_paths"
PathSkills = dict[str, tuple[re.Pattern[str], Path]]  # skill name: its pattern and its SKILL.md
SKILLS_HEADING = "## Skills for this run"
MIN_CUT = 200  # bytes: below this, a section that does not fit is dropped rather than cut to a stub
RECOVERY = "Read that file for a dropped section you need."
DIRECTORY = re.compile(r"(?<![\w./-])((?:[\w.-]+/)+)")  # a path written with a trailing slash: `db/migrations/`
NOT_NAMED = 2  # relevance tier of a section that names none of the agent's paths


def guidance_paths(root: Path, target: Path) -> list[Path]:
    """The guidance files that apply to `target`, from the repository root to its directory.

    An `AGENTS.md` wins over a `CLAUDE.md` in the same directory: it is the harness-neutral file,
    and loading both would duplicate every rule for a path that has each.
    """
    resolved = root / target  # a relative target is read from the checkout, never the process's cwd
    directory = resolved if resolved.is_dir() else resolved.parent
    try:
        directory = directory.resolve()
        relative = directory.relative_to(root)
    except ValueError as error:
        raise ValueError(f"target is outside repository: {target}") from error

    ancestors = [root]
    current = root
    for part in relative.parts:
        current = current / part
        ancestors.append(current)

    result = []
    for ancestor in ancestors:
        agents = ancestor / "AGENTS.md"
        claude = ancestor / "CLAUDE.md"
        if agents.is_file():
            result.append(agents)
        elif claude.is_file():
            result.append(claude)
    return result


def collect(root: Path, paths: list[Path]) -> dict:
    """`{"root", "files", "targets"}`: each guidance file's content once, and each target's chain or error."""
    files: dict[str, str] = {}
    targets = []
    for path in paths:
        try:
            guidance = guidance_paths(root, path)
            for item in guidance:
                files.setdefault(str(item), item.read_text(encoding="utf-8", errors="replace"))
            targets.append({"path": str(path), "guidance": [str(item) for item in guidance]})
        except (OSError, ValueError) as error:
            targets.append({"path": str(path), "guidance": [], "error": str(error)})
    return {"root": str(root), "files": files, "targets": targets}


def memory_context(mode: str, query: str, paths: list[str], repo: str | None = None, root: Path | None = None) -> tuple[str | None, str]:
    """`(text, "")` from the ranked recall `crew-mem.py context` prints, or `(None, reason)` when it fails.

    The scope is `repo` (`owner/repo` or a bare name), else the checkout at `root`; with neither, no recall."""
    from crew.core.memory.memory_paths import MemoryStoreError, canonical_scope
    from crew.core.memory.memory_search import ensure_store, ranked_lines, ranked_units, refresh, selected_scopes

    if root is None and not repo:
        return None, "no repository scope: pass repo or root"
    scopes = selected_scopes(repo, root) if root is not None else ["global", canonical_scope(repo or "")]
    try:
        ensure_store()
        chosen = ranked_units(refresh(), query, paths, mode, scopes)
    except (MemoryStoreError, OSError, sqlite3.Error) as error:
        return None, str(error).splitlines()[0] if str(error) else type(error).__name__
    return ("\n".join(ranked_lines(chosen)) if chosen else "memory: no relevant entries") + "\n", ""


def kinds() -> list[str]:
    return sorted(KINDS)


def topics_for(kind: str, paths: list[str] | None = None) -> tuple[str, ...]:
    topics, _ = KINDS[kind]
    if kind in PROMPT_PROMOTED and any(PROMPT_PATH.search(path) for path in paths or []):
        return (topics[0], "prompt", *[topic for topic in topics[1:] if topic != "prompt"])
    return topics


def split(content: str, level: int = 2) -> tuple[str, list[tuple[str, str]]]:
    """`(text before the first heading of `level`, [(heading words, section text)])`."""
    head = "".join(part.body for part in sections(content, level) if not part.heading)
    return head, [(heading, render_round_trip([part])) for heading, part in headed(content, level)]


def rank(heading: str, topics: tuple[str, ...]) -> int:
    """The index of the first topic the heading names; `len(topics)` (after every topic) when none does."""
    for index, topic in enumerate(topics):
        if re.search(rf"\b(?:{TOPICS[topic]})", heading, re.I):
            return index
    return len(topics)


def relevance(text: str, paths: list[str]) -> tuple[int, int]:
    """`(tier, -hits)`: tier 0 when the text names one of `paths` verbatim, 1 when it names a directory that is a
    prefix of one, else `NOT_NAMED`; hits count those mentions. A bare basename never counts: a tree listing every
    file name would otherwise outrank the rule that governs the file."""
    files = sum(len(re.findall(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", text)) for path in paths if "/" in path)
    folders = sum(1 for found in DIRECTORY.findall(text) if any(path.startswith(found) for path in paths))
    tier = 0 if files else 1 if folders else NOT_NAMED
    return tier, -(files + folders)


def units(content: str, topics: tuple[str, ...], paths: list[str]) -> list[tuple]:
    """`[(relevance, rank, position, parent, heading, text)]` for one file. Sections rank by relevance tier, then by
    topic, then by how often they name `paths`; a `## ` section that names a path, or that no topic names, is ranked
    by its `### ` sections instead, each under `parent` (its heading and opening text, written once)."""
    found = []
    for position, (heading, text) in enumerate(split(content)[1]):
        level, named = rank(heading, topics), relevance(text, paths)
        intro, subs = split(text, 3)
        if not subs or (level < len(topics) and named[0] == NOT_NAMED):
            found.append((named, level, (position, 0), "", heading, text))
            continue
        found += [
            (relevance(body, paths), rank(sub, topics), (position, index), intro, f"{heading} > {sub}", body) for index, (sub, body) in enumerate(subs, 1)
        ]
    return found


def label(path: str, files: dict[str, str]) -> str:
    """`path` relative to the directory of the root-most file, for the note."""
    base = Path(next(iter(files))).parent
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return path


def cut(text: str, room: int) -> str:
    """At most `room` bytes of `text`, ending at a line."""
    kept = text.encode("utf-8")[: max(room, 0)].decode("utf-8", errors="ignore")
    return kept[: kept.rfind("\n") + 1] if "\n" in kept else ""


def size(text: str) -> int:
    return len(text.encode("utf-8"))


def narrow(kind: str, files: dict[str, str], paths: list[str] | None = None, said: list[str] | None = None) -> tuple[dict[str, str], str]:
    """`({path: kept text}, note)`; `files` in root-to-nearest order, as `collect` returns them; `paths` the agent's
    repository-relative paths (changed or task files). Raises KeyError for an unknown kind. `said` are lines the
    caller adds to the note; the note is "" when it has nothing to say. Each file's text before its first heading
    fits first; the last section that does not fit is cut at a line."""
    topics, cap = topics_for(kind, paths), KINDS[kind][1]
    heads = {}
    for path, content in files.items():
        head, found = split(content)
        heads[path] = head if found else content
    ranked = sorted(
        (named[0], level, named[1], nearness, path, position, parent, heading, text)
        for nearness, (path, content) in enumerate(reversed(list(files.items())))
        for named, level, position, parent, heading, text in units(content, topics, paths or [])
    )
    room, over = cap, []
    for path in reversed(list(files)):  # a file's text before its first heading fits first, nearest file first
        if size(heads[path]) > room:
            heads[path] = cut(heads[path], room) + "[cut at the cap]\n"
            over.append(f"{label(path, files)}: the text before its first heading (cut)")
        room = max(room - size(heads[path]), 0)
    kept: dict[str, list[tuple]] = {path: [] for path in files}
    opened: set[tuple[str, int]] = set()  # (path, section) whose parent text is already counted
    for _tier, _level, _hits, _near, path, position, parent, heading, text in ranked:
        head = "" if (path, position[0]) in opened else parent
        name = f"{label(path, files)}: {heading}"
        if size(head + text) <= room:
            room -= size(head + text)
        elif room > MIN_CUT + size(head) and not any(item.endswith("(cut)") for item in over):
            text, room = cut(text, room - size(head)) + "[cut at the cap]\n", 0
            over.append(f"{name} (cut)")
        else:
            over.append(name)
            continue
        opened.add((path, position[0]))
        kept[path].append((position, parent, text))
    return {path: (heads[path] + joined(kept[path])).strip() for path in files}, note(cap, over, said or [])


def joined(kept: list[tuple]) -> str:
    """The kept sections in file order, each parent text once before its first kept `### ` section."""
    out, last = [], ""
    for _position, parent, text in sorted(kept):
        if parent and parent != last:
            out.append(parent)
        last = parent
        out.append(text)
    return "".join(out)


def note(cap: int, over: list[str], said: list[str]) -> str:
    lines = list(said)
    if over:
        lines.append(f"Dropped at the {cap}-byte cap: {'; '.join(over)}. {RECOVERY}")
    return "\n".join(lines)


def from_heading(path: str) -> str:
    """The heading a guidance file's text sits under."""
    return f"## From `{path}`"


def render(kind: str, files: dict[str, str], paths: list[str] | None = None, said: list[str] | None = None) -> tuple[str, str]:
    """`(block, note)`: the kept files, each under `## From \\`<path>\\``, in one `<guidance>` element, the note first."""
    if not files:
        return "", ""
    narrowed, told = narrow(kind, files, paths, said)
    body = render_joined([Section(from_heading(path), f"{text}\n\n") for path, text in narrowed.items() if text], "")
    return f'<guidance kind="{kind}" cap="{KINDS[kind][1]}">\n' + (f"{told}\n\n" if told else "") + body + "</guidance>\n", told


def declared_path_skills(checkout: Path, addons: Sequence[Path] = ()) -> PathSkills:
    """Each skill declaring `PATH_KEY` among the checkout's and `addons`' skills (the set install renders), by name; a
    pattern that does not compile skips its skill with one stderr line (crew-lint's `skill-paths-regex` fails it)."""
    from crew.harness.adapters import skills

    found: PathSkills = {}
    for skill in skills(checkout, addons):
        file = skill / "SKILL.md"
        pattern = (frontmatter(file.read_text(encoding="utf-8"))[0] or {}).get(PATH_KEY)
        if not isinstance(pattern, str):
            continue
        try:
            found[skill.name] = (re.compile(pattern), file)
        except re.error as error:
            print(f"crew: skipped {file}: its {PATH_KEY} `{pattern}` does not compile ({error})", file=sys.stderr)
    return found


def path_skills(home: Path | None = None) -> PathSkills:
    """`declared_path_skills` of this run: the checkout it runs from (the one holding `src/crew/tools.json`) with the
    add-ons the install manifest under `home` enables, else, from the venv's package, the installed neutral home
    (`~/.agent/skills`, already layered)."""
    from crew.harness.adapters import addon_dirs, enabled

    home = home or Path.home()
    checkout = next((parent for parent in Path(__file__).resolve().parents if (parent / "src" / "crew" / "tools.json").is_file()), None)
    if checkout is None:
        return declared_path_skills(home / ".agent")
    return declared_path_skills(checkout, addon_dirs(checkout, enabled(home)))


def skills_section(paths: list[str], table: PathSkills, names: Sequence[str] | None = None) -> str:
    """The body of each skill in `table` (among `names`, when given) whose pattern matches one of `paths`, its
    frontmatter dropped, in table order; "" when none matches."""
    chosen = [file for name, (pattern, file) in table.items() if (names is None or name in names) and any(pattern.search(path) for path in paths)]
    return "\n\n".join(skill_body(file) for file in chosen)
