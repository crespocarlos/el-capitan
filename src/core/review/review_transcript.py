"""A stopped subagent's transcript for reply capture: its lines (a harness's own, or the ones its adapter read, Codex's
rollout), its dispatch prompt (the marker or task line that names it), its reply and model, and the nonce a saved reply
answers. An adapter's inherited `candidates` resolve to the dispatch whose package the agent `opened`, else to the newest
one of this agent still waiting on its reply.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.replies import expected, problem, resolve
from core.review.review_personas import lens_of
from core.review.review_provenance import provenance_path, saved_persona
from lib.cli import MARKER

HANDBACK = "SubagentHandback"


def text_of(content: object) -> str:
    """The text of a message's content: a string, or its text blocks joined."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    texts = [block for block in blocks if isinstance(block, dict) and block.get("type") == "text"]
    return "\n".join(str(block.get("text") or "") for block in texts)


def entries(path: Path) -> list[dict]:
    """The transcript's JSON lines that are objects with a message, each with a `type`: Claude Code's own, or Cursor's
    `role`. A line that does not parse is skipped."""
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("message"), dict):
            found.append(item if item.get("type") else {**item, "type": item.get("role")})
    return found


def first_prompt(found: list[dict]) -> str:
    """The text of the first user message: the dispatch prompt."""
    return next((text_of(item["message"].get("content")) for item in found if item.get("type") == "user"), "")


def handback(found: list[dict]) -> str:
    """The `message` of the last `SubagentHandback` call, or ""."""
    for item in reversed(found):
        content = item["message"].get("content")
        for block in reversed(content if isinstance(content, list) else []):
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == HANDBACK:
                message = (block.get("input") or {}).get("message")
                if isinstance(message, str) and message.strip():
                    return message
    return ""


def last_text(found: list[dict]) -> str:
    """The text of the last assistant message that has any, or ""."""
    texts = (text_of(item["message"].get("content")) for item in reversed(found) if item.get("type") == "assistant")
    return next((text for text in texts if text.strip()), "")


def reply_and_origin(found: list[dict], payload: dict) -> tuple[str, str]:
    """The run's reply and where it came from: the `SubagentHandback` message (the explicit reply, ahead of any text
    after it), else the event's `reply` (the harness's final response; the transcript may lag), else the transcript's
    last assistant text, else a completed run's `summary`, recorded as `reply_from` so a summary is never taken for
    the reply."""
    message = payload.get("reply")
    text = handback(found) or (str(message) if isinstance(message, str) and message.strip() else "") or last_text(found)
    if text:
        return text, "transcript"
    summary = payload.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary, "summary"
    return "", "transcript"


def block_turn(found: list[dict], persona: str) -> str:
    """The last assistant turn of the transcript whose `elcap-reply` block is valid for `persona`, or ""."""
    texts = (text_of(item["message"].get("content")) for item in reversed(found) if item.get("type") == "assistant")
    return next((text for text in texts if text.strip() and not problem(text, persona)), "")


def reply_of(found: list[dict], payload: dict) -> str:
    return reply_and_origin(found, payload)[0]


def model_of(found: list[dict], payload: dict) -> str | None:
    """The model of the last assistant message, else the event's `model`, or None."""
    found_model = next((str(item["message"]["model"]) for item in reversed(found) if item.get("type") == "assistant" and item["message"].get("model")), None)
    return found_model or (str(payload["model"]) if payload.get("model") else None)


def saved_nonce(review_dir: Path, persona: str) -> str | None:
    """The marker nonce recorded for an existing reply: None when there is no reply, "" when it was saved before
    nonces were recorded."""
    if not (review_dir / f"{persona}.out.md").exists():
        return None
    try:
        record = json.loads(provenance_path(review_dir, persona).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(record.get("nonce") or "") if isinstance(record, dict) else ""


def needle_of(text: str) -> str:
    """What identifies a dispatch in a transcript's first user line: its marker's nonce."""
    match = MARKER.search(text)
    return match.group(3) if match else ""


def located(payload: dict) -> tuple[Path | None, list[Path], str]:
    """The transcript, the candidates tried, and the dispatch prompt when the event's `prompt` names a marker
    (else ""): the transcript must then carry the same nonce."""
    task = payload["prompt"] if isinstance(payload.get("prompt"), str) else ""
    needle = needle_of(task)
    if needle:
        path, tried = resolve(payload, lambda line: needle in line, needle)
        return path, tried, task
    path, tried = resolve(payload, lambda line: "elcap-review-out: " in line)
    return path, tried, ""


def answers(match: re.Match, persona: str) -> tuple[float, bool]:
    """(its review directory's mtime, whether that `.expect` waits on this marker's nonce and no saved reply holds it)."""
    review_dir, nonce = Path(match.group(1)), match.group(3)
    try:
        stamp = review_dir.stat().st_mtime
    except OSError:
        return 0.0, False
    return stamp, expected(review_dir, persona)[0] == nonce and saved_nonce(review_dir, persona) != nonce


def named_persona(name: str) -> str:
    """The persona a name or agent type stands for (`saved_persona`), "" for an agent that is none."""
    try:
        return saved_persona(name)
    except ValueError:
        return ""


def dispatch_of(payload: dict) -> str:
    """The dispatch prompt of an event its adapter read: its own `prompt` when that names a dispatch, else the marker of
    the package it `opened`, else the newest pending marker for its agent among the inherited `candidates` (the newest
    review directory first), else the last marker for it; an agent that is no persona has none. A marker whose lens went
    to several reviewers is never guessed: the wrong guess overwrites another one's reply."""
    prompt = payload["prompt"] if isinstance(payload.get("prompt"), str) else ""
    if needle_of(prompt):
        return prompt
    lines = [line for line in payload.get("candidates") or [] if isinstance(line, str)]
    persona = named_persona(str(payload.get("agent_type") or "").rsplit(":", 1)[-1])
    if not persona:
        return ""
    lens = [found for line in lines if (found := MARKER.fullmatch(line)) and lens_of(named_persona(found.group(2))) == persona]
    if package := next((found.group(0) for found in lens if found.group(0) == payload.get("opened")), ""):
        return package
    mine = [found for found in lens if named_persona(found.group(2)) == persona]
    ranked = [(answers(found, persona), index) for index, found in enumerate(mine)]
    live = [(stamp, index) for (stamp, pending), index in ranked if pending]
    chosen = mine[max(live)[1]] if live else mine[-1] if mine else None
    if not chosen or any(found.group(1) == chosen.group(1) and found not in mine for found in lens):
        return ""
    return chosen.group(0)


def transcript_of(payload: dict) -> tuple[Path | None, list[Path], list[dict], str] | str:
    """The transcript, the candidates tried, its lines and its dispatch prompt (else ""), or why the stop is skipped."""
    own = next(iter(payload.get("transcripts") or []), None)
    if isinstance(payload.get("entries"), list) and isinstance(own, str) and own:  # the adapter read it (Codex)
        return Path(own), [Path(own)], payload["entries"], dispatch_of(payload)
    path, tried, task_prompt = located(payload)
    readable = path is None and isinstance(own, str) and own and Path(own).is_file() and Path(own).stat().st_size
    if readable and not entries(Path(str(own))):  # only to say so: a transcript that failed the marker check is never read
        return f"malformed transcript {own}: no message line; skipped"
    found = entries(path) if path else []
    if path and not found:
        return f"malformed transcript {path}: no message line; skipped"
    return path, tried, found, task_prompt
