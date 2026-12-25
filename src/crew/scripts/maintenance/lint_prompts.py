"""Prompt frontmatter, tool grants, and the always-on budget with the per-file size ceilings.

A rule is `.mdc` with `description` and `alwaysApply`; install imports each always-on one into the global
CLAUDE.md for Claude Code, and those rules with `AGENTS.md` and `.claude/CLAUDE.md` are the budget. A skill declares `name` and
`description`. Every `mcp__<server>__<tool>` and bare `tools:` id resolves against `tools.json`.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from crew.core.repo.guidance import PATH_KEY
from crew.core.review import review_personas as registry
from crew.harness.targets.adapters import ACCESS, PROTECTED_RULE, always_on
from crew.lib.markdown import after_frontmatter, frontmatter, frontmatter_text
from crew.scripts.maintenance.lint_files import ADDONS, AGENTS, SKILLS, TEMPLATES, bases, core_name, is_template, line_no, rel, sources
from crew.scripts.maintenance.lint_writing import VERB_ENTRY

# The always-on total plus 300 tokens of headroom; raise it only with a new measurement.
MAX_ALWAYS_RULE_TOKENS = 3254
# The always-on rules el-capitan installs (`rules/`, without the repository's own AGENTS.md and CLAUDE.md), in bytes.
MAX_ALWAYS_RULE_BYTES = 10_000
# An agent or skill file is read whole, so its ceiling is bytes rather than a token estimate: prose
# above it belongs in a references file. 11,500 keeps every file 500 bytes clear of the 12 KB mark.
MAX_PROMPT_FILE_BYTES = 11_500
MAX_PROMPT_FILE_LINES = 500
# Headroom: in CI (`CI` set) `--budget` fails a prompt file above 90% of its ceiling and the always-on set above 95% of
# its own, so the next change has room to add text without squeezing what is there; the fix is a cut or a move to
# references/. Elsewhere the band is a warning on stderr.
PROMPT_HEADROOM = 0.90
ALWAYS_HEADROOM = 0.95
ALWAYS_LOADED_PROJECT_FILES = ("AGENTS.md", ".claude/CLAUDE.md")
PROMPT_ROOTS = (AGENTS, SKILLS)
# The default ref whose merge base with HEAD the `--budget` report measures prompt growth from (`--delta-base`
# overrides it); information only, never a finding.
DELTA_BASE = "origin/main"
# What `prompt_byte_delta` measures: agent and skill Markdown, the templates, the rules, and the always-loaded files.
DELTA_ROOTS = (*PROMPT_ROOTS, "src/crew", "rules", ADDONS, *ALWAYS_LOADED_PROJECT_FILES)
# A dispatched agent's `tools:` line is an allowlist: its class's native tools, then the placeholder install
# fills with one `mcp__<server>__*` per server in `mcp` of ~/.agent/config.json (crew.harness.targets.adapters.render_agent).
# A deny list cannot keep out claude.ai connectors, plugin servers or tools the harness adds later; an
# allowlist names exactly what the agent reaches. Agents that inherit (the writer and the inline
# orchestrators) carry no `tools:` line, and no agent carries `disallowedTools`.
# A YAML comment, so the source line is a valid list of the native tools until install renders it.
MCP_PLACEHOLDER = "  # {{mcp_servers}}"
READONLY_AGENT_TOOLS = ("Read", "Grep", "Glob")
# reviewer-probe writes one throwaway artifact and runs it; with Bash, "no edit outlives the run" is likewise
# an instruction, not a deny.
PROBE_AGENT_TOOLS = (*READONLY_AGENT_TOOLS, "Write", "Bash")
# The agents outside the read-only class: (readonly: true expected; native tools, None when it inherits). The
# probe and the builder write, so `readonly` would block them; the orchestrators are skills, not agents. Every
# other agent is (True, READONLY_AGENT_TOOLS).
AGENT_CLASSES: dict[str, tuple[bool, tuple[str, ...] | None]] = {"reviewer-probe": (False, PROBE_AGENT_TOOLS), "crew-builder": (False, None)}
TOOLS_LINE = re.compile(r"^tools:[ \t]*(.*)$", re.MULTILINE)
# Every `reviewer-*` agent (the review lenses) declares its tool-call budget once
# (`tool_budget:`), says it in its text, and gets two turns past it, so the reply never competes with a tool call for
# the last turn. The exempt ones are not personas: explorers, the layer pre-pass and the probe set their own budgets.
BUDGETED_PREFIXES = ("reviewer-",)
BUDGET_EXEMPT = ("reviewer-explorer", "reviewer-probe")
REPLY_TURNS = 2
STATED_BUDGET = re.compile(r"stop calling tools at (\d+)\b", re.IGNORECASE)
MANIFEST = "src/crew/tools.json"
MCP_REFERENCE = re.compile(r"mcp__([a-z0-9-]+)__([a-z0-9_]+)")
Findings = list[tuple[str, int, str, str]]


def lint_project_rule_imports(root: Path) -> Findings:
    """A project CLAUDE.md imports no always-on rule: the always-on set has one owner, the `alwaysApply` frontmatter,
    and install's block in `~/.claude/CLAUDE.md` imports it (`install_blocks.global_rule_imports`)."""
    installed = set(always_on(root, bases(root)[1:]))
    message = "the always-on set has one owner, the alwaysApply frontmatter; install's block in ~/.claude/CLAUDE.md imports it"
    findings: Findings = []
    for path in (root / "CLAUDE.md", root / ".claude/CLAUDE.md"):
        text = path.read_text(errors="replace") if path.is_file() else ""
        findings += [
            (rel(root, path), line_no(text, match.start()), "project-rule-import", f"drop `{match.group().rstrip()}`: {message}")
            for match in re.finditer(r"^@(?:\S*/)?([^/\s]+)\.mdc?[ \t]*$", text, re.M)
            if match.group(1) in installed
        ]
    return findings


def always_on_files(root: Path) -> list[tuple[str, int]]:
    """Every file a request pays for in a default install (no add-on), with its size in bytes, largest first."""
    sizes = [(f"rules/{stem}.mdc", len((root / "rules" / f"{stem}.mdc").read_text(errors="replace"))) for stem in always_on(root)]
    for name in ALWAYS_LOADED_PROJECT_FILES:
        path = root / name
        if path.is_file():
            sizes.append((name, len(path.read_text(errors="replace"))))
    return sorted(sizes, key=lambda entry: -entry[1])


def prompt_files(root: Path) -> list[Path]:
    """Every agent and skill Markdown file, core's and the add-ons', references included, and the code's prompt
    templates."""
    found: list[Path] = [path for path in root.glob(TEMPLATES) if path.is_file()]
    for base in bases(root):
        found.extend(path for pattern in PROMPT_ROOTS for path in (base / pattern).rglob("*.md") if path.is_file())
    return sorted(found)


def is_prompt_path(name: str) -> bool:
    """A repository-relative path `prompt_byte_delta` counts, an add-on's as its core equivalent."""
    name = core_name(name)
    if name in ALWAYS_LOADED_PROJECT_FILES:
        return True
    if name.startswith("rules/"):
        return name.count("/") == 1 and name.endswith(".mdc")
    if name.startswith("src/crew/"):
        return is_template(name)
    return name.startswith(tuple(f"{prefix}/" for prefix in PROMPT_ROOTS)) and name.endswith(".md")


def prompt_byte_delta(root: Path, base: dict[str, int]) -> list[tuple[str, int]]:
    """(path, bytes now minus bytes in `base`) for each prompt file that differs; an added file counts from 0 and a
    removed one goes to 0. `base` maps paths to sizes at the base ref (`lib.git.tree_sizes` over `DELTA_ROOTS`)."""
    paths = [rel(root, path) for path in prompt_files(root)]
    paths += [rel(root, path) for path in sources(root, "rules/*.mdc")] + list(ALWAYS_LOADED_PROJECT_FILES)
    current = {name: (root / name).stat().st_size for name in paths if (root / name).is_file()}
    measured = set(current) | {name for name in base if is_prompt_path(name)}
    deltas = [(name, current.get(name, 0) - base.get(name, 0)) for name in sorted(measured)]
    return [(name, delta) for name, delta in deltas if delta]


def headroom(size: float, ceiling: int, share: float) -> bool:
    """True when `size` is within its ceiling but above `share` of it, the band `prompt-headroom` reports."""
    return ceiling * share < size <= ceiling


def lint_budget(root: Path, all_files: list[Path]) -> Findings:
    """The always-on token estimate and the per-file size caps with their headroom."""
    findings: Findings = []
    sizes = always_on_files(root)
    always = sum(size // 4 for _, size in sizes)
    largest, size = sizes[0] if sizes else ("rules", 0)
    if always > MAX_ALWAYS_RULE_TOKENS:
        findings.append(
            (largest, 1, "budget", f"always-on set estimates {always} tokens (>{MAX_ALWAYS_RULE_TOKENS}); largest contributor {largest} ({size} bytes)")
        )
    elif headroom(always, MAX_ALWAYS_RULE_TOKENS, ALWAYS_HEADROOM):
        findings.append(
            (
                largest,
                1,
                "prompt-headroom",
                f"headroom exceeded, fails --budget: always-on set estimates {always} tokens, above "
                f"{ALWAYS_HEADROOM:.0%} of {MAX_ALWAYS_RULE_TOKENS}; cut text or move it to a references/ file "
                f"(largest: {largest})",
            )
        )
    rule_bytes = sum((root / name).stat().st_size for name, _ in sizes if name.startswith("rules/"))
    if rule_bytes > MAX_ALWAYS_RULE_BYTES:
        findings.append(("rules", 1, "budget", f"always-on rules are {rule_bytes} bytes (>{MAX_ALWAYS_RULE_BYTES}); cut text or move it to a skill"))
    for path in all_files:
        name = rel(root, path)
        lines = path.read_text(errors="replace").count("\n") + 1
        if core_name(name).startswith((f"{AGENTS}/", f"{SKILLS}/")) and lines > MAX_PROMPT_FILE_LINES:
            findings.append((name, 1, "budget", f"{lines} lines (>{MAX_PROMPT_FILE_LINES})"))
    for path in prompt_files(root):
        size = path.stat().st_size
        if size > MAX_PROMPT_FILE_BYTES:
            findings.append(
                (
                    rel(root, path),
                    1,
                    "prompt-budget",
                    f"{size} bytes (>{MAX_PROMPT_FILE_BYTES}); move reference material into a references/ file read on demand",
                )
            )
        elif headroom(size, MAX_PROMPT_FILE_BYTES, PROMPT_HEADROOM):
            findings.append(
                (
                    rel(root, path),
                    1,
                    "prompt-headroom",
                    f"headroom exceeded, fails --budget: {size} bytes, above {PROMPT_HEADROOM:.0%} of {MAX_PROMPT_FILE_BYTES}; cut text or move it to a references/ file",
                )
            )
    return findings if os.environ.get("CI") else warn_headroom(findings)


def warn_headroom(findings: Findings) -> Findings:
    """Print each `prompt-headroom` finding to stderr as a warning and return the rest: outside CI the band informs, in CI it fails."""
    for path, line, rule, message in findings:
        if rule == "prompt-headroom":
            print(f"warning: {path}:{line}: {rule}: {message.replace('fails --budget', 'fails in CI')}", file=sys.stderr)
    return [finding for finding in findings if finding[2] != "prompt-headroom"]


def kind(text: str) -> str:
    """The frontmatter finding's prefix: `missing` with no opening `---`, else `invalid`."""
    return "invalid" if text.startswith("---\n") else "missing"


def lint_rule_setup(root: Path) -> Findings:
    """Every rule, core's and the add-ons', is `.mdc` with the required frontmatter, no add-on replaces core's hard
    constraints (`PROTECTED_RULE`, which install refuses too), and the project CLAUDE.md imports none."""
    findings = lint_project_rule_imports(root)
    for path in sources(root, "rules/*"):
        if not path.is_file():
            continue
        name = rel(root, path)
        if name.startswith(f"{ADDONS}/") and core_name(name) == PROTECTED_RULE:
            findings.append((name, 1, "addon-protected-rule", f"rename it: an add-on may not replace {PROTECTED_RULE}"))
        if path.suffix == ".md":
            findings.append((name, 1, "inactive-rule-extension", "Cursor rules must use .mdc"))
            continue
        if path.suffix != ".mdc":
            continue
        text = path.read_text(errors="replace")
        block, error = frontmatter_text(text)  # Cursor's rule frontmatter is not YAML (`globs: **/*.ts`)
        if block is None:
            findings.append((name, 1, f"{kind(text)}-rule-frontmatter", error))
            continue
        if not re.search(r"^description:\s*\S", block, re.MULTILINE):
            findings.append((name, 1, "invalid-rule-frontmatter", "add description"))
        if not re.search(r"^alwaysApply:\s*(?:true|false)\s*$", block, re.MULTILINE):
            findings.append((name, 1, "invalid-rule-frontmatter", "set alwaysApply true or false"))
    return findings


def lint_skill_setup(root: Path) -> Findings:
    """Every skill declares its identity and stays invocable by the Skill tool: its description is its trigger."""
    findings: Findings = []
    for path in sources(root, f"{SKILLS}/*/SKILL.md"):
        text = path.read_text(errors="replace")
        name = rel(root, path)
        fields, error = frontmatter(text)
        if fields is None:
            findings.append((name, 1, "invalid-skill-frontmatter", error))
            continue
        for key in ("name", "description"):
            if not str(fields.get(key) or "").strip():
                findings.append((name, 1, "invalid-skill-frontmatter", f"add {key}"))
        if fields.get("disable-model-invocation"):
            findings.append((name, 1, "skill-invocable", "drop disable-model-invocation: the workflow is invoked with the Skill tool"))
        description = str(fields.get("description") or "")
        if "'crew " in description:
            findings.append((name, 1, "skill-prefix-trigger", "trigger on what the user asks for (\"Use when the user asks to ...\"), not a 'crew ...' prefix"))
        if isinstance(pattern := fields.get(PATH_KEY), str):
            try:
                re.compile(pattern)
            except re.error as error:
                findings.append((name, 1, "skill-paths-regex", f"{PATH_KEY} `{pattern}` does not compile ({error}); path guidance skips this skill"))
    return findings


def expected_tools(native: tuple[str, ...]) -> str:
    """The exact `tools:` value of an allowlist class: its native tools, then the placeholder install fills."""
    return ", ".join(native) + MCP_PLACEHOLDER


def lint_agent_readonly(root: Path) -> Findings:
    """Each agent follows its class in AGENT_CLASSES (else the read-only class): `readonly: true` as the
    class says (Cursor), and in Claude Code either exactly its class's `tools:` line with the placeholder
    or, for an inheriting agent, none; no agent carries `disallowedTools`."""
    findings: Findings = []
    for path in sources(root, f"{AGENTS}/*.md"):
        text = path.read_text(errors="replace")
        fields, error = frontmatter(text)
        if fields is None:
            findings.append((rel(root, path), 1, f"{kind(text)}-agent-frontmatter", error))
            continue
        name, block = rel(root, path), frontmatter_text(text)[0] or ""
        if fields.get("access") not in ACCESS:
            findings.append((name, 1, "agent-access", f"set access: to one of {', '.join(ACCESS)} (the class every harness adapter maps)"))
        readonly, native = AGENT_CLASSES.get(path.stem, (True, READONLY_AGENT_TOOLS))
        if not readonly and fields.get("readonly") is True:
            findings.append((name, 1, "unexpected-readonly", f"{path.stem} writes, so readonly: true would block every edit"))
        elif readonly and fields.get("readonly") is not True:
            findings.append(
                (
                    name,
                    1,
                    "missing-readonly",
                    "set readonly: true, or give the agent a class in AGENT_CLASSES in lint_prompts.py "
                    "(its readonly value, and its native tools or None when it inherits them) with a reason",
                )
            )
        tools_line = TOOLS_LINE.search(block)  # read as text: its `# {{mcp_servers}}` comment is part of the contract
        where = line_no(block, tools_line.start()) + 1 if tools_line else 1
        if native is None and tools_line:
            findings.append((name, where, "agents-inherit-tools", f"{path.stem} inherits the session's tools: drop the tools: line"))
        elif native is not None and (not tools_line or tools_line.group(1).strip() != expected_tools(native)):
            findings.append(
                (
                    name,
                    where,
                    "agents-inherit-tools",
                    f"set tools: {expected_tools(native)} (the class list in AGENT_CLASSES, then the placeholder install fills with the configured MCP servers)",
                )
            )
        if "disallowedTools" in fields:
            findings.append((name, 1, "agents-inherit-tools", "drop disallowedTools: the tools: allowlist decides what the agent reaches"))
        if "model" in fields:
            findings.append((name, 1, "agent-model-key", "drop model: every harness runs an agent on the invoking model when the key is absent"))
        lens = registry.BY_NAME.get(path.stem.removeprefix("reviewer-")) if path.stem.startswith("reviewer-") else None
        preloads = [str(skill) for skill in fields.get("skills") or []]
        if lens is not None and preloads != list(lens.preload):
            want = ", ".join(lens.preload) or "none"
            findings.append((name, 1, "persona-skills-registry", f"set skills: to {want}, the lens's skills.preload in personas.json"))
    return findings


def lint_readonly_agent_crew_tools(root: Path) -> Findings:
    """Read-only agents cannot name a catalogued crew tool, including through their references or preloaded skills."""
    verb_file = root / "src/crew/tools/crew_tool.py"
    if not verb_file.is_file():
        return []
    verbs = {f"crew_{name.replace('-', '_')}" for name in VERB_ENTRY.findall(verb_file.read_text(encoding="utf-8"))}
    found: dict[tuple[str, int, str], list[str]] = {}
    for path in sources(root, f"{AGENTS}/*.md"):
        readonly, _tools = AGENT_CLASSES.get(path.stem, (True, READONLY_AGENT_TOOLS))
        if not readonly:
            continue
        text = path.read_text(errors="replace")
        fields, _error = frontmatter(text)
        related = [path, *preloaded_skills(root, fields)]
        related = linked_references(root, related)
        for candidate in related:
            content = candidate.read_text(errors="replace")
            for match in re.finditer(r"\bcrew_[a-z_]+\b", content):
                if match.group() in verbs:
                    key = (rel(root, candidate), line_no(content, match.start()), match.group())
                    found.setdefault(key, []).append(path.stem)
    return [
        (file, line, "readonly-agent-crew-tool", f"read-only agent{'s' if len(set(agents)) > 1 else ''} {', '.join(sorted(set(agents)))} cannot call {tool}")
        for (file, line, tool), agents in found.items()
    ]


def preloaded_skills(root: Path, fields: dict | None) -> list[Path]:
    """The skill files an agent preloads through its frontmatter."""
    return [skill for name in (fields or {}).get("skills") or [] if (skill := root / SKILLS / str(name) / "SKILL.md").is_file()]


def linked_references(root: Path, paths: list[Path]) -> list[Path]:
    """Each initial prompt file and its recursively linked in-repository references, once."""
    pending, found = list(paths), []
    while pending:
        candidate = pending.pop()
        resolved = candidate.resolve()
        if resolved in found:
            continue
        found.append(resolved)
        content = resolved.read_text(errors="replace")
        for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", content):
            reference = (resolved.parent / target).resolve()
            if reference.is_file() and root.resolve() in reference.parents and "references" in reference.parts:
                pending.append(reference)
    return found


def lint_turn_budget(root: Path) -> Findings:
    """Each persona (`BUDGETED_PREFIXES`, less `BUDGET_EXEMPT`) declares `tool_budget: N` with `maxTurns` at least
    N + 2 and states "stop calling tools at N" once in its text; any agent that declares a budget gets both checks."""
    findings: Findings = []
    for path in sources(root, f"{AGENTS}/*.md"):
        text = path.read_text(errors="replace")
        fields, _ = frontmatter(text)
        if fields is None:
            continue
        name, body = rel(root, path), after_frontmatter(text)
        calls, turns = fields.get("tool_budget"), fields.get("maxTurns")
        if not isinstance(calls, int):
            if path.stem.startswith(BUDGETED_PREFIXES) and path.stem not in BUDGET_EXEMPT:
                findings.append((name, 1, "persona-turn-budget", "declare tool_budget: N in the frontmatter"))
            continue
        if not isinstance(turns, int) or turns < calls + REPLY_TURNS:
            findings.append(
                (name, 1, "persona-turn-budget", f"set maxTurns to at least {calls + REPLY_TURNS} (tool_budget + {REPLY_TURNS}), so the reply has its own turn")
            )
        if STATED_BUDGET.findall(body) != [str(calls)]:
            findings.append((name, 1, "persona-turn-budget", f'say the budget once in the text: "stop calling tools at {calls}"'))
    return findings


def lint_native_tool_ids(root: Path, native: set[str]) -> Findings:
    """Each native id of an agent's `tools:` line and of every class list is in `native_tools`, so a typo fails."""
    findings: Findings = []
    for stem, (_, tools) in {"read-only class": (True, READONLY_AGENT_TOOLS), **AGENT_CLASSES}.items():
        findings += [
            ("src/crew/scripts/maintenance/lint_prompts.py", 1, "tool-id-unknown", f"{tool} ({stem} in AGENT_CLASSES) is not in native_tools")
            for tool in tools or ()
            if tool not in native
        ]
    for path in sources(root, f"{AGENTS}/*.md"):
        text = path.read_text(errors="replace")
        block = frontmatter_text(text)[0] or ""
        match = TOOLS_LINE.search(block)
        for tool in match.group(1).split("#", 1)[0].split(",") if match else []:
            if tool.strip() and not tool.strip().startswith("mcp__") and tool.strip() not in native:
                findings.append((rel(root, path), line_no(block, match.start()) + 1, "tool-id-unknown", f"{tool.strip()} is not in native_tools of tools.json"))
    return findings


def load_tool_surface(root: Path) -> tuple[dict[str, list[str]], set[str], Findings]:
    """Read the MCP-server and native-tool allowlists that tool references are resolved against."""
    try:
        data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return {}, set(), [(MANIFEST, 1, "invalid-tool-catalog", str(error))]
    findings: Findings = []
    servers = data.get("mcp_servers")
    # JSON object keys are always strings, so only the values need checking.
    if not isinstance(servers, dict) or not all(isinstance(tools, list) and all(isinstance(tool, str) for tool in tools) for tools in servers.values()):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", "mcp_servers must map server names to lists of tool names"))
        servers = {}
    native = data.get("native_tools")
    if not isinstance(native, list) or not all(isinstance(tool, str) for tool in native):
        findings.append((MANIFEST, 1, "invalid-tool-catalog", "native_tools must be a list of tool names"))
        native = []
    return servers, set(native), findings


def lint_mcp_references(root: Path, paths: list[Path], servers: dict[str, list[str]]) -> Findings:
    """Resolve every mcp__<server>__<tool> reference against the declared allowlist."""
    findings: Findings = []
    for path in paths:
        text = path.read_text(errors="replace")
        for match in MCP_REFERENCE.finditer(text):
            server, tool = match.group(1), match.group(2)
            if server not in servers:
                findings.append((rel(root, path), line_no(text, match.start()), "mcp-tool-unknown", f"{match.group(0)}: server {server} is not in mcp_servers"))
            elif tool not in servers[server]:
                findings.append(
                    (rel(root, path), line_no(text, match.start()), "mcp-tool-unknown", f"{match.group(0)}: {server} has no tool {tool} in mcp_servers")
                )
    return findings


def lint_tool_surface(root: Path, all_files: list[Path]) -> Findings:
    """The catalog check, then the MCP reference and native id checks; a malformed catalog suppresses both."""
    servers, native, findings = load_tool_surface(root)
    if findings:
        return findings
    verbs = root / "src/crew/tools/crew_tool.py"
    crew = [f"crew_{verb.replace('-', '_')}" for verb in VERB_ENTRY.findall(verbs.read_text(encoding="utf-8"))] if verbs.is_file() else []
    return lint_mcp_references(root, all_files, {**servers, "crew-ops": crew}) + lint_native_tool_ids(root, native)
