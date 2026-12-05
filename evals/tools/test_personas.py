"""The reviewer lenses are data: `personas.json` and one agent file per lens are the only places a lens is named."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from crew.core.review import review_personas

ROOT = Path(__file__).resolve().parents[2]
NOT_LENSES = {"explorer", "layers", "probe"}  # reviewer-*.md agents that are not judging lenses
# The `architecture` setting (AGENTS.md line, config.json section) shares a lens's name: its definitions are not lens references.
SETTING_FILES = {"src/crew/harness/config.py"}


def test_every_reviewer_agent_is_a_lens_in_the_registry_and_back() -> None:
    agents = {path.stem.removeprefix("reviewer-") for path in (ROOT / "agents").glob("reviewer-*.md")} - NOT_LENSES
    assert set(review_personas.NAMES) == agents


def test_no_module_names_a_lens_outside_the_registry() -> None:
    """Renaming a lens is the registry and its agent file: no source file spells a lens name as a string."""
    names = "|".join(re.escape(name) for name in review_personas.NAMES)
    literal = re.compile(rf"""["']({names})["']""")
    found = []
    for path in (ROOT / "src" / "crew").rglob("*.py"):
        relative = str(path.relative_to(ROOT))
        if relative in SETTING_FILES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if literal.search(line) and not line.startswith("ARCHITECTURE = "):
                found.append(f"{relative}:{number}: {line.strip()}")
    assert not found, "\n".join(found)


def test_a_renamed_lens_flows_through_selection(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A registry whose code-review lens is renamed selects the new name: selection reads the data, not a constant."""
    from crew.core.review import review_vocabulary

    data = json.loads(review_personas.REGISTRY.read_text(encoding="utf-8"))
    data["personas"]["hostile"] = data["personas"].pop("adversarial")
    path = tmp / "personas.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(review_personas, "ALL", review_personas.load(path))
    chosen = review_vocabulary.selected("self", ["src/app.py"], contract=False, compat=False)
    assert "hostile" in chosen and "adversarial" not in chosen, chosen


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda d: d["personas"]["adversarial"].update(color="red"), "has no key 'color'"),
        (lambda d: d["personas"]["adversarial"]["select"].update(always=True), "select has no key 'always'"),
        (lambda d: d["personas"]["adversarial"].update(light=True), "exactly one lens is `light`"),
        (lambda d: d.update(schema_version=2), "schema_version 2"),
    ],
    ids=["unknown-key", "unknown-select", "two-light", "version"],
)
def test_an_invalid_registry_fails_naming_the_problem(tmp: Path, change: object, error: str) -> None:
    data = json.loads(review_personas.REGISTRY.read_text(encoding="utf-8"))
    change(data)  # type: ignore[operator]
    path = tmp / "personas.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=re.escape(error)):
        review_personas.load(path)


def test_core_and_lib_reach_the_agent_home_only_through_runtime_paths() -> None:
    """`~/.agent` is spelled once, in `lib/runtime.py`: core and lib code join its parts through `RuntimePaths`."""
    joined = re.compile(r"""/\s*["']\.agent["']|chr\(46\)""")
    found = [
        f"{path.relative_to(ROOT)}:{number}"
        for folder in ("core", "lib")
        for path in (ROOT / "src" / "crew" / folder).rglob("*.py")
        if path.name != "runtime.py"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if joined.search(line)
    ]
    assert not found, found
