"""Reference integrity in documents, and the handoff trailer grammar.

A backticked repo path, an installed `~/.agent/bin/<name>`, an `.mdc` or agent, and a `crew <verb>`
must resolve; a failure hidden by `2>/dev/null` is reported. A trailer is one `> Next:` line, last, printing a
tool's `next`; a hard-coded `> Next: run` sentence fails, and so do a stage key `next-steps.json` has no rule for and a
diagram arrow that names none of its keys or a gate.
"""

from __future__ import annotations

import re
from pathlib import Path

from crew.lib.markdown import fence_lines, fences, frontmatter, frontmatter_text, lines_of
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
TRAILER = re.compile(r"^\s*> Next: (?P<body>.*)$")
ANY_NEXT = re.compile(r"Next:")
# The tools whose `next` a trailer prints: the stage tools and `crew_next_step` (`core/task/task_next.py`).
NEXT_TOOLS = ("crew_next_step", "crew_review_finish", "crew_review_close", "crew_task_ship", "crew_task_prepare")
NEXT_TOOL = re.compile(rf"`next`.*`({'|'.join(NEXT_TOOLS)})\b")
HARD_CODED = re.compile(r"> Next:(?P<body>.*)")
CREW_COMMAND = re.compile(r"`crew [a-z]")
NEXT_STEPS = "src/crew/core/task/next-steps.json"
DIAGRAM = "docs/architecture.md"
ARROW = re.compile(r'(?:-->|-\.->|==>)(?:\|"?(?P<label>[^|"]*)"?\|)?')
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
    if path != router:
        for line, value in enumerate(text.splitlines(), 1):
            for command in re.findall(r"\bcrew\s+([a-z-]+)", value):
                if command in {"member", "command", "commands", "triggers", "protocol"}:
                    continue
                if command not in routed_commands:
                    findings.append((name, line, "unrouted-command", f"crew {command} has no routing row"))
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
    return [
        (name, line_no(text, match.start()), "git-fact-in-prompt", "ask crew_repo_facts (or crew_task_worktree for worktrees) instead of running git")
        for match in GIT_FACT.finditer(text)
    ]


def lint_agent_skills(root: Path) -> Findings:
    """An agent preloads every skill its text names as `` `<name>` skill ``, a core agent only core skills, and a
    `worker` agent has no `tools:` line.

    A command skill (its description carries a `'crew ...'` trigger) is exempt: an agent names the command that
    dispatches it, it does not run one. A worker inherits the session's tools; any `tools:` line narrows them.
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
        block = frontmatter_text(text)[0] or ""
        if fields.get("access") == "worker" and (tools := TOOLS_KEY.search(block)):
            findings.append((name, line_no(block, tools.start()) + 1, "worker-tools-line", "drop the tools: line: a worker inherits the session's tools"))
    return findings


def handoff_files(root: Path) -> list[Path]:
    """Every file the grammar governs: skills, agents and their references, and rules, core's and the add-ons'."""
    # The shared references load beside every agent, so the grammar governs them too: a trailer rule
    # stated in `dispatch.md` and a stray `Next:` beside it belong to the same contract.
    patterns = (f"{SKILLS}/*/SKILL.md", f"{AGENTS}/*.md", f"{AGENTS}/*/references/*.md", f"{AGENTS}/references/*.md")
    patterns += (f"{SKILLS}/*/references/*.md", "rules/*.mdc")
    return [path for pattern in patterns for path in sources(root, pattern)]


def unfenced_lines(text: str) -> list[tuple[int, str]]:
    """Each line outside fenced blocks, with its 1-based number."""
    fenced = fence_lines(text)
    return [(number, line.rstrip("\r\n")) for number, line in enumerate(lines_of(text), 1) if number - 1 not in fenced and line]


def prose_lines(text: str) -> list[tuple[int, str]]:
    """`unfenced_lines` with every code span blanked, a span tracked across lines and closed by a run of its length."""
    kept: list[tuple[int, str]] = []
    span = 0
    for number, line in unfenced_lines(text):
        visible: list[str] = []
        index = 0
        while index < len(line):
            char = line[index]
            if char != "`":
                visible.append(" " if span else char)
                index += 1
                continue
            run = len(line) - len(line[index:].lstrip("`"))
            if span == 0:
                span = run
            elif run == span:
                span = 0
            visible.append(" " * run)
            index += run
        kept.append((number, "".join(visible).rstrip()))
    return kept


def trailer_problems(name: str, text: str) -> Findings:
    """The rules for a file that emits a trailer: exactly one, last, and printing a tool's `next`."""
    lines = unfenced_lines(text)
    trailers = [(number, line) for number, line in lines if TRAILER.match(line)]
    if not trailers:
        return []
    if len(trailers) > 1:
        return [
            (name, number, "handoff-multiple-trailers", f"a file declares one handoff trailer; this is number {index} of {len(trailers)}")
            for index, (number, _) in enumerate(trailers, 1)
            if index > 1
        ]
    number, line = trailers[0]
    last = next((candidate for candidate, value in reversed(lines) if value.strip()), 0)
    if last != number:
        return [(name, number, "handoff-trailer-not-last", "the trailer must be the file's last non-empty line, or nothing after it runs")]
    if not NEXT_TOOL.search(line):
        return [(name, number, "handoff-no-tool", f"a trailer prints the `next` of one of {', '.join(NEXT_TOOLS)}, never its own step")]
    return []


def hard_coded_problems(name: str, text: str) -> Findings:
    """A `> Next:` anywhere, quoted or fenced, naming a `crew <verb>` without printing a tool's `next`: the step is
    `next-steps.json`'s."""
    return [
        (name, number, "handoff-hard-coded", "the next step comes from a tool's `next` (`next-steps.json`); print it instead")
        for number, line in enumerate(lines_of(text), 1)
        if (found := HARD_CODED.search(line)) and CREW_COMMAND.search(found.group("body")) and not NEXT_TOOL.search(found.group("body"))
    ]


def stray_next_problems(name: str, text: str, claimed: set[int] | None = None) -> Findings:
    """A file may not carry an unbackticked `Next:` that reads as one, beyond its own trailer.

    `claimed` holds the line numbers the trailer check already accounted for, so a file with one
    trailer is still checked everywhere else: two handoff sentences in one file is the shape this
    rule exists to stop, and treating "has a trailer" as "is done" hid exactly that.
    """
    seen = claimed or set()
    return [
        (name, number, "handoff-stray-next", "`Next:` outside a quoted trailer is not a handoff; wrap the example in backticks")
        for number, line in prose_lines(text)
        if ANY_NEXT.search(line) and number not in seen
    ]


def lint_handoff(root: Path) -> Findings:
    """Check every governed file: trailers print a tool's `next`, none is hard-coded, no stray `Next:` claims to be one."""
    findings: Findings = []
    for path in handoff_files(root):
        name = rel(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        trailers = [number for number, line in unfenced_lines(text) if TRAILER.match(line)]
        if trailers:
            findings.extend(trailer_problems(name, text))
        findings.extend(hard_coded_problems(name, text))
        findings.extend(stray_next_problems(name, text, set(trailers)))
    return findings


def lint_next_steps(root: Path) -> Findings:
    """Every key a stage tool can emit (`task_next.stage_keys`) has a rule in the root's `next-steps.json`, and every
    arrow of the architecture diagram names one of its rule keys or a gate."""
    from crew.core.task.task_next import stage_keys
    from crew.lib.next_steps import load_table

    table = root / NEXT_STEPS
    if not table.is_file():
        return []
    try:
        rules = load_table(table)
    except ValueError as error:
        return [(NEXT_STEPS, 1, "next-step-gap", str(error))]
    gaps = [(NEXT_STEPS, 1, "next-step-gap", f"no next step defined for {key}: add its rule") for key in stage_keys() if key not in rules]
    return gaps + lint_diagram(root, set(rules))


def lint_diagram(root: Path, keys: set[str]) -> Findings:
    """Every arrow in a `mermaid` block of the architecture doc names a rule key or a gate (`next_steps.GATES`); an
    arrow's endpoints are not checked."""
    from crew.lib.next_steps import GATES

    path, findings = root / DIAGRAM, []
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    for block in (found for found in fences(text) if found.info == "mermaid"):
        for number, line in enumerate(block.body.splitlines(), block.start + 2):
            for label in ((match.group("label") or "").strip() for match in ARROW.finditer(line)):
                if label not in keys and label not in GATES:
                    said = f"the arrow label {label!r} is" if label else "an unlabelled arrow is"
                    findings.append((DIAGRAM, number, "diagram-label", f"{said} no {NEXT_STEPS} rule key or gate ({', '.join(GATES)})"))
    return findings
