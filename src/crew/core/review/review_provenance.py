"""A saved persona reply and its provenance record.

The capture hook stores a reply's raw bytes beside `<persona>.provenance.json` (`store_reply`); persist checks its
sha256 and counts the agents that answered (`check`): fewer agents than lenses makes the review degraded.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from crew.core.review.review_render import banner
from crew.core.review.review_vocabulary import WORKERS, canonical_personas, persona_outcome
from crew.lib.files import atomic_write, utc_stamp

PROVENANCE_HEADING = "### Provenance"
SCHEMA_VERSION = 1


@dataclass
class Trail:
    """The provenance facts a persisted report states about itself."""

    section: str = ""
    degraded: str = ""
    reviewers: tuple = ()


def hand_saved(name: str, record: dict | None) -> str:
    """The `### Reviewers` line for a reply taken from the payload's `summary`, not the transcript, or ""."""
    if record and record.get("reply_from") == "summary":
        return f"- {name}: reply is the harness's summary of the agent's output, not its transcript"
    return ""


def read_record(review_dir: Path, persona: str) -> dict | None:
    """The persona's provenance record, None when absent, ValueError when unreadable."""
    path = review_dir / f"{persona}.provenance.json"
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path.name} is not valid JSON ({error})") from None
    if not isinstance(record, dict) or "sha256" not in record:
        raise ValueError(f"{path.name} carries no sha256")
    return record


def agent_key(persona: str, record: dict | None) -> tuple:
    """Which agent answered: replies sharing an agent id collapse to one key."""
    if record is None or record.get("resumed") or not record.get("agent_id"):
        return ("persona", persona)
    return ("id", record["agent_id"])


def check(review_dir: Path, personas: list[str]) -> Trail:
    """Verify each saved reply's hash and say how many agents answered; ValueError on a mismatch."""
    names = canonical_personas(personas, split_commas=False)
    records = {name: read_record(review_dir, name) for name in names}
    for name, record in records.items():
        reply = review_dir / f"{name}.out.md"
        if record and hashlib.sha256(reply.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(
                f"{reply.name} does not match its provenance record (sha256 mismatch): it was edited after the hook saved it; re-dispatch the persona"
            )
    verified = [name for name, record in records.items() if record]
    legacy = [name for name in names if name not in verified]
    if not verified:
        line = "provenance: absent (legacy)"
    else:
        line = f"provenance: verified ({len(verified)} of {len(names)} replies hashed at capture)"
        if legacy:
            line += f"; absent (legacy) for {', '.join(legacy)}"
    agents = len({agent_key(name, record) for name, record in records.items()})
    degraded = banner(agents, len(names)) if agents < len(names) else ""
    reviewers = tuple(filter(None, (hand_saved(name, record) for name, record in records.items())))
    return Trail(section=f"{PROVENANCE_HEADING}\n- {line}\n", degraded=degraded, reviewers=reviewers)


def provenance_path(review_dir: Path, persona: str) -> Path:
    return review_dir / f"{persona}.provenance.json"


def saved_persona(name: str) -> str:
    """The file stem a reply is saved under: a worker's (`probe`, `verifier`) or the canonical persona name (ValueError
    otherwise)."""
    named = name.strip().lower().removeprefix("reviewer-")
    (persona,) = [named] if named in WORKERS else canonical_personas([name], split_commas=False)
    return persona


@dataclass
class Saver:
    """Who answered: the review directory, the persona, and the harness, agent and model that ran it."""

    review_dir: Path
    persona: str
    harness: str
    agent_id: str | None = None
    model: str | None = None
    resume: bool = False


def store_reply(saver: Saver, raw: bytes, nonce: str | None = None, reply_from: str | None = None) -> dict:
    """The saved reply, its record's hash and its outcome."""
    persona = saved_persona(saver.persona)
    if not saver.review_dir.is_dir():
        raise ValueError(f"no such review directory: {saver.review_dir}")
    if not raw.strip():
        raise ValueError("the reply is empty: there is nothing to save")
    target = saver.review_dir / f"{persona}.out.md"
    target.write_bytes(raw)
    record = {
        "schema_version": SCHEMA_VERSION,
        "persona": persona,
        "harness": saver.harness,
        "agent_id": saver.agent_id or None,
        "model": saver.model or None,
        "time": utc_stamp(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "resumed": saver.resume,
        "nonce": nonce,
        "source": "hook",
        **({"reply_from": reply_from} if reply_from else {}),
    }
    atomic_write(provenance_path(saver.review_dir, persona), json.dumps(record, indent=2) + "\n")
    return {"saved": str(target), "sha256": record["sha256"], "outcome": persona_outcome(target)}
