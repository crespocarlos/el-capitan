"""Document discovery, the path helpers every lint family shares, and the rule registry.

`files` is the whole in-scope document set (rules, agents, skills and references, core's and every tracked add-on's,
the catalog page, harness settings, hook scripts), so a family never re-derives it. `RULES` lists every rule once with
its family and summary; `--list-rules` prints it and `test_lint_rules.py` fails an unregistered rule.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path

# Opt-in add-ons, `addons/<name>/` with core's `rules/`, `agents/` and `skills/` layout: lint covers every one git
# tracks in the checkout, whatever an install enables, so a local untracked add-on changes no tracked output.
from crew.harness.adapters import ADDONS
from crew.lib.git import run_git

SKILLS = "skills"  # the canonical skill sources
AGENTS = "agents"  # the canonical agent sources, with the review contracts in `references/`
HOOKS = "hooks"  # the hook rules and `contract.json`
# The one routing table: the on-demand `crew` skill.
ROUTER = f"{SKILLS}/crew/SKILL.md"
# The model-facing prose `lib.markdown.fill` reads, shipped as package data: the one selector lint, budget and CI use.
TEMPLATES = "src/crew/**/prompts/*.md"
SOURCES = ("rules/*.mdc", f"{AGENTS}/**/*.md", f"{SKILLS}/**/SKILL.md", f"{SKILLS}/**/references/*.md")
PATTERNS = (
    TEMPLATES,
    *SOURCES,
    *(f"{ADDONS}/*/{pattern}" for pattern in SOURCES),
    "src/crew/*.md",
    ".claude/CLAUDE.md",
    ".claude/settings.json",
    f"{HOOKS}/contract.json",
    f"{HOOKS}/*.sh",
    f"{HOOKS}/guard/*.sh",
)
RULES: dict[str, tuple[str, str]] = {
    # lint_catalog: the command catalog and basenames
    "missing-tool-catalog": ("catalog", "tools.json exists"),
    "invalid-tool-catalog": ("catalog", "tools.json parses; every entry has a name, an audience dir and known, well-typed fields"),
    "cataloged-tool-unavailable": ("catalog", "a command's module and pyproject launcher exist"),
    "command-name": ("catalog", "a command matches ^crew-[a-z0-9-]+.py$"),
    "tool-name": ("catalog", "a tree file is a snake_case module or a cataloged command"),
    "uncataloged-tool": ("catalog", "every entry point and crew- file under src/crew is in tools.json"),
    # lint_prompts: rules, skills, agents and tool grants
    "missing-rule-frontmatter": ("prompts", "a rule file opens with YAML frontmatter"),
    "invalid-rule-frontmatter": ("prompts", "a rule's frontmatter closes, with description and alwaysApply"),
    "addon-protected-rule": ("prompts", "no add-on ships rules/personal.mdc, which would replace core's hard constraints"),
    "inactive-rule-extension": ("prompts", "a rule file uses the .mdc extension"),
    "project-rule-import": ("prompts", "a project CLAUDE.md imports no always-on rule: alwaysApply owns the set, install's global block imports it"),
    "missing-agent-frontmatter": ("prompts", "an agent file opens with YAML frontmatter"),
    "invalid-agent-frontmatter": ("prompts", "an agent's frontmatter closes"),
    "invalid-skill-frontmatter": ("prompts", "a skill's frontmatter parses with name and description"),
    "skill-invocable": ("prompts", "a skill keeps model invocation on: the Skill tool runs it, its description triggers it"),
    "skill-trigger-first": ("prompts", "a skill with a 'crew ...' trigger leads its description with it"),
    "skill-paths-regex": ("prompts", "a skill's skill_paths is a regular expression that compiles"),
    "missing-readonly": ("prompts", "a read-only agent declares readonly: true"),
    "agent-access": ("prompts", "an agent declares access: readonly, probe, worker or inline"),
    "unexpected-readonly": ("prompts", "a write-capable agent does not declare readonly"),
    "agents-inherit-tools": ("prompts", "an agent's tools: line is its class list plus the MCP placeholder, or absent"),
    "persona-turn-budget": ("prompts", "a persona declares tool_budget, states it once, and maxTurns >= budget + 2"),
    "mcp-tool-unknown": ("prompts", "an MCP tool id is in the catalog"),
    "tool-id-unknown": ("prompts", "a native tool id is in the catalog"),
    # lint_references: paths, installed names and routing
    "bad-frontmatter": ("references", "an agent or skill frontmatter has name and description"),
    "missing-reference": ("references", "a linked reference file exists"),
    "missing-rule-file": ("references", "a named rule file exists"),
    "missing-agent": ("references", "a named agent exists"),
    "missing-script": ("references", "an ~/.agent/bin name is in the src/crew tree"),
    "stale-path": ("references", "a repository path named in a document exists"),
    "stale-task-path": ("references", "a task path comes from crew_task_context"),
    "routing-drift": ("references", "routing tables live only in the crew skill"),
    "unrouted-command": ("references", "a crew verb named in a prompt has a routing row"),
    "swallowed-call": ("references", "a command's failure is not hidden by 2>/dev/null or || true"),
    "git-fact-in-prompt": ("references", "a prompt asks a command, not git, for a fact"),
    "agent-skill-not-preloaded": ("references", "an agent preloads every non-command skill its text names"),
    "agent-preload-not-core": ("references", "a core agent preloads only core skills, so a default install renders it"),
    "worker-tools-line": ("references", "a worker agent has no tools: line, so it inherits the session's tools"),
    # lint_capabilities: docs/capabilities.md and the wiring it shows
    "capabilities-current": ("references", "docs/capabilities.md equals what crew-lint.py --write-capabilities prints"),
    "agent-no-crew-tool": ("references", "an agent granted the crew server reaches a crew_* tool through its text or a preload"),
    "orphan-tool": ("references", "every crew_* verb is named by a prompt"),
    "orphan-skill": ("references", "every skill is preloaded, routed or named by a prompt"),
    "shell-read-has-tool": ("references", "no gh pr view|diff, gh issue view or branch read a crew read verb answers"),
    # lint_references (handoff): the `> Next:` trailer and the table it prints from
    "handoff-no-tool": ("references", "a trailer prints a tool's `next`"),
    "handoff-hard-coded": ("references", "no `> Next: run` sentence: the step is the table's"),
    "handoff-multiple-trailers": ("references", "one trailer per file"),
    "handoff-trailer-not-last": ("references", "the trailer is the last non-empty line"),
    "handoff-stray-next": ("references", "no `Next:` outside the trailer"),
    "next-step-gap": ("references", "every stage key a tool emits has a rule in next-steps.json"),
    "diagram-label": ("references", "every architecture-diagram arrow names a next-steps.json rule key or a gate"),
    # lint_writing: transitions, edits, hooks, local state
    "progress-not-a-transition": ("writing", "a PROGRESS write is a declared transition"),
    "shell-file-edit": ("writing", "prompts edit files with the edit tool, not shell"),
    "unregistered-hook": ("writing", "every hook script is a rule in hooks/contract.json"),
    "hook-timeout": ("writing", "every contract rule sets a timeout"),
    "harness-knowledge": ("writing", "harness payload and registration words only in src/crew/harness/"),
    "tracked-local-state": ("writing", "local state under .agent is not tracked"),
    # lint_prompts (--budget)
    "budget": ("prompts", "the always-on set fits its token ceiling and an agent or skill file its line cap"),
    "prompt-budget": ("prompts", "each prompt file fits its byte ceiling"),
    "prompt-headroom": ("prompts", "a prompt file stays within 90% of its ceiling, the always-on set within 95%"),
    # lint_python and lint_imports: repository rules for src/crew (Ruff, configured in ruff.toml, owns the generic ones)
    "module-size": ("python", "no module over 600 lines, entry points included, in src/crew"),
    "package-direction": ("python", "an import crosses packages only along an edge TOOLS.md declares"),
    "direct-git": ("python", "no git argv outside lib/git.py"),
    "no-cwd-git": ("python", "no Path.cwd(), os.getcwd() or git call with a None root in src/crew/core and src/crew/tools, but a CLI option's default="),
    "single-owner": ("python", "one definition per shared helper; PROGRESS.md and owner/repo parsing in their owners"),
    "no-systemexit-str": ("python", 'no raise SystemExit("message") (exit 1); lib.cli.fail exits 2'),
    "no-sibling-subprocess": ("python", "no module runs a sibling crew-*.py as a process to reach its logic"),
    "pipe-read-eof": ("python", "a while loop reading a subprocess pipe leaves on its read variable's end of file"),
    "prose-in-code": ("python", "no src/crew literal over 200 characters with two sentences, or addressing the model; prose goes in a prompts/*.md template"),
    "one-renderer": (
        "python",
        "outside lib/markdown.py: no literal holding a `\\n---\\n` line or a newline-ended heading line (bare or with text after "
        "it), no `+` with a heading literal, no imported `RULE`, and no heading-only or `---` literal listed in or added to a list "
        "a function joins on a newline-only string",
    ),
    # lint_writing: what prompts, docs and tool sources say
    "removed-command-form": ("writing", "no prompt, doc, hook or tool names a removed command form"),
    "tools-not-scripts": ("writing", "a prompt calls the crew tools, never an ~/.agent/bin or crew-*.py script"),
    "unknown-tool": ("writing", "a prompt names only `crew_*` tools the verb table defines"),
    "harness-path": ("writing", "no prompt names an absolute or harness path (~/.cursor, ~/.claude, ~/.agent)"),
    "foreign-reference": ("writing", "a prompt links only its own references/; another skill is invoked by name"),
    "crew-file-read": ("writing", "no prompt tells an agent to read crew state by path; a tool returns it"),
    "no-incident-narration": ("writing", "no docstring, comment or prompt narrates history (used to, N of M measured)"),
    # lint_docs: the README's generated blocks and the release files
    "readme-commands-current": ("docs", "the README command table equals `crew-lint.py --commands`; rows described"),
    "readme-counts-current": ("docs", "the README counts of agents, personas, skills and commands match the tree"),
    "release-files": ("docs", "release, security, contributing and template files exist; VERSION = manifest"),
    # lint_style: the repo-specific writing standard for prompt files (Vale, .vale.ini, owns the generic prose rules)
    "duplicate-passages": ("style", "no 12-word passage shared by two prompt files outside the allow-list"),
    "single-contract-owner": ("style", "an owned contract phrase only in its owner file; the prompt-authoring load in one wording"),
    "glossary-terms": ("style", "one glossary in src/crew/AGENTS.md defining the core terms"),
    "vendor-tools-scoped": ("style", "Elastic-only ids only in an add-on or an (opt-in) section"),
    "undefined-placeholder": ("style", "a $PLACEHOLDER in an agent or skill is defined before use"),
    "one-closing-confirmation": ("style", "journal writes and draft imports only in closing confirmation or resolver"),
}


def files(root: Path) -> list[Path]:
    """Every in-scope document under `root`, deduplicated and sorted."""
    result: set[Path] = set()
    for pattern in PATTERNS:
        result.update(glob(root, pattern))
    return sorted(result)


@cache
def tracked_addons(root: Path) -> frozenset[str] | None:
    """The add-ons with a file git tracks under `root` (`git ls-files addons`); None when `root` is no git checkout.
    Cached for one `crew_lint.lint` call, which clears it first."""
    try:
        listed = run_git(root, ["ls-files", "--", ADDONS], check=False)
    except OSError:
        return None
    if listed.returncode != 0:
        return None
    return frozenset(line.split("/")[1] for line in listed.stdout.splitlines() if line.count("/") >= 2)  # noqa: PLR2004 - `addons/<name>/<file>`


def in_scope(root: Path, path: Path) -> bool:
    """False for a path inside an add-on git does not track; outside a git checkout every add-on is in scope."""
    top, name, *_ = (*path.relative_to(root).parts, "", "")
    tracked = tracked_addons(root) if top == ADDONS and name else None
    return tracked is None or name in tracked


def glob(root: Path, pattern: str) -> list[Path]:
    """The files under `root` matching `pattern`, less those in an untracked add-on (`in_scope`)."""
    return [path for path in root.glob(pattern) if path.is_file() and in_scope(root, path)]


def rel(root: Path, path: Path) -> str:
    return str(path.relative_to(root))


def bases(root: Path) -> list[Path]:
    """The checkout, then each tracked add-on directory in it (`in_scope`)."""
    return [root, *sorted(path for path in (root / ADDONS).glob("*") if path.is_dir() and in_scope(root, path))]


def sources(root: Path, pattern: str) -> list[Path]:
    """Each file matching `pattern` (core's layout) in the checkout and in every add-on, core's first."""
    return [path for base in bases(root) for path in sorted(base.glob(pattern)) if path.is_file()]


def core_name(name: str) -> str:
    """A checkout-relative path without its `addons/<name>/` prefix, so a check keyed on `skills/` or `agents/`
    covers an add-on's files too."""
    parts = name.split("/")
    return "/".join(parts[2:]) if parts[0] == ADDONS and len(parts) > 2 else name  # noqa: PLR2004 - `addons`, `<name>`


def is_template(name: str) -> bool:
    """A repository-relative path `TEMPLATES` selects."""
    return fnmatchcase(name, TEMPLATES)


def line_no(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def rule_table() -> list[str]:
    """One `rule  family  summary` line per registered rule, sorted by family then rule."""
    rows = sorted(RULES.items(), key=lambda item: (item[1][0], item[0]))
    width = max(len(name) for name in RULES)
    return [f"{name:<{width}}  {family:<10}  {summary}" for name, (family, summary) in rows]
