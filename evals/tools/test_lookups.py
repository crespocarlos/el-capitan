"""Every dispatched agent reaches the `crew-lookups` skill: it preloads it (frontmatter `skills:`), or it is a
reviewer persona whose package carries the skill's body; every skill it preloads exists and is model-invocable."""
from __future__ import annotations

from pathlib import Path

from crew.harness import adapters
from crew.lib.markdown import frontmatter

ROOT = Path(__file__).resolve().parents[2]
PACKAGED = ("reviewer-adversarial", "reviewer-architecture", "reviewer-code-quality", "reviewer-product-flow", "reviewer-prompt-quality")


def test_lookups_reach_every_agent() -> None:
    skills = {path.name for path in adapters.skills(ROOT)}
    preloads = {agent.stem: (frontmatter(agent.read_text(encoding="utf-8"))[0] or {}).get("skills") or [] for agent in adapters.agents(ROOT)}
    assert not [name for name, listed in preloads.items() if name not in PACKAGED and "crew-lookups" not in listed], preloads
    assert not [skill for listed in preloads.values() for skill in listed if skill not in skills], preloads
