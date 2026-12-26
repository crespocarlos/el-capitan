"""The generic prose rules for prompts and docs, with frontmatter, fenced code and code spans masked (`.mdc` rules are
plain text, read whole): no capitalised emphasis (`no-shouting`), no emoji (`no-emoji`) and the glossary's one term per
concept (`off-glossary`)."""

from __future__ import annotations

import re
from pathlib import Path

from scripts.maintenance.lint_files import glob, line_no, rel
from scripts.maintenance.lint_style import mask

Findings = list[tuple[str, int, str, str]]
PROSE_GLOBS = (
    "rules/**/*.md*",
    "agents/**/*.md",
    "skills/**/*.md",
    ".claude/CLAUDE.md",
    "AGENTS.md",
    "README.md",
    "docs/**/*.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "src/AGENTS.md",
    "src/**/prompts/*.md",
)
SHOUTING = re.compile(
    r"\b(?:MUST|NEVER|ALWAYS|NOT(?! VERIFIED)|ONLY|DO|DON'T|NO|CRITICAL|IMPORTANT|MANDATORY|REQUIRED|STOP|ALL|ANY|EVERY|EXACTLY|IMMEDIATELY)\b"
    r"|(?i:\bmandatory\b|\bno exceptions\b|\bprotocol violation\b)"
)
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\u2b55\ufe0f]")
# Off-glossary wording, and the term src/AGENTS.md defines for it.
GLOSSARY = (
    (re.compile(r"(?i)\bsub-agents?\b"), "subagent"),
    (re.compile(r"(?i)\bquality gates?\b"), "verification (a gate is a user approval)"),
    (re.compile(r"(?i)\b(?:lens|reviewer|critic|helper|child) agents?\b"), "persona"),
    (re.compile(r"(?i)\bpersona subagents?\b"), "persona"),
)


def prose_files(root: Path) -> list[Path]:
    return sorted({path for pattern in PROSE_GLOBS for path in glob(root, pattern) if path.suffix in {".md", ".mdc"} and "fixtures" not in path.parts})


def lint_prose(root: Path) -> Findings:
    found: Findings = []
    for path in prose_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        masked = text if path.suffix == ".mdc" else mask(text)
        name = rel(root, path)
        for hit in SHOUTING.finditer(masked):
            found.append((name, line_no(masked, hit.start()), "no-shouting", f"'{hit.group(0)}' is emphasis; give the reason in one sentence."))
        for hit in EMOJI.finditer(masked):
            found.append((name, line_no(masked, hit.start()), "no-emoji", f"'{hit.group(0)}' is an emoji; use a word."))
        for pattern, term in GLOSSARY:
            for hit in pattern.finditer(masked):
                found.append(
                    (name, line_no(masked, hit.start()), "off-glossary", f"'{hit.group(0)}' is off-glossary; the glossary term in src/AGENTS.md is '{term}'.")
                )
    return found
