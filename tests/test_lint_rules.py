#!/usr/bin/env python3
"""`elcap lint`'s rules, each made to fire on a seeded violation.

That the real tree reports nothing is CI's own `elcap lint --budget` step. One temp copy of `src` carries every seeded Python and
removed-form violation at once, each in its own file, and must report each rule at its path; small
fixture roots hold one agent or rule shape each. Lint runs in this process. Generic Python style is Ruff's.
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

from scripts import elcap_lint as LINT
from scripts.maintenance import lint_personas as LINT_PERSONAS
from scripts.maintenance import lint_prompts as LINT_PROMPTS
from scripts.maintenance.lint_prompts import MCP_PLACEHOLDER, READONLY_AGENT_TOOLS

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "src"
LINT_PATH = TOOLS / "scripts" / "elcap_lint.py"

# (case, rule, file under src, text appended to it: a new file starts empty)
SEEDED = (
    ("git-argv", "direct-git", "core/task/task_seeded_git.py", 'ARGV = ["git", "status"]\n'),
    ("agent-root-join", "agent-root-literal", "core/task/task_seeded_root.py", 'from pathlib import Path\n\nLOG = Path.home() / ".agent" / "state" / "x.log"\n'),
    ("long-module", "module-size", "core/task/task_seeded_long.py", "X = 1\n" * 601),
    ("cwd-read", "no-cwd-git", "core/task/task_seeded_cwd.py", "from pathlib import Path\n\nHERE = Path.cwd()\n"),
    ("getcwd-by-name", "no-cwd-git", "core/task/task_seeded_getcwd.py", "from os import getcwd\n\nHERE = getcwd()\n"),
    ("second-atomic-write", "single-owner", "core/task/task_seeded_atomic.py", "def atomic_write() -> None:\n    pass\n"),
    ("systemexit-message", "no-systemexit-str", "core/task/task_seeded_exit.py", "raise SystemExit(f'bad: {1}')\n"),
    ("core-imports-tools", "package-direction", "core/task/task_seeded_import.py", "from tools import elcap_task\n"),
    (
        "core-imports-an-unlisted-harness-name",
        "package-direction",
        "core/review/review_seeded_harness.py",
        "from harness.runtime.elcap_hook import hooks_registered\n",
    ),
    ("core-imports-a-harness-module", "package-direction", "core/review/review_seeded_module.py", "import harness.runtime.elcap_hook\n"),
    ("core-imports-a-harness-name-relatively", "package-direction", "core/seeded_relative.py", "from ..harness.elcap_hook import hooks_registered\n"),
    ("second-read-json", "single-owner", "core/review/review_seeded_json.py", "def read_json_object() -> None:\n    pass\n"),
    ("slug-regex", "single-owner", "core/task/task_seeded_slug.py", "import re\n\nSLUG = re.compile(r'[:/]([^/:]+)/([^/]+?)(?:\\.git)?$')\n"),
    ("fence-regex", "single-owner", "core/review/review_seeded_fence.py", "import re\n\nFENCE = re.compile(r'^```json\\n')\n"),
    ("removed-verify-form", "removed-command-form", "core/task/task_seeded_verify.py", "USAGE = 'elcap-progress.py verify --repo .'\n"),
    ("removed-mark-flag", "removed-command-form", "TOOLS.md", '\nRun `elcap-ls.py --mark-done "$TASK_DIR"`.\n'),
    ("removed-wrapped-form", "removed-command-form", "TOOLS.md", "\napplied by `elcap-ls.py --reconcile\n--apply`.\n"),
    ("removed-flag-form", "removed-command-form", "TOOLS.md", "\nRun `elcap-ls.py --apply out.json`.\n"),
    ("removed-form-in-eval-doc", "removed-command-form", "../evals/README.md", "run `elcap-ls.py --mark-done x`\n"),
    ("removed-launcher-form", "removed-command-form", "TOOLS.md", "\nRun `~/.agent/bin/elcap-mem.py list`.\n"),
    ("removed-crew-launcher-form", "removed-command-form", "TOOLS.md", "\nRun `crew-hook.py claude-code PreToolUse`.\n"),
    ("removed-form-in-workflow", "removed-command-form", "../.github/workflows/seeded.yml", "run: elcap-next.py --stages\n"),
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
        "separator-imported",
        "one-renderer",
        "core/review/review_seeded_import.py",
        "from lib.markdown import RULE\n\n\ndef joined(a: str, b: str) -> str:\n    return a + RULE + b\n",
    ),
    ("sibling-run", "no-sibling-subprocess", "core/task/task_seeded_sibling.py", "import subprocess\n\nsubprocess.run(['python3', 'elcap-ls.py'])\n"),
    (
        "sibling-path",
        "no-sibling-subprocess",
        "core/review/review_seeded_sibling.py",
        "import subprocess\nfrom pathlib import Path\n\nTOOL = Path(__file__).with_name('elcap-pr-actions.py')\nsubprocess.run([TOOL, 'pr'])\n",
    ),
)
# (case, rule, file under src, text appended to it): seeded beside SEEDED, and the rule must stay quiet there.
SEEDED_CLEAN = (
    (
        "heading-only-section",
        "one-renderer",
        "core/review/review_seeded_section.py",
        "from lib.markdown import Section\n\nHEADING = '## Tasks'\n\n\ndef parts(body: str) -> list[Section]:\n"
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
        "def later() -> str:\n    from harness.runtime.elcap_hook import capture_stalled\n\n    return capture_stalled(0.0)\n",
    ),
    ("the-runtime-library-itself", "agent-root-literal", "lib/runtime.py", '\n\ndef seeded(base: Path) -> Path:\n    return base / ".agent"\n'),
    ("agent-root-named-in-a-docstring", "agent-root-literal", "core/task/task_seeded_doc.py", '"""Writes ~/.agent/state."""\n\nNOTE = "~/.agent/bin"\n'),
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


SKILL = "skills/{}/SKILL.md"
VERB_FILE = "src/tools/elcap_tool.py"


def verbs(*names: str) -> str:
    """A `VERBS` table of `elcap_tool.py` holding `names`."""
    return "VERBS = {\n" + "".join(f'    "{name}": ("core.x:y", 1),\n' for name in names) + "}\n"


RULE, RULE_HEAD = "rules/fixture.mdc", '---\ndescription: "Fixture rule"\nalwaysApply: false\n---\n'
PASSAGE = "The reviewer reads every changed file once and records the anchor it used for each finding.\n"
# (case, files, {rule: findings expected}): a rule of FIXTURE_RULES absent from the map must not fire at all.
FIXTURES = (
    (
        "a read-only class with an extra tool",
        dict([classed("lens-a", ", ".join((*READONLY_AGENT_TOOLS, "Bash")) + MCP_PLACEHOLDER, True)]),
        {"agents-inherit-tools": 1},
    ),
    ("a model: key pins an agent's model", dict([agent("lens-a", READONLY + "model: inherit\n")]), {"agent-model-key": 1}),
    (
        "a persona's preloads drift from its lens's registry entry",
        {
            **dict(
                agent(f"reviewer-{lens}", f"{READONLY}maxTurns: 12\ntool_budget: 10\nskills:\n{skills}", f"Stop calling tools at 10 and write the review.\n\n## {head}\n")
                for lens, skills, head in (("attack", "  - lookups\n", "Focus areas"), ("impact", "  - lookups\n  - engineering\n", "Attacks"))
            ),
            **{SKILL.format(name): f'---\nname: {name}\ndescription: "X."\n---\n' for name in ("lookups", "engineering")},
        },
        {"persona-skills-registry": 1},
    ),
    ("readonly: false is not a declaration", dict([agent("lens-a", READONLY.replace("true", "false"))]), {"missing-readonly": 1}),
    (
        "a persona budget that leaves the reply one turn, and a resolver with none",
        dict([
            agent("reviewer-adversarial", READONLY + "maxTurns: 11\ntool_budget: 10\n", "Stop calling tools at 10 and write the review.\n"),
            agent("pr-resolver", READONLY),
        ]),
        {"persona-turn-budget": 2},
    ),
    (
        "a broken frontmatter is its own finding, not a missing flag",
        {"agents/reviewer-broken.md": '---\nname: reviewer-broken\ndescription: "Fixture agent."\nBody.\n'},
        {"invalid-agent-frontmatter": 1},
    ),
    (
        "a nested fence closes only at its own length",
        {RULE: RULE_HEAD + "````\n```lang\nThis used to crash.\n````\n\nThis used to crash.\n"},
        {"no-incident-narration": 1},
    ),
    (
        "a 12-word passage in two prompt files; the plan templates share by design",
        {
            SKILL.format("a"): PASSAGE,
            SKILL.format("b"): PASSAGE,
            "skills/plan-style/references/plan-template.md": PASSAGE,
            "skills/plan-style/references/bug-plan-template.md": PASSAGE,
        },
        {"duplicate-passages": 5},
    ),
    (
        "a core agent preloading an add-on's skill, which an add-on agent may; an add-on replacing core's personal.mdc",
        {
            **dict([agent("lens-a", READONLY + "skills:\n  - extra\n")]),
            "addon/" + SKILL.format("extra"): '---\nname: extra\ndescription: "X."\n---\n',
            "addon/" + agent("lens-b", READONLY + "skills:\n  - extra\n")[0]: agent("lens-b", READONLY + "skills:\n  - extra\n")[1],
            "addon/rules/personal.mdc": '---\ndescription: "Mine"\nalwaysApply: true\n---\n',
        },
        {"agent-preload-not-core": 1, "addon-protected-rule": 1},
    ),
    (
        "an engine string naming an agent is flagged; a docstring, a bare job key and a longer name are not",
        {
            "src/core/x.py": 'AGENT = "reviewer-probe"\nJOB = "probe"\nOTHER = "reviewer-probe-2"\n\n\ndef f() -> None:\n    """Sends to reviewer-core."""\n',
            "hooks/gate.sh": "case $x in *'\"reviewer-verifier\"'*) ;; esac  # reviewer-core\n",
        },
        {"engine-names-no-persona": 2},
    ),
    (
        "a pipe read loop with no exit, and a readline loop",
        {
            "tests/test_loop.py": "import os\nwhile True:\n    chunk = os.read(child.stdout.fileno(), 9)\n    drawn += chunk\n"
            "while 'ready' not in line:\n    line = proc.stdout.readline()\n"
        },
        {"pipe-read-eof": 2},
    ),
)
FIXTURE_RULES = {
    "agent-preload-not-core",
    "addon-protected-rule",
    "agent-model-key",
    "engine-names-no-persona",
    "persona-skills-registry",
    "agents-inherit-tools",
    "duplicate-passages",
    "invalid-agent-frontmatter",
    "missing-readonly",
    "no-incident-narration",
    "persona-turn-budget",
    "pipe-read-eof",
}


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_seeded_violations_are_reported_at_their_files(tmp: Path) -> None:
    """Every seed in one copy of the tool tree: each must be reported by its rule, at its file."""
    root = tmp / "seeded"
    shutil.copytree(TOOLS, root / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TOOLS.parent / "pyproject.toml", root)
    (root / "rules").mkdir()
    expected = collections.Counter()
    for _, rule, target, text in SEEDED + SEEDED_CLEAN:
        path = (root / "src" / target).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text() if path.exists() else "") + text)
        expected[(rule, path.relative_to(root.resolve()).as_posix())] += 1
    leaked = root / ".agent" / "tasks" / "abc" / "SPEC.md"
    leaked.parent.mkdir(parents=True)
    leaked.write_text("leaked\n")
    git_repo(root, "init", "-q")
    git_repo(root, "add", "-f", ".agent")
    found = LINT.lint(root.resolve(), False)
    tracked = [item[0] for item in found if item[2] == "tracked-local-state"]
    check("tracked task state is reported", any("tasks" in path for path in tracked), tracked)
    for case, rule, target, _ in SEEDED_CLEAN:
        rel = (root / "src" / target).resolve().relative_to(root.resolve()).as_posix()
        check(f"seeded {case} stays quiet for {rule}", not [item for item in found if item[2] == rule and item[0] == rel])
    for case, rule, target, _ in SEEDED:
        rel = (root / "src" / target).resolve().relative_to(root.resolve()).as_posix()
        at = [item for item in found if item[2] == rule and (item[0] == rel or rel in item[3])]
        check(f"seeded {case} reports {rule} at its file", len(at) >= expected[(rule, rel)], [item for item in found if item[2] == rule])


@pytest.mark.parametrize("case,files,expected", FIXTURES, ids=[case for case, _, _ in FIXTURES])
def test_fixture(case: str, files: dict[str, str], expected: dict[str, int], tmp: Path) -> None:
    root = write(tmp, {"src/tools.json": json.dumps(CATALOG), **files})
    (root / "rules").mkdir(exist_ok=True)
    counts = collections.Counter(rule for _, _, rule, _ in LINT.lint(root, False))
    assert {rule: counts[rule] for rule in FIXTURE_RULES} == {rule: expected.get(rule, 0) for rule in FIXTURE_RULES}, dict(counts)


def test_a_lens_agent_keeps_its_declared_heading_and_a_fenced_one_does_not_count(tmp: Path) -> None:
    root = write(tmp, dict([agent("reviewer-core", READONLY, "```\n## Attacks\n```\n"), agent("reviewer-impact", READONLY, "## Attacks\n")]))
    assert [finding[0] for finding in LINT_PERSONAS.lint_agent_headings(root) if finding[2] == "agent-headings"] == ["agents/reviewer-core.md"]


def test_readonly_agent_elcap_tool_rule_follows_preloaded_skills_and_exempts_probe(tmp: Path) -> None:
    root = write(
        tmp,
        {
            VERB_FILE: verbs("mem-recall", "review-head-read"),
            SKILL.format(
                "lookup"
            ): '---\nname: lookup\ndescription: "Use when looking up."\n---\nRead [the detail](references/detail.md) and [it again](references/detail.md).\n',
            "skills/lookup/references/detail.md": "Call `mem_recall`. See [the loop](loop.md).\n",
            "skills/lookup/references/loop.md": "See [the detail](detail.md).\n",
            **dict([agent("lens-a", READONLY + "skills:\n  - lookup\n")]),
            **dict([agent("reviewer-probe", "","Call `mem_recall`.\n")]),
            **dict([agent("lens-b", READONLY, "Call `mem_recall`.\n")]),
            **dict([agent("lens-c", READONLY, "A `elcap_helper_word` is no catalogued tool. Call `review_head_read`.\n")]),
        },
    )
    findings = LINT_PROMPTS.lint_readonly_agent_tools(root)
    assert sorted((path, rule) for path, _line, rule, _message in findings) == sorted(
        [("skills/lookup/references/detail.md", "readonly-agent-tool"), ("agents/lens-b.md", "readonly-agent-tool")]
    )


def test_an_untracked_addon_in_a_git_checkout_is_out_of_scope_until_tracked(tmp: Path) -> None:
    """A local add-on skill git does not track, beside a tracked one, changes no finding (and so no tracked output); once
    added, lint covers it."""
    mine = "addon/" + SKILL.format("mine")
    root = write(tmp, {"src/tools.json": json.dumps(CATALOG), mine: "This used to crash.\n", "addon/" + SKILL.format("shared"): "Shared.\n"})
    (root / "rules").mkdir(exist_ok=True)
    git_repo(root, "init", "-q")
    git_repo(root, "add", "src", "addon/" + SKILL.format("shared"))
    assert not [item for item in LINT.lint(root, False) if item[0] == mine]
    git_repo(root, "add", "addon")  # the next lint() call reads the tracked add-ons afresh
    assert [item[2] for item in LINT.lint(root, False) if item[0] == mine].count("no-incident-narration") == 1


def test_findings_are_located(tmp: Path) -> None:
    write(tmp / "fixture-0", {"src/tools.json": json.dumps(CATALOG), **dict([agent("lens-a", "tools: Read\n")])})
    (tmp / "fixture-0" / "rules").mkdir()
    printed = cli(LINT_PATH, "--root", str(tmp / "fixture-0"))
    check(
        "the text report prints `path:line: rule: message` and exits 1",
        printed.returncode == 1 and "agents/lens-a.md:1: missing-readonly: " in printed.stdout,
        printed.stdout,
    )


PRUNE_COMMANDS = ("called", "tested", "orphan")
PRUNE_ROOT = {
    "src/tools.json": json.dumps({**CATALOG, "tools": [{"name": name, "dir": "scripts"} for name in PRUNE_COMMANDS]}),
    **{f"src/task/elcap_{name}.py": f'#!/usr/bin/env python3\n"""elcap {name} does a thing."""\n' for name in PRUNE_COMMANDS},
    "src/task/helper_module.py": '"""Wraps elcap orphan."""\n# elcap orphan is described here\nCOMMAND = "elcap called"\n',
    "install.sh": "#!/usr/bin/env bash\nln -sf a b\n",
    "src/TOOLS.md": "`elcap called`, `elcap tested`, and `elcap orphan` are all documented.\n",
    "README.md": "Run `elcap orphan`.\n",
    "tests/test_something.py": '"""A test."""\nTOOL = "elcap tested"\n',
}


def test_dead_code(tmp: Path) -> None:
    """A mention in a docstring or comment is not a call; a string in code is."""
    result = cli(LINT_PATH, "--root", str(write(tmp, PRUNE_ROOT)), "--dead-code", "--json")
    verdicts = {row["name"]: row["verdict"] for row in json.loads(result.stdout or "[]")}
    assert (verdicts, result.returncode) == ({"called": "called", "tested": "test-only", "orphan": "uncalled"}, 1), result.stderr


# (case, CI set, files, the budget rules lint_budget reports)
HEADROOM = (
    ("only the file above 90% fails, not one at it", True, {SKILL.format("elcap-x"): "x" * 10_351, SKILL.format("elcap-y"): "x" * 10_350}, ["prompt-headroom"]),
    (
        "outside CI headroom only warns, a file above its ceiling still fails",
        False,
        {SKILL.format("elcap-x"): "x" * 10_351, "agents/references/r.md": "x" * 11_501},
        ["prompt-budget"],
    ),
    ("the always-on rules above 10,000 bytes", True, {"rules/r.mdc": '---\ndescription: "r"\nalwaysApply: true\n---\n'.ljust(10_001, "x")}, ["budget"]),
)


@pytest.mark.parametrize("case,ci,files,expected", HEADROOM, ids=[case for case, *_ in HEADROOM])
def test_budget_headroom(
    case: str, ci: bool, files: dict[str, str], expected: list[str], tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    if ci:
        monkeypatch.setenv("CI", "true")
    else:
        monkeypatch.delenv("CI", raising=False)
    found = LINT_PROMPTS.lint_budget(write(tmp, files), [])
    assert [rule for _, _, rule, _ in found] == expected, found
    assert ci or "warning:" in capsys.readouterr().err


def git_repo(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"},
    )


def test_the_budget_report_prints_the_delta_since_the_merge_base(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A change that reached origin/main after the branch left it is not this branch's growth."""
    root = write(tmp / "repo", {SKILL.format("elcap-x"): "x" * 10, "AGENTS.md": "a\n"})
    git_repo(root, "init", "-q", "-b", "work")
    git_repo(root, "add", "-A")
    git_repo(root, "commit", "-qm", "base")
    fork = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    git_repo(root, "checkout", "-qb", "landed")
    (root / "AGENTS.md").write_text("a" * 40)
    git_repo(root, "commit", "-qam", "landed on main later")
    git_repo(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git_repo(root, "checkout", "-q", "work")
    (root / SKILL.format("elcap-x")).write_text("x" * 25)
    LINT.delta_report(root)
    err = capsys.readouterr().err
    check("only this branch's file counts, from the merge base", fork[:7] in err and "+15" in err and "AGENTS.md" not in err, err)
