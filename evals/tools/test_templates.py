"""`lib.templates.fill`: every `prompts/*.md` template takes exactly the fields its callers pass, an undefined field
fails, and a literal `$` renders as written. A new file because `lib/templates.py` is a new module no suite covers.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from jinja2 import meta

from crew.lib.templates import environment, fill

SOURCE = Path(__file__).resolve().parents[2] / "src" / "crew"


def caller_fields() -> dict[str, set[str]]:
    """`<package>/prompts/<name>` to the keyword names of every `fill(__name__, "<name>", ...)` call in that package."""
    found: dict[str, set[str]] = {}
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "fill" and len(node.args) == 2:
                name = node.args[1]
                assert isinstance(name, ast.Constant) and all(k.arg for k in node.keywords), f"{path}: fill needs a literal name and named fields"
                found.setdefault(f"{path.parent.relative_to(SOURCE).as_posix()}/prompts/{name.value}", set()).update(k.arg for k in node.keywords)
    return found


def test_every_template_takes_exactly_its_callers_fields() -> None:
    templates = {path.relative_to(SOURCE).as_posix(): path for path in SOURCE.glob("**/prompts/*.md")}
    callers = caller_fields()
    assert set(callers) == set(templates), "a template no caller fills, or a fill of a missing template"
    for name, path in templates.items():
        declared = meta.find_undeclared_variables(environment("crew.core.task").parse(path.read_text(encoding="utf-8")))
        assert declared == callers[name], f"{name}: template fields {sorted(declared)}, callers pass {sorted(callers[name])}"


def test_an_undefined_field_raises_key_error() -> None:
    with pytest.raises(KeyError, match="heading"):
        fill("crew.core.review.assemble_inputs", "prior-round.md", round="r1", findings="- f")


def test_a_literal_dollar_renders_verbatim() -> None:
    text = "Write transcripts under `$TASK_DIR/artifacts/` and ${HOME}."
    assert environment("crew.core.task").from_string(text).render() == text
