"""The reviewer lenses are data: `personas.json` and one agent file per lens are the only places a lens is named."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core import replies
from core.repo import guidance
from core.review import review_personas
from core.review import review_vocabulary as vocabulary

ROOT = Path(__file__).resolve().parents[1]
NOT_LENSES = {"explorer", "layers", "probe", "verifier"}  # reviewer-*.md agents that are not judging lenses


def test_every_reviewer_agent_is_a_lens_in_the_registry_and_back() -> None:
    agents = {path.stem.removeprefix("reviewer-") for path in (ROOT / "agents").glob("reviewer-*.md")} - NOT_LENSES
    assert set(review_personas.NAMES) == agents


def test_workers_are_in_the_registry() -> None:
    assert [w.name for w in review_personas.WORKERS] == ["explorer", "probe", "verifier", "resolver"]
    assert {w.agent for w in review_personas.WORKERS} <= {path.stem for path in (ROOT / "agents").glob("*.md")}
    assert not {w.name for w in review_personas.WORKERS} & set(review_personas.NAMES)


def test_registry_built_maps_equal_the_hand_written_ones() -> None:
    """The shipped registry must give the maps the engine once spelled out by name."""
    assert {name: kind.__name__ for name, kind in replies.KINDS.items() if name not in review_personas.NAMES} == {
        "explorer": "Exploration",
        "probe": "Probe",
        "verifier": "Verification",
        "pr-resolver": "ResolvePlan",
    }
    assert {kind: guidance.KINDS[kind] for kind in ("explorer", "resolver")} == {
        "explorer": (("verify", "layout", "code"), 10000),
        "resolver": (("verify", "edit", "code"), 14000),
    }
    assert guidance.PROMPT_PROMOTED == ("editor", "explorer", "resolver")
    assert (vocabulary.EXPLORER, vocabulary.PROBE, vocabulary.VERIFIER, vocabulary.WORKERS) == ("explorer", "probe", "verifier", ("probe", "verifier"))
    assert {*review_personas.NAMES, "explorer"} == vocabulary.PERSONAS
    assert [review_personas.worker_for(job).agent for job in ("explorer", "probe", "verifier", "resolver")] == [
        "reviewer-explorer",
        "reviewer-probe",
        "reviewer-verifier",
        "pr-resolver",
    ]


RENAMED = """
import json, pathlib
read = pathlib.Path.read_text
RENAME = {
    "explorer": ("scout", "reviewer-scout"),
    "probe": ("prober", "reviewer-prober"),
    "verifier": ("checker", "reviewer-checker"),
    "resolver": ("pr-fixer", "pr-fixer"),
}
def patched(self, *args, **kwargs):
    text = read(self, *args, **kwargs)
    if self.name != "personas.json":
        return text
    data = json.loads(text)
    for job, (kind, agent) in RENAME.items():
        data["personas"][job].update(kind=kind, agent=agent)
    return json.dumps(data)
pathlib.Path.read_text = patched
from core import replies
from core.repo import guidance
from core.review import review_flow, review_provenance, review_vocabulary as v
from core.review.assemble_inputs import PERSONAS
assert (v.EXPLORER, v.PROBE, v.VERIFIER) == ("scout", "prober", "checker"), (v.EXPLORER, v.PROBE, v.VERIFIER)
assert v.WORKERS == ("prober", "checker")
assert {"scout", "prober", "checker", "pr-fixer"} <= set(replies.KINDS) and not {"explorer", "probe", "verifier", "pr-resolver"} & set(replies.KINDS)
assert "scout" in v.PERSONAS and "scout" not in PERSONAS  # a persona by name, given no lens package
assert review_provenance.saved_persona("reviewer-checker") == "checker"
assert guidance.KINDS["resolver"][1] == 14000 and "resolver" in guidance.PROMPT_PROMOTED
assert review_flow.send_to("probe", pathlib.Path("/r")).startswith("send prompt verbatim to reviewer-prober;")
"""


def test_renamed_worker_is_followed_by_the_engine() -> None:
    """Rename the workers' kind and agent in the registry: dispatch, reply parsing, provenance and guidance follow with no
    engine edit. Prompt prose that names reviewer-probe.md or reviewer-verifier.md is not templated and is out of scope."""
    run = subprocess.run([sys.executable, "-I", "-c", RENAMED], env={"PYTHONPATH": str(ROOT / "src")}, capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr
