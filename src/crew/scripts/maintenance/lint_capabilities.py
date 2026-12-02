"""`docs/capabilities.md` (`--write-capabilities`) and the wiring rules over it.

An agent reaches its preloaded skills and the `crew_*` tools its text or a preload names; a skill is loaded by a
preload, a routing row or a prompt naming it in backticks. Rules: a stale map, an agent with no crew tool, an orphan
verb or skill, and a `gh` read a crew verb answers (`crew-lint: allow-shell-read` on the line or the one above). The
map is core's, what a default install loads; an add-on skill is loaded by its description, so it is never an orphan,
and an add-on's text that names a core skill or tool counts like any prompt's.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from crew.core.review.assemble_build import PACKAGE_SKILLS_LEFT_OUT, package_skills
from crew.core.task.task_guidance import declared_path_skills
from crew.lib.files import atomic_write
from crew.lib.markdown import Section, frontmatter, frontmatter_text, render_joined
from crew.scripts.maintenance.lint_files import AGENTS, ROUTER, SKILLS, core_name, glob, line_no, rel
from crew.scripts.maintenance.lint_prompts import AGENT_CLASSES, READONLY_AGENT_TOOLS
from crew.scripts.maintenance.lint_references import SKILL_NAMED, TOOLS_KEY
from crew.scripts.maintenance.lint_writing import PROMPTS, TOOL_NAME, VERB_ENTRY

MAP = "docs/capabilities.md"
WRITER = "crew-lint.py --write-capabilities"
VERBS = "src/crew/tools/crew_tool.py"
TEMPLATE_PROMPTS = "src/crew/**/prompts/*.md"  # the packaged prompt text a tool hands an agent also names tools
# A `gh` read that `crew_pr_read` (view, diff, issue) or `crew_repo_facts` answers; git fact reads are `git-fact-in-prompt`.
SHELL_READ = re.compile(r"\bgh\s+(?:pr\s+(?:view|diff)\b|issue\s+view\b|api\s+[\"']?[^\s\"']*/branches/)")
ALLOW_SHELL_READ = "crew-lint: allow-shell-read"
Findings = list[tuple[str, int, str, str]]


@dataclass
class Capabilities:
    """The map: per agent its preloads and reachable tools, per skill its tools and loaders, and every crew tool."""

    tools: set[str] = field(default_factory=set)
    agents: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    skills: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    granted: set[str] = field(default_factory=set)  # agents whose tools reach the crew server (placeholder or inherited)


def crew_tools(root: Path) -> set[str]:
    verbs = root / VERBS
    return {f"crew_{verb.replace('-', '_')}" for verb in VERB_ENTRY.findall(verbs.read_text(encoding="utf-8"))} if verbs.is_file() else set()


def named_tools(text: str, known: set[str]) -> set[str]:
    return {name for name in TOOL_NAME.findall(text) if name in known}


def prompt_texts(root: Path) -> dict[str, str]:
    """Every prompt file's text by its repository path: rules, agents, skills, `.claude/CLAUDE.md` and tool templates."""
    paths = {path for pattern in (*PROMPTS, TEMPLATE_PROMPTS) for path in glob(root, pattern)}
    return {rel(root, path): path.read_text(encoding="utf-8", errors="replace") for path in sorted(paths)}


def capabilities(root: Path) -> Capabilities:
    found = Capabilities(tools=crew_tools(root))
    texts = prompt_texts(root)
    skill_names = sorted(path.parent.name for path in (root / SKILLS).glob("*/SKILL.md"))
    skill_tools = {
        name: sorted(set().union(*(named_tools(text, found.tools) for path, text in texts.items() if path.startswith(f"{SKILLS}/{name}/"))))
        for name in skill_names
    }
    loaders: dict[str, set[str]] = {name: set() for name in skill_names}
    for path in sorted((root / AGENTS).glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        fields = frontmatter(text)[0] or {}
        preloads = [str(name) for name in fields.get("skills") or []]
        tools = named_tools(text, found.tools).union(*(skill_tools.get(name, []) for name in preloads))
        found.agents[path.stem] = (preloads, sorted(tools))
        tools_line = TOOLS_KEY.search(frontmatter_text(text)[0] or "")
        if tools_line is None or "{{mcp_servers}}" in tools_line.group(1):
            found.granted.add(path.stem)
        for name in preloads:
            loaders.setdefault(name, set()).add(f"preload: {path.stem}")
    for _, verb, handler in router_rows(root):
        for name in MEMBER.findall(handler)[:1]:
            if name in loaders:
                loaders[name].add(f"route: {verb}")
    table = declared_path_skills(root)
    for name, (pattern, _) in table.items():
        readers = ["builder prompt", *(f"{lens} package" for lens in PACKAGE_SKILLS_LEFT_OUT if name in package_skills(lens, table))]
        escaped = pattern.pattern.replace("|", "\\|")  # a table cell
        loaders.setdefault(name, set()).add(f"by path `{escaped}`: {', '.join(readers)}")
    for path, text in texts.items():
        for name in {match.group(1) for match in SKILL_NAMED.finditer(text)} & set(skill_names):
            if not path.startswith(f"{SKILLS}/{name}/"):
                loaders[name].add(f"named: {path}")
    found.skills = {name: (skill_tools[name], sorted(loaders[name])) for name in skill_names}
    return found


def capability_map(root: Path) -> str:
    found = capabilities(root)
    agents = "\n".join(f"| `{name}` | {', '.join(preloads) or 'none'} | {', '.join(tools) or 'none'} |" for name, (preloads, tools) in found.agents.items())
    skills = "\n".join(f"| `{name}` | {', '.join(tools) or 'none'} | {'; '.join(loaders) or 'none'} |" for name, (tools, loaders) in found.skills.items())
    intro = (
        f"<!-- generated ({WRITER}); edit the agents and skills, then regenerate -->\n\nWhat each agent and skill can reach: "
        "the skills an agent preloads, the `crew_*` tools its text or a preloaded skill names, and who loads each skill."
    )
    return (
        render_joined(
            [
                Section("# Capabilities", intro),
                Section("## Agents", f"| Agent | Preloads | Crew tools |\n| --- | --- | --- |\n{agents}"),
                Section("## Skills", f"| Skill | Crew tools | Loaded by |\n| --- | --- | --- |\n{skills}"),
            ],
            "\n\n",
        )
        + "\n"
    )


def write_capabilities(root: Path) -> None:
    target = root / MAP
    text = capability_map(root)
    if not target.is_file() or target.read_text(encoding="utf-8") != text:
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, text)


def lint_capabilities(root: Path) -> Findings:
    """The map is current, every crew-granted agent reaches a crew tool, every crew verb and skill is reached, and no
    skill or agent prompt runs a `gh` read a crew verb answers."""
    if not (root / VERBS).is_file():
        return []
    found = capabilities(root)
    findings: Findings = []
    target = root / MAP
    if not target.is_file() or target.read_text(encoding="utf-8") != capability_map(root):
        findings.append((MAP, 1, "capabilities-current", f"the map is stale or missing; run {WRITER}"))
    for name in sorted(found.granted):
        readonly, _tools = AGENT_CLASSES.get(name, (True, READONLY_AGENT_TOOLS))
        if readonly:
            continue
        if not found.agents[name][1]:
            findings.append((f"{AGENTS}/{name}.md", 1, "agent-no-crew-tool", "name the crew_* reads it uses, or preload a skill that does"))
    texts = prompt_texts(root)
    named = set().union(*(named_tools(text, found.tools) for text in texts.values()))
    findings.extend((VERBS, 1, "orphan-tool", f"{tool}: no prompt names it") for tool in sorted(found.tools - named))
    for name, (_, loaders) in found.skills.items():
        if not loaders:
            findings.append((f"{SKILLS}/{name}/SKILL.md", 1, "orphan-skill", "no agent preloads it, no route triggers it, no prompt names it"))
    for path, text in texts.items():
        if not core_name(path).startswith((f"{SKILLS}/", f"{AGENTS}/")):
            continue
        lines = text.splitlines()
        for match in SHELL_READ.finditer(text):
            number = line_no(text, match.start())
            if not any(ALLOW_SHELL_READ in line for line in lines[max(number - 2, 0) : number]):
                findings.append((path, number, "shell-read-has-tool", f"`{match.group(0)}`: use crew_pr_read or crew_repo_facts"))
    return findings


ROUTER_ROW = re.compile(r"^\|\s*`crew [^`]+`")
CELL = re.compile(r"(?<!\\)\|")
VERB = re.compile(r"`(crew [^`]+)`")
MEMBER = re.compile(r"\bcrew-[a-z0-9-]+\b")
TOOL = re.compile(r"`(crew_[a-z_]+|crew-[a-z0-9-]+)`")
ROUTING_TAIL = re.compile(r"\s*(?:Triggers?:|Alias:|Dispatched\b|Launched\b).*$", re.DOTALL)
USE_WHEN = re.compile(r"^(?:Use when [^.;:]*[.;:]|Only when [^:]*:)\s*")
FIRST_SENTENCE = re.compile(r"^(.+?\.)(?=\s|$)", re.DOTALL)
NOT_A_STAGE = re.compile(r"\(\s*(?:([^(),]*?),\s*)?not a stage\s*\)")


def router_rows(root: Path) -> list[tuple[str, str, str]]:
    """`(trigger cell, crew verb, handler cell)` for each routing-table row, in table order."""
    router = root / ROUTER
    if not router.is_file():
        return []
    rows = []
    for line in router.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in CELL.split(line.strip())[1:-1]]
        verb = VERB.search(cells[0]) if cells else None
        if ROUTER_ROW.match(line) and len(cells) >= 2 and verb:  # noqa: PLR2004 - a trigger cell and a handler cell
            rows.append((cells[0], verb.group(1), cells[1]))
    return rows


def tool_routes(root: Path) -> dict[str, tuple[str, str]]:
    """`crew verb -> (command basename, summary)` from the `routes` of each catalog command."""
    try:
        data = json.loads((root / "src/crew/tools.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        verb: (entry["name"], summary) for entry in data.get("tools", []) if isinstance(entry, dict) for verb, summary in (entry.get("routes") or {}).items()
    }


def member_description(root: Path, handler: str) -> str | None:
    """The first sentence of the routed skill's or agent's `description`, without its routing tail."""
    for name in MEMBER.findall(handler):
        for path in (root / SKILLS / name / "SKILL.md", root / AGENTS / f"{name}.md"):
            if path.is_file():
                found = str((frontmatter(path.read_text(encoding="utf-8"))[0] or {}).get("description") or "")
                text = USE_WHEN.sub("", ROUTING_TAIL.sub("", found).strip())
                sentence = FIRST_SENTENCE.match(text)
                text = sentence.group(1) if sentence else text
                return text[:1].upper() + text[1:] or None
    return None


def command_rows(root: Path, standalone: bool = False) -> tuple[list[tuple[str, str]], list[str]]:
    """`(command, what it does)` per router row in one table, and one problem per row with no description."""
    routes = tool_routes(root)
    rows, problems = [], []
    for trigger, verb, handler in router_rows(root):
        outside = NOT_A_STAGE.search(handler)
        if bool(outside) != standalone:
            continue
        tool = TOOL.search(handler)
        if tool:
            command = "crew-tool.py" if tool.group(1).startswith("crew_") else f"{tool.group(1)}.py"
            name, summary = routes.get(verb, ("", ""))
            description = summary if name == command else None
        else:
            description = member_description(root, handler)
        if not description:
            where = f"a `routes` entry on {tool.group(1)} in tools.json" if tool else "a skill or agent with a description"
            problems.append(f"`{verb}` has no description: add {where}")
        qualifier = (outside.group(1) or "").strip() if outside else ""
        if description and qualifier:
            description = f"{qualifier[:1].upper()}{qualifier[1:]}: {description[:1].lower()}{description[1:]}"
        rows.append((trigger, description or "—"))
    return rows, problems


def command_table(root: Path, standalone: bool = False) -> str:
    """The everyday (or, with `standalone`, the outside-the-pipeline) command table."""
    rows, _ = command_rows(root, standalone)
    return "\n".join(["| Command | What it does |", "|---|---|", *(f"| {cmd} | {what} |" for cmd, what in rows)])


def help_text(root: Path) -> str:
    """What `crew help` prints: the everyday table, then the standalone one."""
    return f"{command_table(root)}\n\nStandalone, not a pipeline stage:\n\n{command_table(root, standalone=True)}"
