"""`lint_prose` flags capitalised emphasis, emoji and off-glossary terms in prose, and leaves frontmatter, fenced code and code spans alone."""

from __future__ import annotations

from pathlib import Path

from scripts.maintenance.lint_prose import lint_prose

SEEDED = """---
description: MUST in the frontmatter is not prose
---

You MUST read it. A `NEVER` in a code span is fine, and so is this:

```
ALWAYS in a fence
```

NOT VERIFIED is a label, but NOT sure is emphasis. Ship it \U0001f680 now.
Ask the lens agent, or a sub-agent, about the quality gate. This is mandatory.
"""


def write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def test_each_rule_fires_where_the_prose_is_and_not_in_code(tmp_path: Path) -> None:
    write(tmp_path, "skills/demo/SKILL.md", SEEDED)
    found = sorted((line, rule, message.split("'")[1]) for _, line, rule, message in lint_prose(tmp_path))
    assert found == [
        (5, "no-shouting", "MUST"),
        (11, "no-emoji", "\U0001f680"),
        (11, "no-shouting", "NOT"),
        (12, "no-shouting", "mandatory"),
        (12, "off-glossary", "lens agent"),
        (12, "off-glossary", "quality gate"),
        (12, "off-glossary", "sub-agent"),
    ]


def test_an_mdc_rule_is_read_whole_because_it_is_not_markdown(tmp_path: Path) -> None:
    write(tmp_path, "rules/a.mdc", "---\nglobs: *.py\n---\nNEVER do it.\n")
    assert [(rule, line) for _, line, rule, _ in lint_prose(tmp_path)] == [("no-shouting", 4)]
