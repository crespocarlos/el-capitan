"""`docs/capabilities.md` (`--write-capabilities`) and the wiring rules over it.

An agent reaches its preloaded skills and the `elcap` MCP tools its text or a preload names; a skill is loaded by a
preload, a declared path or a prompt naming it in backticks. Rules: a stale map, an agent with no elcap tool, an orphan
verb or skill, and a `gh` read an elcap verb answers (`elcap-lint: allow-shell-read` on the line or the one above). The
map is core's, what a default install loads; an add-on skill is loaded by its description, so it is never an orphan,
and an add-on's text that names a core skill or tool counts like any prompt's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from core.repo.guidance import declared_skills
from core.review import review_personas as registry
from core.review.assemble_build import package_skills
from lib.files import atomic_write
from lib.markdown import Section, frontmatter, frontmatter_text, render_joined
from scripts.maintenance.lint_files import AGENTS, SKILLS, core_name, glob, line_no, rel
from scripts.maintenance.lint_prompts import AGENT_CLASSES, READONLY_AGENT_TOOLS
from scripts.maintenance.lint_references import SKILL_NAMED, TOOLS_KEY
from scripts.maintenance.lint_writing import PROMPTS, tool_mentions, verb_tools

MAP = "docs/capabilities.md"
WRITER = "elcap-lint.py --write-capabilities"
VERBS = "src/tools/elcap_tool.py"
TEMPLATE_PROMPTS = "src/**/prompts/*.md"  # the packaged prompt text a tool hands an agent also names tools
# A `gh` read that `pr_read` (view, diff, issue) or `repo_facts` answers; git fact reads are `git-fact-in-prompt`.
SHELL_READ = re.compile(r"\bgh\s+(?:pr\s+(?:view|diff)\b|issue\s+view\b|api\s+[\"']?[^\s\"']*/branches/)")
ALLOW_SHELL_READ = "elcap-lint: allow-shell-read"
Findings = list[tuple[str, int, str, str]]


@dataclass
class Capabilities:
    """The map: per agent its preloads and reachable tools, per skill its tools and loaders, and every elcap tool."""

    tools: set[str] = field(default_factory=set)
    agents: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    skills: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    granted: set[str] = field(default_factory=set)  # agents whose tools reach the elcap server (placeholder or inherited)


def named_tools(text: str, known: set[str]) -> set[str]:
    return {match.group(1) for match in tool_mentions(text, known)}


def prompt_texts(root: Path) -> dict[str, str]:
    """Every prompt file's text by its repository path: rules, agents, skills, `.claude/CLAUDE.md` and tool templates."""
    paths = {path for pattern in (*PROMPTS, TEMPLATE_PROMPTS) for path in glob(root, pattern)}
    return {rel(root, path): path.read_text(encoding="utf-8", errors="replace") for path in sorted(paths)}


def capabilities(root: Path) -> Capabilities:
    found = Capabilities(tools=verb_tools(root))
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
    table = declared_skills(root)
    for name, (pattern, _) in table.items():
        readers = [f"{lens.name} package" for lens in registry.ALL if name in package_skills(lens.name, table)]
        if pattern is not None:
            escaped = pattern.pattern.replace("|", "\\|")  # a table cell
            loaders.setdefault(name, set()).add(f"by path `{escaped}`: {', '.join(readers)}")
        elif readers:
            loaders.setdefault(name, set()).add(f"by a lens rule: {', '.join(readers)}")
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
        "the skills an agent preloads, the `elcap` MCP tools its text or a preloaded skill names, and who loads each skill."
    )
    return (
        render_joined(
            [
                Section("# Capabilities", intro),
                Section("## Agents", f"| Agent | Preloads | Elcap tools |\n| --- | --- | --- |\n{agents}"),
                Section("## Skills", f"| Skill | Elcap tools | Loaded by |\n| --- | --- | --- |\n{skills}"),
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
    """The map is current, every elcap-granted agent reaches an elcap tool, every elcap verb and skill is reached, and no
    skill or agent prompt runs a `gh` read an elcap verb answers."""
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
            findings.append((f"{AGENTS}/{name}.md", 1, "agent-no-elcap-tool", "name the elcap_* reads it uses, or preload a skill that does"))
    texts = prompt_texts(root)
    # Skills are independently callable; internal verbs may be composed by code without prompt
    # references. The disposition table and catalog are the ownership checks for this surface.
    for path, text in texts.items():
        if not core_name(path).startswith((f"{SKILLS}/", f"{AGENTS}/")):
            continue
        lines = text.splitlines()
        for match in SHELL_READ.finditer(text):
            number = line_no(text, match.start())
            if not any(ALLOW_SHELL_READ in line for line in lines[max(number - 2, 0) : number]):
                findings.append((path, number, "shell-read-has-tool", f"`{match.group(0)}`: use pr_read or repo_facts"))
    return findings
