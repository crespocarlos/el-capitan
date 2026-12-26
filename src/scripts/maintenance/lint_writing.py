"""Rules over what the repository says: removed command forms, narration, pipeline prose.

`removed-command-form`, `no-incident-narration`
(`narration` takes any text, so prompts are held to it too); a `task-log --step` call with an event label,
a shell rewrite of a tracked file, a hook without a settings entry in both harnesses, tracked `.agent` state.
"""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
from pathlib import Path

from lib.git import run_git
from scripts.maintenance.lint_files import ADDONS, AGENTS, HOOKS, SKILLS, core_name, glob, line_no, rel

Finding = tuple[str, int, str, str]
# Forms removed from the command surface, each with its replacement (None: removed outright).
# Words may wrap onto the next line, as they do in hard-wrapped prose. Up to three of the command's own
# arguments may come first: an option (with its value), a quoted word, a `$VAR`, a `<placeholder>` or a path.
# A bare word is none of these, so in `elcap-ls.py and git log --apply` the flag is not the command's.
_VALUE = r"(?:\"[^\"]*\"|'[^']*'|[^\s;|&`'\"]+)"
_ARG = r"(?:--?[\w-]+(?:=\S+|\s+(?!-)" + _VALUE + r")?|\"[^\"]*\"|'[^']*'|\$\{?\w+\}?|<[\w-]+>|[\w~$-]*[/.][^\s;|&`]*)"
_ARGS = r"(?:\s+" + _ARG + r"){0,3}?\s+"
REMOVED_FORMS = (
    (re.compile(r"elcap-progress(?:\.py)?\s+(?:verify|report-check)\b"), None),
    (re.compile(r"elcap-progress(?:\.py)?\s+(?:lock|blocked|worktree)\b"), "elcap-task.py"),
    (re.compile(r"elcap-ls(?:\.py)?" + _ARGS + r"--(?:mark-approved|mark-implementing|mark-done|apply)\b"), "elcap-task.py"),
    (re.compile(r"elcap-ls(?:\.py)?" + _ARGS + r"--tsv\b"), "`elcap-ls.py --json`"),
    (re.compile(r"elcap-assemble-packages(?:\.py)?" + _ARGS + r"--config\b"), "`<review-dir>/assemble.json`"),
    (re.compile(r"elcap[ -]mem(?:\.py)?\s+context\b" + _ARGS + r"--(?:budget-tokens|min-score)\b"), None),
    (re.compile(r"elcap[ -]mem(?:\.py)?\s+(?:reindex|ingest|archive|stats|doctor)\b|\belcap memory doctor\b"), None),
    (re.compile(r"elcap-next(?:\.py)?\b|elcap-review-stats(?:\.py)?\b|\belcap review-stats\b"), None),
    (re.compile(r"\belcap[ -](?:test|cleanup|diagnose|debug|recall|quick|explain)\b|\belcap inbox\b"), None),
    (re.compile(r"\btester-explorer\b|\bsession-event\.sh\b"), None),
    (re.compile(r"elcap[ -]review-findings(?:\.py)?\s+validate-map\b|`validate-map`"), "`elcap review-findings coverage`"),
    (re.compile(r"evals/prompts/|evals/reviewer/(?:run|replay|mutate)\.py|evals/reviewer/fixtures\.json"), None),
    (re.compile(r"elcap-prune(?:\.py)?\b|\bprune_callers(?:\.py)?\b|\belcap prune\b"), "`elcap lint --dead-code`"),
    (re.compile(r"\belcap remember\b"), "`elcap memory add`"),
    # The per-command launchers (`~/.agent/bin/elcap-mem.py`) became `elcap <command>`.
    (re.compile(r"\b(?:elcap|crew)-(?:doctor|evals-compare|evals-inspect|hook|lint|mcp|mem|nightshift-e2e|review-findings|tool)\.py\b"), "`elcap <command>`"),
    (re.compile(r"\bhooks/fixtures/run\.sh\b|\btest_hooks_contract\.py\b"), "`tests/test_hook_cases.py`"),
)
# Every prompt calls the elcap tools: no script command, no undefined tool, no harness path, no read of el-capitan state.
CORE_PROMPTS = ("rules/*.mdc", f"{AGENTS}/**/*.md", f"{SKILLS}/**/*.md")
PROMPT_SOURCES = (*CORE_PROMPTS, *(f"{ADDONS}/*/{pattern}" for pattern in CORE_PROMPTS))  # core's, then every add-on's
PROMPTS = (*PROMPT_SOURCES, ".claude/CLAUDE.md")
SCRIPT_COMMAND = re.compile(r"~/\.agent/bin/|\belcap-[\w-]+\.(?:py|sh)\b")
VERB_ENTRY = re.compile(r'^\s+"([a-z-]+)": \("(?:core|harness|lib|scripts|tools)\.', re.M)  # a `VERBS` row of src/tools/elcap_tool.py


def verb_tools(root: Path) -> set[str]:
    """The MCP tool names the verb table defines: each verb with `_` for `-`."""
    verbs = root / "src/tools/elcap_tool.py"
    return {verb.replace("-", "_") for verb in VERB_ENTRY.findall(verbs.read_text(encoding="utf-8"))} if verbs.is_file() else set()


def tool_mentions(text: str, known: set[str]) -> list[re.Match[str]]:
    """Where `text` names one of `known` as a tool: `name` in backticks, or `name(`. The names are ordinary words too
    (`guidance`), so a bare word is not a mention."""
    if not known:
        return []
    names = "|".join(re.escape(name) for name in sorted(known, key=len, reverse=True))
    return list(re.finditer(rf"(?<![\w.-])`?({names})(?:`|\()", text))


HARNESS_PATH = re.compile(r"~/\.(?:agent|cursor|claude|codex|agents)/")
CLAUDE_IMPORT = re.compile(r"^@~/\S+$", re.M)  # `.claude/CLAUDE.md`'s imports are Claude Code configuration
FOREIGN_REFERENCE = re.compile(r"\]\((?!\.?/?references/|https?:)[^)]*references/[^)]*\)")
FILE_READ = re.compile(
    r"(?i)\bread\b[^.\n`]{0,30}`?(?:\$TASK_DIR/(?:SPEC|PROGRESS|REPORT|REVIEW|HANDOFF)\b|\$REVIEW_ROOT|\$SPEC_RUN|[\w./-]*\.out\.md|assemble\.json|~/\.agent)"
)
# Phrases that narrate what code or a run once did, rather than state what holds now. A present
# state of something outside the code ("a ref that no longer exists") is not narration, and neither
# is a participle with an object ("the token used to sign requests").
NARRATION = re.compile(
    r"(?i)(?<!\bis )(?<!\bare )(?<!\bbe )(?<!\bwas )\bused to\b(?! \w+ (?:the|an?|its|their|each|every|\w+s)\b)"
    r"|\b(?:this|it|that|we|they) used to\b"
    r"|\bno longer\b(?! (?:exists?|matches|covers|denies))"
    r"|\b(?:how|in|from) an earlier (?:run|version)\b"
    r"|\bmeasured\b[^.\n]{0,40}?\b\d+ of \d+\b|\b\d+ of \d+ (?:measured|recorded)\b"
    r"|\bthe (?:defect|bug|incident|mistake) (?:this|behind|that)\b|\bwas the (?:defect|bug|mistake)\b"
    r"|\bfor days\b|\bonce shipped\b"
)
SCANNED = (
    *PROMPT_SOURCES,
    f"{HOOKS}/**/*.sh",
    ".claude/*.md",
    "src/**/*.py",
    "src/**/*.md",
    "src/**/*.json",
    "README.md",
    "AGENTS.md",
    "install.sh",
    "docs/*.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "evals/*.md",
    ".github/workflows/*.yml",
    ".claude/settings.json",
    f"{HOOKS}/contract.json",
)
PROGRESS_CALL = re.compile(r"task-log\s+\"?\$TASK_DIR\"?\s+--step\s+\"([^\"]*)\"")
SHELL_EDITS = (
    (re.compile(r"(?<!`)\bsed\s+-[a-zA-Z]*i"), "sed -i rewrites a file in place; use the edit tool"),
    (re.compile(r"(?<!`)\bperl\s+-[a-zA-Z]*i"), "perl -i rewrites a file in place; use the edit tool"),
    (re.compile(r"str\.replace\(.*\)\.write_text|\.write_text\(.*\.replace\("), "replace-then-write as an edit; use the edit tool"),
)
# What only a harness adapter may know: its payload keys, native event names and registration or answer fields. Each
# is a word no harness-free code needs; `harness/` holds them (harness), tests and docs describe them.
HARNESS_WORDS = re.compile(
    r"\b(cursor_version|hook_event_name|tool_input|tool_response|hookSpecificOutput|additionalContext|followup_message|"
    r"failClosed|loop_limit|agent_transcript_path|last_assistant_message|stop_hook_active|CURSOR_TRANSCRIPT_PATH|"
    r"beforeShellExecution|afterShellExecution|subagentStop|SubagentStop|PreToolUse|PostToolUse|UserPromptSubmit)\b"
)
RETIRED_LIST = "src/harness/install/hooks_retirement.py"  # every hook script a release registered
HARNESS_CODE = ("src/**/*.py", f"{HOOKS}/**/*.sh", f"{HOOKS}/lib/*.py", "install.sh")


def scanned_files(root: Path) -> list[Path]:
    """Prompts, hooks, docs, tool sources and eval task text; tests are left out: they assert the forms fail."""
    found = {path for pattern in SCANNED for path in glob(root, pattern)}
    return sorted(path for path in found if "fixtures" not in path.parts)


def lint_removed_forms(root: Path) -> list[Finding]:
    """A removed command form named anywhere a person or prompt would copy it from; the forms' own list and the retired
    hook scripts install drops (`RETIRED_LIST`) name them by design."""
    found: list[Finding] = []
    for path in scanned_files(root):
        name = rel(root, path)
        if name.endswith("maintenance/lint_writing.py") or name == RETIRED_LIST:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern, replacement in REMOVED_FORMS:
            found.extend(
                (
                    name,
                    line_no(text, match.start()),
                    "removed-command-form",
                    f"`{' '.join(match.group(0).split())}` no longer exists" + (f"; use {replacement}" if replacement else ""),
                )
                for match in pattern.finditer(text)
            )
    return found


def narration(name: str, text: str, first_line: int = 1) -> list[Finding]:
    """`no-incident-narration` findings for any text: a docstring, a comment, a whole prompt file."""
    return [
        (
            name,
            first_line + text.count("\n", 0, match.start()),
            "no-incident-narration",
            f"`{match.group(0)}` narrates history; state the contract that holds now",
        )
        for match in NARRATION.finditer(text)
    ]


def prose(source: str, tree: ast.Module) -> list[tuple[int, str]]:
    """`(line, text)` of every docstring and comment in one module."""
    found = [
        (node.body[0].lineno, node.body[0].value.value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    ]
    try:
        found += [(token.start[0], token.string) for token in tokenize.generate_tokens(io.StringIO(source).readline) if token.type == tokenize.COMMENT]
    except (tokenize.TokenError, IndentationError):
        pass
    return found


def lint_tool_prose(root: Path) -> list[Finding]:
    """No narration in docstrings or comments."""
    found: list[Finding] = []
    for path in sorted((root / "src").rglob("*.py")):
        if "__pycache__" in path.parts or path.name == "lint_writing.py":
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        name = rel(root, path)
        for line, text in prose(source, tree):
            found.extend(narration(name, text, line))
    return found


Findings = list[tuple[str, int, str, str]]


def lint_progress_transitions(root: Path, paths: list[Path]) -> Findings:
    """A `task-log --step` call must pass a state transition, not an event label: `--step` writes a
    `TRANSITION:` line, so "commit: abc123" would not be one. Events belong in `--metric`."""
    findings: Findings = []
    for path in paths:
        text = path.read_text(errors="replace")
        for match in PROGRESS_CALL.finditer(text):
            value = match.group(1)
            if "→" not in value and "->" not in value:
                findings.append(
                    (
                        rel(root, path),
                        line_no(text, match.start()),
                        "progress-not-a-transition",
                        f'"{value}" has no state transition; use --step for FROM → TO and --metric for events',
                    )
                )
    return findings


def lint_edit_discipline(root: Path, paths: list[Path]) -> Findings:
    """Flag guidance that tells an agent to rewrite a tracked file from a shell command.

    `python3 - <<'PY'` for a scratch artifact is fine. A script, `sed -i`, or `perl -i` aimed at
    editing repository prose or code is not: it bypasses the edit log and review diffs, and a moved
    anchor silently no-ops instead of failing. A rule that documents the prohibition names those
    commands in backticks, which the lookbehind excludes; a real instruction is prose and is caught.
    """
    findings: Findings = []
    for path in paths:
        if path.suffix not in {".md", ".mdc"}:
            continue
        text = path.read_text(errors="replace")
        for line_index, line in enumerate(text.splitlines()):
            for pattern, message in SHELL_EDITS:
                for _ in pattern.finditer(line):
                    findings.append((rel(root, path), line_index + 1, "shell-file-edit", message))
    return findings


def lint_local_state_tracked(root: Path) -> Findings:
    """No per-run state under `.agent/` may be tracked by git.

    Task specs, review scratch, and journals are written by elcap commands into `.agent/`, and two of
    them were committed by an earlier `git add -A` and later swept away by another. `.gitignore` owns
    the rule; this check makes a regression a lint failure instead of a silent commit.
    """
    inside = run_git(root, ["rev-parse", "--is-inside-work-tree"], check=False)
    if inside.returncode != 0:
        return []
    listed = run_git(root, ["ls-files", ".agent"], check=False)
    if listed.returncode != 0:
        return []
    findings: Findings = []
    for line in listed.stdout.splitlines():
        if not line.startswith(".agent/"):
            continue
        findings.append(
            (line, 1, "tracked-local-state", "per-run state under .agent/ is being version-controlled; add it to .gitignore and run git rm --cached")
        )
    return findings


def lint_tools_not_scripts(root: Path) -> Findings:
    """Every prompt: no script command (`tools-not-scripts`), no absolute or harness path (`harness-path`), no link into
    another skill's references (`foreign-reference`), no read of el-capitan state by path (`file-read`)."""
    catalog = root / "src/tools.json"
    entries = json.loads(catalog.read_text(encoding="utf-8"))["tools"] if catalog.is_file() else []
    shell = [(f"{SKILLS}/{entry['agent_shell']}/", entry["name"]) for entry in entries if entry.get("agent_shell")]  # the guard's open launchers
    found: Findings = []
    for path in sorted({path for pattern in PROMPTS for path in glob(root, pattern)}):
        name, text = rel(root, path), path.read_text(encoding="utf-8")
        vendor = [command for prefix, command in shell if core_name(name).startswith(prefix)]
        checked = CLAUDE_IMPORT.sub("", text) if name == ".claude/CLAUDE.md" else text
        hits = [
            *(
                ("tools-not-scripts", hit, "call the MCP tool")
                for hit in SCRIPT_COMMAND.finditer(checked)
                if not any(f"elcap {command}" in checked[hit.start() : hit.end() + 40] for command in vendor)
            ),
            *(("harness-path", hit, "name the skill or tool instead of a path") for hit in HARNESS_PATH.finditer(checked) if not vendor),
            *(("foreign-reference", hit, "link only your own references/; invoke another skill by name") for hit in FOREIGN_REFERENCE.finditer(checked)),
            *(("file-read", hit, "an elcap tool returns what this step needs") for hit in FILE_READ.finditer(checked)),
        ]
        found += [(name, line_no(checked, hit.start()), rule, f"`{hit.group(0)}`: {why}") for rule, hit, why in hits]
    return found


def lint_harness_knowledge(root: Path) -> Findings:
    """Harness payload and registration words appear only in `src/harness/`; every other code file reads the
    normalised event and calls an adapter."""
    found: Findings = []
    for pattern in HARNESS_CODE:
        for path in sorted(root.glob(pattern)):
            name = rel(root, path)
            if "harness" in path.relative_to(root).parts or "fixtures" in path.parts or name == "src/scripts/maintenance/lint_writing.py":
                continue
            text = path.read_text(errors="replace")
            found += [
                (name, line_no(text, hit.start()), "harness-knowledge", f"{hit.group(0)} is harness knowledge: read it in harness")
                for hit in HARNESS_WORDS.finditer(text)
            ]
    return sorted(set(found))


def lint_hook_registration(root: Path) -> Findings:
    """Every hook script is a rule in `hooks/contract.json`, or no harness runs it; every rule sets a `timeout`.

    `guard/` is walked too, while `lib/` holds sourced files, which the contract never names.
    """
    contract = root / HOOKS / "contract.json"
    if not contract.exists():
        return []
    rules = json.loads(contract.read_text(encoding="utf-8"))["rules"]
    findings: Findings = [
        (rel(root, contract), 1, "hook-timeout", f"rule {rule.get('name')} has no timeout (the harness default is 600 s)")
        for rule in rules
        if not rule.get("timeout")
    ]
    findings += [
        (rel(root, contract), 1, "unregistered-hook", f"rule {rule.get('name')} names module {rule['python']}, which is not under src/")
        for rule in rules
        if rule.get("python") and not (root / "src" / (rule["python"].replace(".", "/") + ".py")).is_file()
    ]
    named = {rule.get("run") for rule in rules}
    for hook in sorted([*(root / HOOKS).glob("*.sh"), *(root / HOOKS / "guard").glob("*.sh")]):
        if str(hook.relative_to(root / HOOKS)) not in named:
            findings.append((rel(root, hook), 1, "unregistered-hook", f"hook is not a rule in {HOOKS}/contract.json"))
    return findings
