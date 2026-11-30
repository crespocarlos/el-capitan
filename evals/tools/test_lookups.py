"""Every dispatched agent preloads the `crew-lookups` skill (frontmatter `skills:`), and every skill it preloads
exists."""
from __future__ import annotations

from pathlib import Path

from crew.harness import adapters
from crew.lib.markdown import frontmatter

ROOT = Path(__file__).resolve().parents[2]


def test_lookups_reach_every_agent() -> None:
    skills = {path.name for path in adapters.skills(ROOT)}
    preloads = {agent.stem: (frontmatter(agent.read_text(encoding="utf-8"))[0] or {}).get("skills") or [] for agent in adapters.agents(ROOT)}
    assert not [name for name, listed in preloads.items() if "crew-lookups" not in listed], preloads
    assert not [skill for listed in preloads.values() for skill in listed if skill not in skills], preloads
