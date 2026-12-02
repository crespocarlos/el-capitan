#!/usr/bin/env python3
"""crew-lint's rules, each made to fire on a seeded violation and stay quiet on its fix.

That the real tree reports nothing is CI's own `crew-lint.py --budget` step. One temp copy of `src/crew` carries every seeded Python and
removed-form violation at once, each in its own file, and must report each rule at its path; small
fixture roots hold one agent, rule, catalog or handoff shape each. Every reported rule is registered
and `--list-rules` prints them all. Lint runs in this process. Generic Python style is Ruff's.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from cli_runner import run as cli

from crew.scripts import crew_lint as LINT
from crew.scripts.maintenance import lint_prompts as LINT_PROMPTS
from crew.scripts.maintenance.lint_capabilities import write_capabilities
from crew.scripts.maintenance.lint_prompts import MCP_PLACEHOLDER, PROBE_AGENT_TOOLS, READONLY_AGENT_TOOLS
from crew.scripts.maintenance.lint_references import NEXT_STEPS, lint_handoff, lint_next_steps
from crew.scripts.maintenance.lint_writing import lint_local_state_tracked

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "src" / "crew"
LINT_PATH = TOOLS / "scripts" / "crew_lint.py"

# (case, rule, file under src/crew, text appended to it: a new file starts empty)
SEEDED = (
    ("git-argv", "direct-git", "core/task/task_seeded_git.py", 'ARGV = ["git", "status"]\n'),
    ("long-module", "module-size", "core/task/task_seeded_long.py", "X = 1\n" * 601),
    ("long-dashboard-module", "module-size", "../../tui/src/crew_tui/seeded_long.py", "X = 1\n" * 601),
    ("cwd-read", "no-cwd-git", "core/task/task_seeded_cwd.py", "from pathlib import Path\n\nHERE = Path.cwd()\n"),
    ("getcwd", "no-cwd-git", "core/memory/memory_seeded_getcwd.py", "import os\n\nHERE = os.getcwd()\n"),
    ("getcwd-by-name", "no-cwd-git", "core/task/task_seeded_getcwd.py", "from os import getcwd\n\nHERE = getcwd()\n"),
    ("pathlib-path-cwd", "no-cwd-git", "core/task/task_seeded_pathlib.py", "import pathlib\n\nHERE = pathlib.Path.cwd()\n"),
    (
        "field-default-cwd",
        "no-cwd-git",
        "core/task/task_seeded_field.py",
        "from dataclasses import field\nfrom pathlib import Path\n\nHERE = field(default=Path.cwd())\n",
    ),
    ("cwd-in-a-cli-module", "no-cwd-git", "core/task/task_worktrees.py", "\n\ndef seeded() -> object:\n    return Path.cwd()\n"),
    ("second-atomic-write", "single-owner", "core/task/task_seeded_atomic.py", "def atomic_write() -> None:\n    pass\n"),
    ("systemexit-message", "no-systemexit-str", "core/task/task_seeded_exit.py", "raise SystemExit(f'bad: {1}')\n"),
    ("core-imports-tools", "package-direction", "core/task/task_seeded_import.py", "from crew.tools import crew_task\n"),
    ("lib-imports-task", "package-direction", "lib/seeded.py", "def later() -> None:\n    from crew.core.task.task_progress import read_text\n"),
    ("harness-imports-scripts", "package-direction", "harness/harness_seeded.py", "from crew.scripts.crew_lint import main\n"),
    (
        "core-imports-an-unlisted-harness-name",
        "package-direction",
        "core/review/review_seeded_harness.py",
        "from crew.harness.crew_hook import hooks_registered\n",
    ),
    ("core-imports-a-harness-module", "package-direction", "core/review/review_seeded_module.py", "import crew.harness.crew_hook\n"),
    ("core-imports-a-harness-module-by-name", "package-direction", "core/task/task_seeded_module.py", "from crew.harness import crew_hook\n"),
    ("core-imports-the-harness-package", "package-direction", "core/task/task_seeded_package.py", "import crew.harness\n"),
    ("core-imports-a-harness-name-relatively", "package-direction", "core/seeded_relative.py", "from ..harness.crew_hook import hooks_registered\n"),
    ("second-read-json", "single-owner", "core/review/review_seeded_json.py", "def read_json_object() -> None:\n    pass\n"),
    ("progress-append", "single-owner", "core/task/task_seeded_progress.py", "from pathlib import Path\n\nPath('t', 'PROGRESS.md').open('a').write('x')\n"),
    ("slug-regex", "single-owner", "core/task/task_seeded_slug.py", "import re\n\nSLUG = re.compile(r'[:/]([^/:]+)/([^/]+?)(?:\\.git)?$')\n"),
    ("fence-regex", "single-owner", "core/review/review_seeded_fence.py", "import re\n\nFENCE = re.compile(r'^```json\\n')\n"),
    ("removed-verify-form", "removed-command-form", "core/task/task_seeded_verify.py", "USAGE = 'crew-progress.py verify --repo .'\n"),
    ("removed-mark-flag", "removed-command-form", "TOOLS.md", '\nRun `crew-ls.py --mark-done "$TASK_DIR"`.\n'),
    ("removed-wrapped-form", "removed-command-form", "TOOLS.md", "\napplied by `crew-ls.py --reconcile\n--apply`.\n"),
    ("removed-flag-form", "removed-command-form", "TOOLS.md", "\nRun `crew-ls.py --apply out.json`.\n"),
    ("removed-form-in-eval-task", "removed-command-form", "../../evals/tasks.json", '{"d": "run `crew-ls.py --mark-done x`"}\n'),
    ("removed-form-in-workflow", "removed-command-form", "../../.github/workflows/seeded.yml", "run: crew-next.py --stages\n"),
    ("narrated-comment", "no-incident-narration", "core/task/task_seeded_story.py", "X = 1  # this used to crash\n"),
    ("measured-docstring", "no-incident-narration", "core/review/review_seeded_story.py", '"""A reader: measured over 9 runs, 3 of 9 failed."""\n'),
    ("prose-literal", "prose-in-code", "core/review/review_seeded_prose.py", f"INTRO = '{'Read the diff first. ' * 11}'\n"),
    ("prose-f-string", "prose-in-code", "core/task/task_seeded_prose.py", f"def intro(n: int) -> str:\n    return f'{'Answer {n} questions. ' * 12}'\n"),
    (
        "prose-dispatch-line",
        "prose-in-code",
        "core/review/review_seeded_dispatch.py",
        "def ask(path: str) -> str:\n    return f'Your package is {path}: read it in full.'\n",
    ),
    ("section-separator", "one-renderer", "core/review/review_seeded_rule.py", "def joined(a: str, b: str) -> str:\n    return a + '\\n---\\n' + b\n"),
    ("heading-with-body", "one-renderer", "core/task/task_seeded_heading.py", "def tasks(body: str) -> str:\n    return f'## Tasks\\n\\n{body}'\n"),
    ("heading-concatenated", "one-renderer", "tools/seeded_heading.py", "def tasks(body: str) -> str:\n    return '## ' + body\n"),
    (
        "heading-appended-to-joined-lines",
        "one-renderer",
        "core/review/review_seeded_lines.py",
        "def report(rows: list[str]) -> str:\n    lines = [*rows]\n    lines.append(f'#### Each lens, and {len(rows)}')\n    return '\\n'.join(lines)\n",
    ),
    (
        "heading-added-to-joined-lines",
        "one-renderer",
        "core/task/task_seeded_lines.py",
        "def report(rows: list[str]) -> str:\n    lines = [*rows]\n    lines += ['## Tasks']\n    return '\\n'.join(lines)\n",
    ),
    (
        "separator-listed-in-a-join",
        "one-renderer",
        "core/task/task_seeded_rule.py",
        "def joined(a: str, b: str) -> str:\n    return '\\n'.join([a, '---', b])\n",
    ),
    (
        "heading-in-a-paragraph-join",
        "one-renderer",
        "core/review/review_seeded_paragraphs.py",
        "def report(body: str) -> str:\n    return '\\n\\n'.join(['## Tasks', body])\n",
    ),
    (
        "separator-imported",
        "one-renderer",
        "core/review/review_seeded_import.py",
        "from crew.lib.markdown import RULE\n\n\ndef joined(a: str, b: str) -> str:\n    return a + RULE + b\n",
    ),
    ("sibling-run", "no-sibling-subprocess", "core/task/task_seeded_sibling.py", "import subprocess\n\nsubprocess.run(['python3', 'crew-ls.py'])\n"),
    (
        "sibling-path",
        "no-sibling-subprocess",
        "core/review/review_seeded_sibling.py",
        "import subprocess\nfrom pathlib import Path\n\nTOOL = Path(__file__).with_name('crew-pr-actions.py')\nsubprocess.run([TOOL, 'pr'])\n",
    ),
)
# (case, rule, file under src/crew, text appended to it): seeded beside SEEDED, and the rule must stay quiet there.
SEEDED_CLEAN = (
    (
        "heading-only-section",
        "one-renderer",
        "core/review/review_seeded_section.py",
        "from crew.lib.markdown import Section\n\nHEADING = '## Tasks'\n\n\ndef parts(body: str) -> list[Section]:\n"
        "    return [Section(HEADING, body), Section('### Coverage by layer', body)]\n",
    ),
    (
        "diff-prefix-tuple",
        "one-renderer",
        "core/review/review_seeded_prefix.py",
        "def changed(text: str) -> str:\n    return '\\n'.join(line for line in text.splitlines() if line[:3] not in ('+++', '---'))\n",
    ),
    ("the-renderer-itself", "one-renderer", "lib/markdown.py", "\n\ndef seeded(body: str) -> str:\n    return '\\n'.join(['## Tasks', body, '---'])\n"),
    (
        "core-imports-a-listed-harness-name",
        "package-direction",
        "core/review/review_seeded_seam.py",
        "def later() -> str:\n    from crew.harness.crew_hook import capture_stalled\n\n    return capture_stalled(0.0)\n",
    ),
    ("a-module-at-the-cap", "module-size", "core/task/task_seeded_cap.py", "X = 1\n" * 600),
)
CATALOG = {
    "schema_version": 2,
    "tools": [],
    "mcp_servers": {"sourcerer": ["sourcerer_code_search", "sourcerer_code_grep"]},
    "native_tools": ["Bash", "Edit", "Glob", "Grep", "Read", "Write"],
}
READONLY = f"readonly: true\ntools: Read, Grep, Glob{MCP_PLACEHOLDER}\n"


def agent(name: str, frontmatter: str, body: str = "Body.\n") -> tuple[str, str]:
    access = "" if "access:" in frontmatter else "access: readonly\n"
    return f"agents/{name}.md", f'---\nname: {name}\ndescription: "Fixture agent."\n{access}{frontmatter}---\n{body}'


def classed(name: str, tools: str | None, readonly: bool) -> tuple[str, str]:
    return agent(name, ("readonly: true\n" if readonly else "") + (f"tools: {tools}\n" if tools is not None else ""))


# (agent, its class's native list or None to inherit, readonly: true expected, a tool outside the class): the exact
# line passes; a missing placeholder, a dropped tool and an extra tool fail; an inheriting agent fails any line.
CLASSES = (
    ("lens-a", READONLY_AGENT_TOOLS, True, "Bash"),
    ("crew-pr-resolver", READONLY_AGENT_TOOLS, True, "Bash"),
    ("reviewer-probe", PROBE_AGENT_TOOLS, False, "Edit"),
    ("crew-builder", None, False, "Read"),
)
CLASS_FIXTURES = tuple(
    row
    for name, native, readonly, extra in CLASSES
    for row in (
        (
            (f"{name}: its exact line", dict([classed(name, ", ".join(native) + MCP_PLACEHOLDER, readonly)]), {}),
            (f"{name}: no placeholder", dict([classed(name, ", ".join(native), readonly)]), {"agents-inherit-tools": 1}),
            (f"{name}: a tool dropped", dict([classed(name, ", ".join(native[1:]) + MCP_PLACEHOLDER, readonly)]), {"agents-inherit-tools": 1}),
            (f"{name}: an extra tool", dict([classed(name, ", ".join((*native, extra)) + MCP_PLACEHOLDER, readonly)]), {"agents-inherit-tools": 1}),
        )
        if native
        else (
            (f"{name}: inherits with no line", dict([classed(name, None, readonly)]), {}),
            (f"{name}: any tools: line", dict([classed(name, extra, readonly)]), {"agents-inherit-tools": 1}),
        )
    )
)


def cataloged(entry: dict, launcher: bool = True) -> dict[str, str]:
    """A catalog of one entry, its module under `dir`, and its pyproject launcher unless `launcher` is False."""
    module = f"src/crew/{entry['dir']}/{entry['name'].replace('-', '_')}"
    target = f"crew.{entry['dir']}.{entry['name'][:-3].replace('-', '_')}:main"
    scripts = f'"{entry["name"]}" = "{target}"\n' if launcher else ""
    return {
        "src/crew/tools.json": json.dumps({**CATALOG, "tools": [entry]}),
        module: "def main() -> int:\n    return 0\n",
        "pyproject.toml": f'[project]\nname = "x"\n\n[project.scripts]\n{scripts}',
    }


SKILL = "skills/{}/SKILL.md"
VERB_FILE = "src/crew/tools/crew_tool.py"


def verbs(*names: str) -> str:
    """A `VERBS` table of `crew_tool.py` holding `names`."""
    return "VERBS = {\n" + "".join(f'    "{name}": ("crew.x:y", 1),\n' for name in names) + "}\n"


RULE, RULE_HEAD = "rules/fixture.mdc", '---\ndescription: "Fixture rule"\nalwaysApply: false\n---\n'
ON_HEAD = RULE_HEAD.replace("false", "true")
PASSAGE = "The reviewer reads every changed file once and records the anchor it used for each finding.\n"
# (case, files, {rule: findings expected}): a rule absent from the map must not fire at all.
FIXTURES = (
    (
        "a wrong native id",
        dict([agent("lens-a", f"readonly: true\ntools: Read, Grap, Glob{MCP_PLACEHOLDER}\n")]),
        {"agents-inherit-tools": 1, "tool-id-unknown": 1},
    ),
    ("an access class no adapter maps", dict([agent("lens-a", f"access: everything\n{READONLY}")]), {"agent-access": 1}),
    ("a deny list beside the allowlist", dict([agent("lens-a", READONLY + "disallowedTools: Write\n")]), {"agents-inherit-tools": 1}),
    (
        "a named MCP id in a tools: line",
        dict([agent("lens-a", "readonly: true\ntools: Read, mcp__elastic-docs__search_docs\n")]),
        {"mcp-tool-unknown": 1, "agents-inherit-tools": 1},
    ),
    ("an undeclared tool on a declared server", dict([agent("lens-a", READONLY, "Use mcp__sourcerer__bogus.\n")]), {"mcp-tool-unknown": 1}),
    ("a declared MCP id in agent prose", dict([agent("lens-a", READONLY, "Use mcp__sourcerer__sourcerer_code_search.\n")]), {}),
    (
        "the project CLAUDE.md imports an always-on rule, with a trailing space; another import is not one",
        {RULE: ON_HEAD, ".claude/CLAUDE.md": "# Rules\n\n@~/.claude/el-capitan/fixture.md \n@~/.claude/el-capitan/other.md\n"},
        {"project-rule-import": 1},
    ),
    ("the root CLAUDE.md imports an always-on rule", {RULE: ON_HEAD, "CLAUDE.md": "@~/.claude/el-capitan/fixture.md\n"}, {"project-rule-import": 1}),
    ("the project CLAUDE.md imports a scoped rule", {RULE: RULE_HEAD, ".claude/CLAUDE.md": "@~/.claude/el-capitan/fixture.md\n"}, {}),
    (
        "an unknown MCP id in rule prose",
        {"rules/fixture.mdc": '---\ndescription: "Fixture rule"\nalwaysApply: false\n---\nUse mcp__retired-server__old_tool.\n'},
        {"mcp-tool-unknown": 1},
    ),
    ("a malformed mcp_servers catalog", {"src/crew/tools.json": json.dumps({**CATALOG, "mcp_servers": "sourcerer"})}, {"invalid-tool-catalog": 1}),
    (
        "a catalog with no native_tools list",
        {"src/crew/tools.json": json.dumps({k: v for k, v in CATALOG.items() if k != "native_tools"})},
        {"invalid-tool-catalog": 1},
    ),
    ("a read-only agent without the flag", dict([agent("lens-a", READONLY.replace("readonly: true\n", ""))]), {"missing-readonly": 1}),
    ("readonly: false is not a declaration", dict([agent("lens-a", READONLY.replace("true", "false"))]), {"missing-readonly": 1}),
    (
        "the resolver analysis must declare readonly",
        dict([classed("crew-pr-resolver", ", ".join(READONLY_AGENT_TOOLS) + MCP_PLACEHOLDER, False)]),
        {"missing-readonly": 1},
    ),
    ("a worker that declares readonly", dict([agent("crew-builder", "readonly: true\n")]), {"unexpected-readonly": 1}),
    ("the builder inherits", dict([agent("crew-builder", "")]), {}),
    ("a read-only agent with no tools: line inherits everything", dict([agent("lens-open", "readonly: true\n")]), {"agents-inherit-tools": 1}),
    # 2026-11-30: a `tools: Read, Grep, Glob` line on crew-builder left every builder without Bash, Edit or crew-ops.
    (
        "a worker with a tools: line",
        dict([agent("crew-builder", "access: worker\ntools: Read, Grep, Glob\n")]),
        {"worker-tools-line": 1, "agents-inherit-tools": 1},
    ),
    # An agent preloads the skills its text names; a command skill it names (its dispatcher) is exempt.
    (
        "an agent naming skills: unloaded, preloaded and a command",
        {
            SKILL.format("probe"): '---\nname: probe\ndescription: "Use when probing."\n---\n',
            SKILL.format("lookup"): '---\nname: lookup\ndescription: "Use when looking up."\n---\n',
            SKILL.format("crew-a"): "---\nname: crew-a\ndescription: \"Only when the message starts with 'crew a': run it.\"\n---\n",
            **dict([agent("lens-a", READONLY + "skills:\n  - lookup\n", "Follow the `probe` skill, the `lookup` skill and the `crew-a` skill.\n")]),
        },
        {"agent-skill-not-preloaded": 1},
    ),
    # Wiring (no capability map in a fixture, so each is also stale): lens-b reaches crew_mem_recall through its
    # preload, lens-a reaches nothing; crew_task_stats is named nowhere; `lonely` is loaded by nothing.
    (
        "crew tools and skills nothing reaches",
        {
            VERB_FILE: verbs("mem-recall", "task-stats"),
            SKILL.format("lookup"): '---\nname: lookup\ndescription: "Use when."\n---\nCall `crew_mem_recall`.\n',
            SKILL.format("lonely"): '---\nname: lonely\ndescription: "Use when alone."\n---\n',
            **dict([agent("lens-a", READONLY), agent("lens-b", READONLY + "skills:\n  - lookup\n")]),
        },
        {"orphan-tool": 1, "orphan-skill": 1, "capabilities-current": 1, "uncataloged-tool": 1, "readonly-agent-crew-tool": 1},
    ),
    (
        "a gh read a crew verb answers, and one allowed with its reason",
        {
            VERB_FILE: verbs("mem-recall"),
            **dict(
                [
                    agent(
                        "lens-a",
                        READONLY,
                        "Use `crew_mem_recall`. Run `gh pr view 5`.\n<!-- crew-lint: allow-shell-read: no verb fits -->\nRun `gh issue view 3`.\n",
                    )
                ]
            ),
        },
        {"shell-read-has-tool": 1, "capabilities-current": 1, "uncataloged-tool": 1, "readonly-agent-crew-tool": 1},
    ),
    *CLASS_FIXTURES,
    # A persona's turn limit leaves two turns past its tool budget, which its text states once.
    (
        "a persona budget with room for the reply",
        dict([agent("reviewer-adversarial", READONLY + "maxTurns: 12\ntool_budget: 10\n", "Stop calling tools at 10 and write the review.\n")]),
        {},
    ),
    (
        "a persona budget that leaves the reply one turn",
        dict([agent("reviewer-adversarial", READONLY + "maxTurns: 11\ntool_budget: 10\n", "Stop calling tools at 10 and write the review.\n")]),
        {"persona-turn-budget": 1},
    ),
    ("a persona with no tool_budget", dict([agent("specwriter-scope", READONLY + "maxTurns: 10\n")]), {"persona-turn-budget": 1}),
    ("a new persona with no tool_budget", dict([agent("reviewer-security", READONLY + "maxTurns: 10\n")]), {"persona-turn-budget": 1}),
    ("an exempt explorer needs none", dict([agent("reviewer-explorer", READONLY + "maxTurns: 16\n")]), {}),
    (
        "a budget the text does not state",
        dict([agent("reviewer-code-quality", READONLY + "maxTurns: 10\ntool_budget: 8\n", "Stop calling tools at 6 and write the review.\n")]),
        {"persona-turn-budget": 1},
    ),
    (
        "a broken frontmatter is its own finding, not a missing flag",
        {"agents/reviewer-broken.md": '---\nname: reviewer-broken\ndescription: "Fixture agent."\nBody.\n'},
        {"invalid-agent-frontmatter": 1},
    ),
    (
        "an unprefixed command",
        {
            "src/crew/tools/task-progress.py": "#!/usr/bin/env python3\n",
            "src/crew/tools.json": json.dumps({**CATALOG, "tools": [{"name": "task-progress.py", "dir": "tools"}]}),
        },
        {"command-name": 1, "cataloged-tool-unavailable": 1},
    ),
    (
        "a retired catalog field",
        {"src/crew/tools.json": json.dumps({**CATALOG, "tools": [{"name": "crew-old.py", "dir": "tools", "kind": "command"}]})},
        {"invalid-tool-catalog": 1, "cataloged-tool-unavailable": 1},
    ),
    ("a cataloged command with its module and launcher", cataloged({"name": "crew-x.py", "dir": "tools"}), {}),
    ("an entry point the catalog does not list", {"src/crew/tools/crew_x.py": "def main() -> int:\n    return 0\n"}, {"uncataloged-tool": 1}),
    ("a command filed under lib", cataloged({"name": "crew-x.py", "dir": "lib"}), {"invalid-tool-catalog": 1}),
    ("a command with no pyproject launcher", cataloged({"name": "crew-x.py", "dir": "tools"}, launcher=False), {"cataloged-tool-unavailable": 1}),
    ("a non-string agent_shell", cataloged({"name": "crew-x.py", "dir": "tools", "agent_shell": 1}), {"invalid-tool-catalog": 1}),
    (
        "removed forms in the settings, the hook contract and three removed paths",
        {
            ".claude/settings.json": '{"hooks": {"SessionEnd": [{"command": "bash ~/.claude/hooks/session-event.sh end"}]}}\n',
            "hooks/contract.json": '{"rules": [{"name": "x", "run": "crew-prune.py --tasks-dir x", "timeout": 10}]}\n',
            "src/crew/TOOLS.md": "Run `bash hooks/fixtures/run.sh` and `python3 evals/tools/test_hooks_contract.py`.\n",
        },
        {"removed-command-form": 4},
    ),
    (
        "a harness's payload key outside src/crew/harness; inside it is the adapter's",
        {"src/crew/task/task_x.py": 'CURSOR = "cursor_version"\n', "src/crew/harness/cursor.py": 'CURSOR = "cursor_version"\n'},
        {"harness-knowledge": 1},
    ),
    ("a removed flag after another command is not the command's", {"src/crew/TOOLS.md": "Run crew-ls.py and git log --apply 1d.\n"}, {}),
    (
        "narration in a prompt; a participle 'used to' is not",
        {RULE: RULE_HEAD + "This used to crash. The token used to sign requests lives in the vault.\n"},
        {"no-incident-narration": 1},
    ),
    (
        "a nested fence closes only at its own length",
        {RULE: RULE_HEAD + "````\n```lang\nThis used to crash.\n````\n\nThis used to crash.\n"},
        {"no-incident-narration": 1},
    ),
    (
        "a four-backtick code span opens no fence",
        {RULE: RULE_HEAD + "```` ```suggestion ```` is a block.\n\nThis used to crash.\n\n```bash\nx=1\n```\n"},
        {"no-incident-narration": 1},
    ),
    (
        "a 12-word passage in two prompt files; the spec templates share by design",
        {
            SKILL.format("a"): PASSAGE,
            SKILL.format("b"): PASSAGE,
            "skills/spec-writing/references/spec-template.md": PASSAGE,
            "skills/spec-writing/references/bug-spec-template.md": PASSAGE,
        },
        {"duplicate-passages": 5},
    ),
    (
        "a glossary missing a term",
        {"src/crew/AGENTS.md": "## Glossary\n\n| Term | Meaning |\n| --- | --- |\n" + "".join(f"| {term} | x |\n" for term in ("persona", "worker", "gate"))},
        {"glossary-terms": 1},
    ),
    (
        "Elastic ids outside the opt-in heading and any add-on; 5601 only as a port",
        {
            SKILL.format("a"): "Check the ES|QL query. PR #5601 at foo.ts:5601; serve on localhost:5601.\n\n## Docs (opt-in: Elastic)\n\n"
            "Check the ES|QL query.\n\n## Next\n\nUse @kbn/i18n.\n",
            "addons/owner/" + SKILL.format("crew-e2e"): "Deploy Kibana on 5601.\n",
            "addons/other/" + SKILL.format("b"): "Deploy Kibana.\n",
        },
        {"vendor-tools-scoped": 3},
    ),
    (
        "a core agent preloading an add-on's skill, which an add-on agent may; an add-on replacing core's personal.mdc",
        {
            **dict([agent("lens-a", READONLY + "skills:\n  - extra\n")]),
            "addons/x/" + SKILL.format("extra"): '---\nname: extra\ndescription: "X."\n---\n',
            "addons/x/" + agent("lens-b", READONLY + "skills:\n  - extra\n")[0]: agent("lens-b", READONLY + "skills:\n  - extra\n")[1],
            "addons/x/rules/personal.mdc": '---\ndescription: "Mine"\nalwaysApply: true\n---\n',
        },
        {"agent-preload-not-core": 1, "addon-protected-rule": 1},
    ),
    (
        "a placeholder used before it is defined",
        {
            SKILL.format("a"): "Inputs: `$QUX` is the task, `${QUUX}` the review.\n\nRun `x $FOO $QUX $QUUX`.\n\n`BAR` is the input: `x $BAR`.\n\n"
            '```bash\nBAZ=1\nx "$BAZ" "$HOME"\nTASK_DIR=$(x)\nx "$TASK_DIR"\n```\n'
        },
        {"undefined-placeholder": 1},
    ),
    (
        "a prompt that runs a script, names an undefined tool, a harness path, another skill's reference and task state",
        {
            SKILL.format("a"): "Run `~/.agent/bin/crew-task.py ship`, then `crew_task_ship`, not `crew_gone`. See [x](../b/references/x.md) "
            "and `~/.cursor/skills/b/SKILL.md`.\n\nThen read `adversarial.out.md`.\n",
            "src/crew/tools/crew_tool.py": '    "task-ship": ("crew.core.task.api:task_ship", "ops"),\n',
        },
        {
            "tools-not-scripts": 2,
            "unknown-tool": 1,
            "harness-path": 2,
            "foreign-reference": 1,
            "crew-file-read": 1,
            "uncataloged-tool": 1,
            "orphan-skill": 1,
            "capabilities-current": 1,
        },
    ),
    (
        "a journal write or draft import outside the closing confirmation, the resolver and the memory commands",
        {
            SKILL.format("a"): "Then save a journal entry: `crew_mem_journal(title=x)`.\n",
            "hooks/stop.sh": 'crew_mem_inbox(action="import")\n',
            "skills/crew-open-pr/references/closing-confirmation.md": "Call `crew_mem_journal`.\n",
            "skills/crew-resolve/references/acting-on-threads.md": "Call `crew_mem_journal`.\n",
            SKILL.format("crew-log"): 'Call `crew_mem_inbox(action="import", files=[x])`.\n',
        },
        {"one-closing-confirmation": 2},
    ),
    (
        "a workflow skill whose trigger trails its description, and two that lead with it",
        {
            SKILL.format("a"): "---\nname: a\ndescription: \"Commit it. Trigger: 'crew a'.\"\n---\n",
            SKILL.format("b"): "---\nname: b\ndescription: \"Only when the message starts with 'crew b': commit it.\"\n---\n",
            SKILL.format("c"): "---\nname: c\ndescription: \"Use when asked: read it. Alias: 'crew c'.\"\n---\n",
        },
        {"skill-trigger-first": 1},
    ),
    (
        "a skill_paths pattern that does not compile, in core and in an add-on, and one that does",
        {
            SKILL.format("a"): "---\nname: a\ndescription: \"A.\"\nskill_paths: '\\.tsx?$'\n---\n",
            SKILL.format("b"): "---\nname: b\ndescription: \"B.\"\nskill_paths: '(\\.tsx'\n---\n",
            "addons/x/" + SKILL.format("c"): "---\nname: c\ndescription: \"C.\"\nskill_paths: '[a-'\n---\n",
        },
        {"skill-paths-regex": 2},
    ),
    # A loop that reads a subprocess pipe leaves on its read variable's end of file, or spins once the pipe closes.
    (
        "a pipe read loop with no exit, and a readline loop",
        {
            "evals/tools/test_loop.py": "import os\nwhile True:\n    chunk = os.read(child.stdout.fileno(), 9)\n    drawn += chunk\n"
            "while 'ready' not in line:\n    line = proc.stdout.readline()\n"
        },
        {"pipe-read-eof": 2},
    ),
    (
        "a pipe read loop that leaves on another name",
        {"tui/src/crew_tui/loop.py": "import os\nwhile True:\n    chunk = os.read(child.stdout.fileno(), 9)\n    if not ready:\n        break\n"},
        {"pipe-read-eof": 1},
    ),
    (
        "pipe read loops that stop at end of file, and a loop that reads no pipe",
        {
            "evals/tools/test_loop.py": "import os\nwhile n < 2:\n    chunk = os.read(child.stdout.fileno(), 9)\n    if not chunk:\n"
            "        break\nwhile True:\n    line = proc.stderr.readline()\n    if line == '':\n        return\nwhile x:\n    x = f.read()\n"
        },
        {},
    ),
)
FIXTURE_RULES = {
    "mcp-tool-unknown",
    "tool-id-unknown",
    "missing-readonly",
    "unexpected-readonly",
    "persona-turn-budget",
    "pipe-read-eof",
    "agents-inherit-tools",
    "invalid-agent-frontmatter",
    "invalid-tool-catalog",
    "command-name",
    "removed-command-form",
    "uncataloged-tool",
    "cataloged-tool-unavailable",
    "no-incident-narration",
    "duplicate-passages",
    "single-contract-owner",
    "glossary-terms",
    "vendor-tools-scoped",
    "undefined-placeholder",
    "one-closing-confirmation",
    "skill-trigger-first",
    "project-rule-import",
    "agent-skill-not-preloaded",
    "worker-tools-line",
    "agent-no-crew-tool",
    "orphan-tool",
    "orphan-skill",
    "shell-read-has-tool",
    "capabilities-current",
    "agent-preload-not-core",
    "addon-protected-rule",
    "skill-paths-regex",
    "readonly-agent-crew-tool",
}
PRINTED = "> Next: <the `next` of `crew_next_step(root)`>"
NEXT = f"Prose.\n\n{PRINTED}\n"
# (case, files, the handoff rule that must fire, or None for none at all)
HANDOFFS = (
    ("a conforming trailer", {SKILL.format("crew-commit"): NEXT}, None),
    ("a stage tool's next", {SKILL.format("crew-open-pr"): "Prose.\n\n> Next: <the `next` of `crew_task_ship`>\n"}, None),
    ("two trailers", {SKILL.format("crew-commit"): f"{PRINTED}\n\nMore.\n\n{PRINTED}\n"}, "handoff-multiple-trailers"),
    ("a trailer that is not last", {SKILL.format("crew-commit"): f"{PRINTED}\n\n## Later\n\nMore prose.\n"}, "handoff-trailer-not-last"),
    (
        "a bare Next: in a trailerless file",
        {"agents/reviewer-adversarial.md": "## Method\n\n1. Read.\n2. Next: check the error paths.\n"},
        "handoff-stray-next",
    ),
    ("a step of its own", {SKILL.format("crew-commit"): "Prose.\n\n> Next: ask the user what they think.\n"}, "handoff-no-tool"),
    (
        "trailerless files and a backticked mention",
        {
            SKILL.format("crew-log"): "Print `crew_next_step`'s `next` as the `> Next:` line.\n",
            "agents/reviewer-architecture.md": "## Method\n\nJudge the boundaries.\n",
        },
        None,
    ),
    ("an indented second handoff", {SKILL.format("crew-implement"): f"3. Tell the user:\n   {PRINTED}\n\n" + NEXT}, "handoff-multiple-trailers"),
    ("a stray Next: beside a trailer", {SKILL.format("crew-log"): "Print: Next: the step.\n\n" + NEXT}, "handoff-stray-next"),
) + tuple(
    (f"a hard-coded step in {path}", {path: text}, "handoff-hard-coded")
    for path, text in (
        (SKILL.format("crew-commit"), "Prose.\n\n> Next: run `crew review` to continue.\n"),
        (SKILL.format("crew-open-pr"), "Prose.\n\n> Next: `crew resolve PR` when comments arrive.\n"),
        ("skills/crew-x/references/detail.md", "- If PASS: print `> Next: run \\`crew review\\` to continue.`\n"),
        (SKILL.format("crew-log"), "Print this:\n\n```text\n> Next: run `crew commit` to continue.\n```\n"),
    )
)


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def registered() -> set[str]:
    listing = cli(LINT_PATH, "--list-rules")
    rules = {line.split()[0] for line in listing.stdout.splitlines() if line.strip()}
    check(
        "--list-rules exits 0 and lists every seeded and fixture rule",
        listing.returncode == 0 and {rule for _, rule, _, _ in SEEDED} | FIXTURE_RULES <= rules,
        listing.stdout,
    )
    return rules


def test_seeded_violations_are_reported_at_their_files(tmp: Path, registered: set[str]) -> None:
    """Every seed in one copy of the tool tree: each must be reported by its rule, at its file."""
    root = tmp / "seeded"
    shutil.copytree(TOOLS, root / "src" / "crew", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TOOLS.parents[1] / "pyproject.toml", root)
    (root / "rules").mkdir()
    expected = collections.Counter()
    for _, rule, target, text in SEEDED + SEEDED_CLEAN:
        path = (root / "src" / "crew" / target).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text() if path.exists() else "") + text)
        expected[(rule, path.relative_to(root.resolve()).as_posix())] += 1
    found = LINT.lint(root.resolve(), False)
    for case, rule, target, _ in SEEDED_CLEAN:
        rel = (root / "src" / "crew" / target).resolve().relative_to(root.resolve()).as_posix()
        check(f"seeded {case} stays quiet for {rule}", not [item for item in found if item[2] == rule and item[0] == rel])
    for case, rule, target, _ in SEEDED:
        rel = (root / "src" / "crew" / target).resolve().relative_to(root.resolve()).as_posix()
        at = [item for item in found if item[2] == rule and (item[0] == rel or rel in item[3])]
        check(f"seeded {case} reports {rule} at its file", len(at) >= expected[(rule, rel)], [item for item in found if item[2] == rule])
    unknown = {item[2] for item in found} - registered
    check("every reported rule is registered", not unknown, unknown)


@pytest.mark.parametrize("case,files,expected", FIXTURES, ids=[case for case, _, _ in FIXTURES])
def test_fixture(case: str, files: dict[str, str], expected: dict[str, int], tmp: Path) -> None:
    root = write(tmp, {"src/crew/tools.json": json.dumps(CATALOG), **files})
    (root / "rules").mkdir(exist_ok=True)
    counts = collections.Counter(rule for _, _, rule, _ in LINT.lint(root, False))
    assert {rule: counts[rule] for rule in FIXTURE_RULES} == {rule: expected.get(rule, 0) for rule in FIXTURE_RULES}, dict(counts)


def test_readonly_agent_crew_tool_rule_follows_preloaded_skills_and_exempts_builder(tmp: Path) -> None:
    root = write(
        tmp,
        {
            VERB_FILE: verbs("mem-recall"),
            SKILL.format(
                "lookup"
            ): '---\nname: lookup\ndescription: "Use when looking up."\n---\nRead [the detail](references/detail.md) and [it again](references/detail.md).\n',
            "skills/lookup/references/detail.md": "Call `crew_mem_recall`. See [the loop](loop.md).\n",
            "skills/lookup/references/loop.md": "See [the detail](detail.md).\n",
            **dict([agent("lens-a", READONLY + "skills:\n  - lookup\n")]),
            **dict([agent("crew-builder", "", "Call `crew_mem_recall`.\n")]),
            **dict([agent("lens-b", READONLY, "Call `crew_mem_recall`.\n")]),
            **dict([agent("lens-c", READONLY, "A `crew_helper_word` is no catalogued tool.\n")]),
        },
    )
    findings = LINT_PROMPTS.lint_readonly_agent_crew_tools(root)
    assert sorted((path, rule) for path, _line, rule, _message in findings) == sorted(
        [("skills/lookup/references/detail.md", "readonly-agent-crew-tool"), ("agents/lens-b.md", "readonly-agent-crew-tool")]
    )


def test_readonly_agent_crew_tool_names_the_agents_sharing_a_reference_once(tmp: Path) -> None:
    root = write(
        tmp,
        {
            VERB_FILE: verbs("mem-recall"),
            SKILL.format("lookup"): '---\nname: lookup\ndescription: "Use when looking up."\n---\nSee [it](references/detail.md).\n',
            "skills/lookup/references/detail.md": "Call `crew_mem_recall`.\n",
            **dict([agent("lens-a", READONLY + "skills:\n  - lookup\n")]),
            **dict([agent("lens-b", READONLY + "skills:\n  - lookup\n")]),
        },
    )
    findings = LINT_PROMPTS.lint_readonly_agent_crew_tools(root)
    assert len(findings) == 1 and "lens-a, lens-b" in findings[0][3]


def test_an_addon_skill_is_routed_by_its_description_trigger(tmp: Path) -> None:
    """An add-on skill with no routing row and no loader is no orphan, and the `crew` command its description triggers
    is routed wherever a prompt names it; a core skill with neither, naming an unknown command, is flagged for both."""
    addon = "addons/x/" + SKILL.format("demo")
    root = write(
        tmp,
        {
            "src/crew/tools.json": json.dumps(CATALOG),
            VERB_FILE: verbs(),
            SKILL.format("crew"): "| Trigger | Crew member |\n|---|---|\n",
            addon: "---\nname: demo\ndescription: \"Only when the message starts with 'crew demo': run it.\"\n---\n\nRun `crew demo`.\n",
            SKILL.format("a"): "Run `crew demo`, then `crew gone`.\n",
        },
    )
    (root / "rules").mkdir(exist_ok=True)
    found = sorted((path, rule) for path, _, rule, _ in LINT.lint(root, False) if rule in ("orphan-skill", "unrouted-command") and path != SKILL.format("crew"))
    assert found == [(SKILL.format("a"), "orphan-skill"), (SKILL.format("a"), "unrouted-command")], found


def test_an_untracked_addon_in_a_git_checkout_is_out_of_scope_until_tracked(tmp: Path) -> None:
    """A local add-on git does not track changes no finding (and so no tracked output); once added, lint covers it."""
    root = write(tmp, {"src/crew/tools.json": json.dumps(CATALOG), "addons/local/" + SKILL.format("mine"): "This used to crash.\n"})
    (root / "rules").mkdir(exist_ok=True)
    git_repo(root, "init", "-q")
    git_repo(root, "add", "src")
    assert not [item for item in LINT.lint(root, False) if item[0].startswith("addons/")]
    git_repo(root, "add", "addons")  # the next lint() call reads the tracked add-ons afresh
    assert [item[2] for item in LINT.lint(root, False) if item[0].startswith("addons/local/")].count("no-incident-narration") == 1


def test_the_written_capability_map_is_current(tmp: Path) -> None:
    root = write(
        tmp, {"src/crew/tools.json": json.dumps(CATALOG), VERB_FILE: verbs("mem-recall"), **dict([agent("lens-a", READONLY, "Use `crew_mem_recall`.\n")])}
    )
    write_capabilities(root)
    assert "| `lens-a` | none | crew_mem_recall |" in (root / "docs" / "capabilities.md").read_text()
    assert not [item for item in LINT.lint(root, False) if item[2] == "capabilities-current"]


def test_contract_phrases_are_flagged_outside_their_owners(tmp: Path) -> None:
    """One non-owner line per owned phrase and per off-canonical prompt-authoring load; the narrow and canonical forms pass."""
    lines = (
        "Resume it with `deliver now`.",
        "It is resumed once.",
        "An empty list is a valid outcome.",
        "Zero findings is fine.",
        "Each finding names inputs → wrong outcome.",
        "Rate confidence on a 1-5 scale.",
        "Return at most 5 findings.",
        "Import by name, never the whole inbox.",
        "Use the `prompt-authoring` skill for prompts.",
        "Read the `prompt-authoring` skill before editing one.",
        "Any valid outcome works; read the whole inbox.",
        "Load the",
        "`prompt-authoring` skill before writing or editing a prompt file.",
    )
    root = write(
        tmp,
        {
            "src/crew/tools.json": json.dumps(CATALOG),
            SKILL.format("a"): "\n".join(lines) + "\n",
            SKILL.format("crew-dispatch"): "Continue it with `deliver now`.\n",
            "agents/references/critic-contract.md": "Zero findings is a valid outcome.\n",
        },
    )
    (root / "rules").mkdir(exist_ok=True)
    found = [item for item in LINT.lint(root, False) if item[2] == "single-contract-owner"]
    assert sorted((path, line) for path, line, _, _ in found) == [(SKILL.format("a"), line) for line in range(1, 11)], found
    assert any("reviewer-contract.md or agents/references/critic-contract.md" in message for _, line, _, message in found if line == 4), found


@pytest.mark.parametrize("case,files,rule", HANDOFFS, ids=[case for case, _, _ in HANDOFFS])
def test_handoff(case: str, files: dict[str, str], rule: str | None, tmp: Path) -> None:
    rules = [found[2] for found in lint_handoff(write(tmp, files))]
    assert rule in rules if rule else rules == [], rules


def test_a_stage_key_with_no_rule_is_a_gap(tmp: Path) -> None:
    """crew-lint fails a key a stage tool can emit when the table has no rule for it."""
    table = json.loads((ROOT / NEXT_STEPS).read_text())
    del table["rules"]["respond.push.none"]
    write(tmp, {NEXT_STEPS: json.dumps(table)})
    assert [(rule, message) for _, _, rule, message in lint_next_steps(tmp)] == [("next-step-gap", "no next step defined for respond.push.none: add its rule")]
    assert lint_next_steps(ROOT) == []


@pytest.mark.parametrize(
    ("arrow", "flagged"),
    [
        ('a -->|"build.review.pass"| b', False),
        ('a -->|"Gate 2"| b', False),
        ('a -.-|"recall"| b', False),
        ('a -->|"auto"| b', True),
        ("a --> b", True),
        ('a -.->|"build.review.gone"| b', True),
    ],
)
def test_a_diagram_arrow_names_a_rule_key_or_a_gate(tmp: Path, arrow: str, flagged: bool) -> None:
    """The architecture diagram and `next-steps.json` cannot drift: an arrow names a rule key or a gate; a link with no
    arrowhead (memory recall) is no step."""
    write(tmp, {NEXT_STEPS: (ROOT / NEXT_STEPS).read_text(), "docs/architecture.md": f"# A\n\n```mermaid\nflowchart TB\n    {arrow}\n```\n"})
    assert [(path, line, rule) for path, line, rule, _ in lint_next_steps(tmp)] == ([("docs/architecture.md", 5, "diagram-label")] if flagged else [])


def test_findings_are_located(tmp: Path) -> None:
    located = lint_handoff(write(tmp / "located", {SKILL.format("crew-commit"): "Prose.\n\n> Next: run `crew frobnicate` to continue.\n"}))
    write(tmp / "fixture-0", {"src/crew/tools.json": json.dumps(CATALOG), **dict([agent("lens-a", "tools: Read\n")])})
    (tmp / "fixture-0" / "rules").mkdir()
    printed = cli(LINT_PATH, "--root", str(tmp / "fixture-0"))
    check(
        "the text report prints `path:line: rule: message` and exits 1",
        printed.returncode == 1 and "agents/lens-a.md:1: missing-readonly: " in printed.stdout,
        printed.stdout,
    )
    check(
        "a hard-coded trailer is reported at its file and line",
        [(p, line, rule) for p, line, rule, _ in located]
        == [(SKILL.format("crew-commit"), 3, "handoff-no-tool"), (SKILL.format("crew-commit"), 3, "handoff-hard-coded")],
        located,
    )


def test_tracked_state(tmp: Path) -> None:
    """Anything tracked under `.agent/` is reported; the tool tree is not."""
    scratch = write(tmp / "state", {"src/crew/keep.py": "x\n", ".agent/tasks/abc/SPEC.md": "leaked\n", ".agent/reviews/note.md": "leaked\n"})
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.invalid"}
    subprocess.run(["git", "init", "-q", str(scratch)], check=True, env=env)
    subprocess.run(["git", "-C", str(scratch), "add", "-f", ".agent"], check=True, env=env)
    found = sorted(path for path, _, kind, _ in lint_local_state_tracked(scratch) if kind == "tracked-local-state")
    check(
        "tracked task and review state is reported, the tool tree is not", [p.split(".agent/")[-1].split("/")[0] for p in found] == ["reviews", "tasks"], found
    )
    subprocess.run(["git", "-C", str(scratch), "rm", "-r", "--cached", "-q", ".agent/tasks", ".agent/reviews"], check=True, env=env)
    check("untracked state passes", lint_local_state_tracked(scratch) == [])


def command_entry(name: str, **extra: object) -> dict:
    return {"name": name, "dir": "scripts", **extra}


DOCS_ROUTER = (
    "# Router\n\n| Trigger | Crew member |\n|---|---|\n| `crew commit` | crew-commit |\n| `crew doctor` | `crew-doctor`, the owner's terminal command |\n"
    "| `crew idp` | crew-idp skill (quarterly, not a stage) |\n"
)
DOCS_ROOT = {
    SKILL.format("crew"): DOCS_ROUTER,
    "VERSION": "0.1.0\n",
    ".release-please-manifest.json": '{".": "0.1.0"}\n',
    "src/crew/tools.json": json.dumps({**CATALOG, "tools": [command_entry("crew-doctor.py", routes={"crew doctor": "Install health."})]}),
    SKILL.format("crew-commit"): "---\nname: crew-commit\ndescription: \"Commit the staged work. Trigger: 'crew commit'.\"\n---\n",
    SKILL.format("crew-idp"): "---\nname: crew-idp\ndescription: \"Use when review season comes round: draft the review answers. Trigger: 'crew idp'.\"\n---\n",
    "release-please-config.json": '{"bootstrap-sha": "cf843d2", "packages": {}}\n',
    **{
        name: "x\n"
        for name in (
            "CHANGELOG.md",
            "SECURITY.md",
            "CONTRIBUTING.md",
            ".github/workflows/release-please.yml",
            ".github/pull_request_template.md",
            ".github/ISSUE_TEMPLATE/bug_report.md",
        )
    },
}
# (case, files changed (None deletes), {rule: findings expected})
DOCS = (
    ("VERSION differs from the release-please manifest, and a release file is missing", {"VERSION": "0.2.0\n", "SECURITY.md": None}, {"release-files": 2}),
    (
        "a release-please config with no bootstrap-sha would release the whole history",
        {"release-please-config.json": '{"packages": {}}\n'},
        {"release-files": 1},
    ),
)


@pytest.mark.parametrize("case,changes,expected", DOCS, ids=[case for case, _, _ in DOCS])
def test_release_files(case: str, changes: dict[str, str | None], expected: dict[str, int], tmp: Path) -> None:
    root = write(tmp, DOCS_ROOT)
    for name, text in changes.items():
        (root / name).unlink() if text is None else write(root, {name: text})
    counts = collections.Counter(rule for _, _, rule, _ in LINT.lint(root, False))
    assert counts["release-files"] == expected.get("release-files", 0), dict(counts)


def test_commands_output_has_every_router_row_and_separates_standalone(tmp: Path) -> None:
    root = write(tmp, DOCS_ROOT)
    printed = cli(LINT_PATH, "--root", str(root), "--commands")
    everyday, standalone = printed.stdout.split("Standalone, not a pipeline stage:\n\n", 1)
    check(
        "the command tables print every router row, qualify standalone rows, and trim leading Use when",
        printed.returncode == 0
        and "| `crew doctor` | Install health. |" in everyday
        and "| `crew commit` | Commit the staged work. |" in everyday
        and "crew idp" not in everyday
        and "| `crew idp` | Quarterly: draft the review answers. |" in standalone
        and "Use when" not in everyday
        and "Use when" not in standalone,
        printed.stdout,
    )


PRUNE_CATALOG = {**CATALOG, "tools": [command_entry(name) for name in ("crew-called.py", "crew-tested.py", "crew-orphan.py")]}
PRUNE_ROOT = {
    "src/crew/tools.json": json.dumps(PRUNE_CATALOG),
    "src/crew/task/helper_module.py": '"""Imported, never invoked."""\n',
    **{f"src/crew/task/{name}": f'#!/usr/bin/env python3\n"""{name} does a thing."""\n' for name in ("crew-called.py", "crew-tested.py", "crew-orphan.py")},
    "rules/crew-router.mdc": "# Router\n\nThe pipeline runs `~/.agent/bin/crew-called.py`.\n",
    "install.sh": "#!/usr/bin/env bash\nln -sf a b\n",
    "src/crew/TOOLS.md": "`crew-called.py`, `crew-tested.py`, and `crew-orphan.py` are all documented.\n",
    "README.md": "Run `crew-orphan.py`.\n",
    "evals/tools/test_something.py": '"""A test."""\nTOOL = "crew-tested.py"\n',
}
# (case, files changed, crew-orphan.py's verdict, exit code): a catalog page, README, docstring or comment describes; it does not call.
DEAD_CODE = (
    ("the catalog page and the README are not callers", {}, "uncalled", 1),
    ("an installer reference is a caller", {"install.sh": "#!/usr/bin/env bash\nln -sf crew-orphan.py b\n"}, "called", 0),
    (
        "a docstring, a comment and a tool-tree doc are not callers",
        {
            "src/crew/task/helper_module.py": '"""Wraps crew-orphan.py."""\n# crew-orphan.py is described here\nVALUE = 1\n',
            "src/crew/AGENTS.md": "Run `crew-orphan.py` to see.\n",
        },
        "uncalled",
        1,
    ),
    ("a string in code is a caller", {"src/crew/task/helper_module.py": 'COMMAND = "crew-orphan.py"\n'}, "called", 0),
)


@pytest.mark.parametrize("case,changes,orphan,code", DEAD_CODE, ids=[case for case, _, _, _ in DEAD_CODE])
def test_dead_code(case: str, changes: dict[str, str], orphan: str, code: int, tmp: Path) -> None:
    root = write(tmp, {**PRUNE_ROOT, **changes})
    result = cli(LINT_PATH, "--root", str(root), "--dead-code", "--json")
    verdicts = {row["name"]: row["verdict"] for row in json.loads(result.stdout or "[]")}
    assert (verdicts, result.returncode) == ({"crew-called.py": "called", "crew-tested.py": "test-only", "crew-orphan.py": orphan}, code), result.stderr


def test_dead_code_table_and_unreadable_catalog(tmp: Path) -> None:
    table = cli(LINT_PATH, "--root", str(write(tmp / "repo", PRUNE_ROOT)), "--dead-code")
    rows = [line for line in table.stdout.splitlines() if line.startswith("crew-")]
    check("the table has one row per command and counts the uncalled", len(rows) == 3 and "1 uncalled" in table.stdout and table.returncode == 1, table.stdout)
    broken = cli(LINT_PATH, "--root", str(tmp), "--dead-code")
    check("an unreadable catalog exits 2", broken.returncode == 2 and "cannot read the catalog" in broken.stderr, broken.stderr)


# (case, files, the budget rules lint_budget reports): a prompt file fails above 90% of 11,500 bytes and the always-on set
# (here AGENTS.md alone, tokens = bytes // 4) above 95% of its token ceiling, each before its hard ceiling does; the
# always-on rules fail above 10,000 bytes.
ALWAYS_AT_95 = int(LINT_PROMPTS.MAX_ALWAYS_RULE_TOKENS * 0.95)
ALWAYS_RULE = '---\ndescription: "r"\nalwaysApply: true\n---\n'
HEADROOM = (
    ("a prompt file at 90%", {SKILL.format("crew-x"): "x" * 10_350}, []),
    ("a prompt file one byte above 90%", {SKILL.format("crew-x"): "x" * 10_351}, ["prompt-headroom"]),
    ("a prompt file at its ceiling", {"agents/references/r.md": "x" * 11_500}, ["prompt-headroom"]),
    ("a prompt file above its ceiling", {SKILL.format("crew-x"): "x" * 11_501}, ["prompt-budget"]),
    ("a code template above its ceiling", {"src/crew/core/x/prompts/t.md": "x" * 11_501}, ["prompt-budget"]),
    ("the always-on set at 95%", {"AGENTS.md": "x" * 4 * ALWAYS_AT_95}, []),
    ("the always-on set above 95%", {"AGENTS.md": "x" * 4 * (ALWAYS_AT_95 + 1)}, ["prompt-headroom"]),
    ("the always-on set above its ceiling", {"AGENTS.md": "x" * 4 * (LINT_PROMPTS.MAX_ALWAYS_RULE_TOKENS + 1)}, ["budget"]),
    ("the always-on rules at 10,000 bytes", {"rules/r.mdc": ALWAYS_RULE + "x" * (10_000 - len(ALWAYS_RULE))}, []),
    ("the always-on rules above 10,000 bytes", {"rules/r.mdc": ALWAYS_RULE + "x" * (10_001 - len(ALWAYS_RULE))}, ["budget"]),
)


@pytest.mark.parametrize("case,files,expected", HEADROOM, ids=[case for case, _, _ in HEADROOM])
def test_budget_headroom(case: str, files: dict[str, str], expected: list[str], tmp: Path, registered: set[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    root = write(tmp, files)
    found = LINT_PROMPTS.lint_budget(root, [])
    assert [rule for _, _, rule, _ in found] == expected, found
    assert all(message.startswith("headroom exceeded, fails --budget") for _, _, rule, message in found if rule == "prompt-headroom"), found
    assert {rule for _, _, rule, _ in found} <= registered


def test_headroom_only_warns_outside_ci(tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("CI", raising=False)
    root = write(tmp, {SKILL.format("crew-x"): "x" * 10_351, "agents/references/r.md": "x" * 11_501})
    found = LINT_PROMPTS.lint_budget(root, [])
    assert [rule for _, _, rule, _ in found] == ["prompt-budget"], found
    assert "warning:" in capsys.readouterr().err


def test_prompt_byte_delta_counts_added_changed_and_removed_prompt_files_only(tmp: Path) -> None:
    root = write(
        tmp,
        {
            SKILL.format("crew-x"): "x" * 10,
            "agents/references/new.md": "y" * 4,
            "rules/r.mdc": "z" * 3,
            "AGENTS.md": "a" * 5,
            "skills/crew-x/tool.py": "p" * 50,
            "src/crew/core/x/prompts/t.md": "t" * 6,
            "src/crew/AGENTS.md": "g" * 8,
        },
    )
    base = {
        SKILL.format("crew-x"): 12,
        "rules/r.mdc": 3,
        "AGENTS.md": 2,
        "agents/references/gone.md": 7,
        "skills/crew-x/tool.py": 1,
        "README.md": 99,
        "src/crew/AGENTS.md": 1,
    }
    assert LINT_PROMPTS.prompt_byte_delta(root, base) == [
        ("AGENTS.md", 3),
        ("agents/references/gone.md", -7),
        ("agents/references/new.md", 4),
        (SKILL.format("crew-x"), -2),
        ("src/crew/core/x/prompts/t.md", 6),
    ]


def git_repo(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"},
    )


def test_the_budget_report_prints_the_delta_since_the_merge_base(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Information for the PR body, on stderr: the merge base's short SHA, the total and one row per changed prompt
    file. A change that reached origin/main after the branch left it is not this branch's growth; no base is one note."""
    root = write(tmp / "repo", {SKILL.format("crew-x"): "x" * 10, "AGENTS.md": "a\n"})
    LINT.delta_report(root)
    check("a root without origin/main says it measured nothing", "not measured" in capsys.readouterr().err)
    git_repo(root, "init", "-q", "-b", "work")
    git_repo(root, "add", "-A")
    git_repo(root, "commit", "-qm", "base")
    fork = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    git_repo(root, "checkout", "-qb", "landed")
    (root / "AGENTS.md").write_text("a" * 40)
    git_repo(root, "commit", "-qam", "landed on main later")
    git_repo(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git_repo(root, "checkout", "-q", "work")
    (root / SKILL.format("crew-x")).write_text("x" * 25)
    LINT.delta_report(root)
    err = capsys.readouterr().err
    check(
        "the delta names the merge base, the total and only this branch's file",
        f"prompt bytes vs merge-base(origin/main, HEAD) {fork[:7]}: +15 (1 files changed)" in err
        and f"+15  {SKILL.format('crew-x')}" in err
        and "AGENTS.md" not in err,
        err,
    )
    LINT.delta_report(root, "landed")
    check("--delta-base picks another ref", "merge-base(landed, HEAD)" in capsys.readouterr().err)
