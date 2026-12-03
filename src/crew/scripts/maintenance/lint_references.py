"""Reference integrity in documents and the plain-output handoff grammar.

A backticked repo path, an installed `~/.agent/bin/<name>`, an `.mdc` or agent, and a `crew <verb>`
must resolve; a failure hidden by `2>/dev/null` is reported. Workflow trailers and command-shaped
handoffs are rejected.
"""

from __future__ import annotations

import re
from pathlib import Path

from crew.lib.markdown import frontmatter
from crew.scripts.maintenance.lint_files import ADDONS, AGENTS, HOOKS, SKILLS, core_name, glob, line_no, rel, sources

# The memory CLI: a swallowed memory failure is a defect, so its call sites are checked by name.
MEMORY_COMMANDS = ("crew-mem.py",)
REPO_PATH = re.compile(r"`((?:\.agent|\.claude|agents|skills|hooks|rules|evals)/[^`\s]*)`")
INSTALLED = re.compile(r"~/.agent/bin/([\w.-]+)")
RULE_FILE = re.compile(r"([\w-]+\.mdc)")
AGENT_REF = re.compile(r"(?:subagent_type:\s*|@)([\w-]+)")
ROUTING_ROW = re.compile(r"\|\s*`crew ")
SKILL_NAMED = re.compile(r"`([a-z][\w-]*)`\s+skill\b")
TOOLS_KEY = re.compile(r"^tools:(.*)$", re.MULTILINE)  # an agent frontmatter's `tools:` line and its value
# A prompt asks a command for repo facts instead of running git: a failing `git rev-parse` prints
# nothing and the prompt then acts on an empty variable. Mutations and diff reads stay raw.
# `hooks/` is exempt as a tree: a hook is not a prompt, it inspects the exact tree the tool
# call names rather than the session's, and it already handles a failure on every one of those calls.
GIT_FACT = re.compile(
    r"`?git\s+(?:-\S+\s+)*(?:rev-parse|branch\s+--show-current|branch\s+-vv|branch\s+--merged"
    r"|remote\s+get-url|worktree\s+list)|\$\(git\s+(?:-\S+\s+)*(?:rev-parse|branch|remote)"
)
GIT_FACT_EXEMPT_PREFIX = f"{HOOKS}/"
Findings = list[tuple[str, int, str, str]]


def lint_repo_paths(root: Path, paths: list[Path]) -> Findings:
    """Flag backticked repo-relative paths that no longer exist."""
    findings: Findings = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in REPO_PATH.finditer(text):
            target = match.group(1)
            if any(char in target for char in "<>*${}"):
                continue
            if not (root / target.rstrip("/")).exists():
                findings.append((rel(root, path), line_no(text, match.start()), "stale-path", f"{target} does not exist"))
    return findings


def lint_installed_names(root: Path, all_files: list[Path], installed_names: set[str]) -> Findings:
    """Every `~/.agent/bin/<name>` reference resolves to a cataloged command."""
    findings: Findings = []
    for path in all_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        name = rel(root, path)
        for match in INSTALLED.finditer(text):
            script = match.group(1)
            if script not in installed_names:
                findings.append((name, line_no(text, match.start()), "missing-script", f"{script} is not in the src/crew tree"))
    return findings


def routing_commands(router_text: str) -> set[str]:
    """The `crew <command>` verbs the router recognizes, from both its table and its prose."""
    routed = set(re.findall(r"`(crew [^`|]+?)(?:`|\s)", router_text))
    routed.update(re.findall(r"\|\s*`(crew [^`]+)`", router_text))
    return {match.group(1) for command in routed if (match := re.match(r"crew\s+([a-z-]+)", command))}


def addon_commands(root: Path) -> set[str]:
    """The `crew <command>` verbs an add-on skill's description triggers: the router sends a command outside its table
    to the skill whose description names it."""
    paths = glob(root, f"{ADDONS}/*/{SKILLS}/*/SKILL.md")
    descriptions = [str((frontmatter(path.read_text(encoding="utf-8"))[0] or {}).get("description") or "") for path in paths]
    return {command for text in descriptions for command in re.findall(r"'crew ([a-z-]+)", text)}


def lint_swallowed_calls(name: str, lines: list[str]) -> Findings:
    """Flag a memory or agent command whose failure is hidden by `2>/dev/null` or `|| true`.

    State and gate commands must surface failure; audit logging is the one legitimate exception
    because it cannot change a pipeline decision. A hook that must never block a session opts out
    with a `crew-lint: allow-swallow` comment on its own line.
    """
    findings: Findings = []
    for line, value in enumerate(lines, 1):
        if any(command in value for command in MEMORY_COMMANDS) and ("2>/dev/null" in value or "|| true" in value):
            findings.append((name, line, "swallowed-call", "memory command failure is hidden"))
        if "~/.agent/bin/" in value and ("2>/dev/null" in value or re.search(r"\|\|\s*true", value)):
            exempt = "crew-lint: allow-swallow" in value
            if not exempt and not re.search(r"\|\|\s*(echo|printf|exit)", value):
                findings.append((name, line, "swallowed-call", "agent command failure is hidden"))
    return findings


def lint_document_refs(root: Path, path: Path, text: str, name: str, rules: set[str], agents: set[str], routed_commands: set[str], router: Path) -> Findings:
    """The per-document references: rules, agents, routing, frontmatter, relative references."""
    findings: Findings = []
    for match in RULE_FILE.finditer(text):
        candidate = match.group(1)
        if candidate not in rules and candidate != path.name:
            findings.append((name, line_no(text, match.start()), "missing-rule-file", f"{candidate} is not a rule file"))
    for match in AGENT_REF.finditer(text):
        agent = match.group(1)
        if agent.startswith("crew-") and agent not in agents:
            findings.append((name, line_no(text, match.start()), "missing-agent", f"{agent} is not in {AGENTS}"))
    # Specialized skills are selected by their names, not by a stage-command routing table.
    findings.extend(lint_swallowed_calls(name, text.splitlines()))
    if path.suffix == ".md" and (core_name(name).startswith(f"{AGENTS}/") or path.name == "SKILL.md"):
        if text.startswith("---"):
            fields = frontmatter(text)[0] or {}
            for key in ("name", "description"):
                if key not in fields:
                    findings.append((name, 1, "bad-frontmatter", f"frontmatter lacks {key}"))
        for match in re.finditer(r"\]\((references/[^)#]+)\)", text):
            if not (path.parent / match.group(1)).is_file():
                findings.append((name, line_no(text, match.start()), "missing-reference", f"{match.group(1)} does not exist"))
    if path != router and core_name(name) != f"{SKILLS}/crew-review/SKILL.md":  # crew-review's mode table is not routing
        for match in ROUTING_ROW.finditer(text):
            findings.append((name, line_no(text, match.start()), "routing-drift", "routing tables belong only in the crew skill"))
    return findings


def lint_documents(root: Path, all_files: list[Path], installed_names: set[str], rules: set[str], router: Path) -> Findings:
    """The per-document checks over every in-scope file, plus the installed-name sweep."""
    findings: Findings = []
    agents = {path.stem for path in sources(root, f"{AGENTS}/*.md")}
    routed_commands = routing_commands(router.read_text(encoding="utf-8") if router.exists() else "") | addon_commands(root)
    findings.extend(lint_installed_names(root, all_files, installed_names))
    for path in all_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        name = rel(root, path)
        for match in re.finditer(r"tasks/(?:\$REPO|<repo>)", text):
            findings.append((name, line_no(text, match.start()), "stale-task-path", "use crew_task_context instead"))
        findings.extend(lint_document_refs(root, path, text, name, rules, agents, routed_commands, router))
        findings.extend(lint_git_facts(name, text))
    return findings


def lint_git_facts(name: str, text: str) -> Findings:
    """Flag a prompt that runs git to learn the repo root, branch, remote, or worktree list.

    Those questions have one answer, `crew-tool.py repo-facts`; a shell snippet fails silently:
    `$(git rev-parse ...)` on a broken checkout yields an empty string that
    the next step treats as a real value. Diff and log reads are not flagged — they read commit
    output, not a repo fact — and neither are approved mutations. Hook scripts are exempt: they are
    not prompts, they inspect the tree their own tool call names, and every one of those calls
    already handles a failure.
    """
    if name.startswith(GIT_FACT_EXEMPT_PREFIX):
        return []
    return [(name, line_no(text, match.start()), "git-fact-in-prompt", "ask crew_repo_facts instead of running git") for match in GIT_FACT.finditer(text)]


def lint_agent_skills(root: Path) -> Findings:
    """An agent preloads every skill its text names as `` `<name>` skill ``, and a core agent only core skills.

    A command skill (its description carries a `'crew ...'` trigger) is exempt: an agent names the command that
    dispatches it, it does not run one.
    """
    commands, known = set(), set()
    for path in sources(root, f"{SKILLS}/*/SKILL.md"):
        known.add(path.parent.name)
        if "'crew " in str((frontmatter(path.read_text(encoding="utf-8", errors="replace"))[0] or {}).get("description", "")):
            commands.add(path.parent.name)
    findings: Findings = []
    for path in sources(root, f"{AGENTS}/*.md"):
        text = path.read_text(encoding="utf-8", errors="replace")
        fields, name = frontmatter(text)[0] or {}, rel(root, path)
        preloads = set(fields.get("skills") or [])
        # A default install renders a core agent with no add-on, so each of its preloads must be a core skill.
        for skill in sorted(map(str, preloads)) if name.startswith(f"{AGENTS}/") else []:
            if not (root / SKILLS / skill / "SKILL.md").is_file():
                findings.append((name, 1, "agent-preload-not-core", f"{skill} is not a core skill: a default install cannot render this agent"))
        for match in SKILL_NAMED.finditer(text):
            skill = match.group(1)
            if skill in known and skill not in commands and skill not in preloads:
                findings.append((name, line_no(text, match.start()), "agent-skill-not-preloaded", f"add {skill} to skills:, or stop naming it"))
    return findings
