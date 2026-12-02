"""Reply capture: a dispatch writes an agent's nonce (`write_expect`); `capture` (the subagent-stop hook, on the normalised
event) saves its reply. The marker `crew-review-out: <dir> <name> <nonce>` (the event's `prompt`, else the transcript's
first user line, or the adapter's reading: `review_transcript`) counts only when `<name>.expect` holds its nonce. The latest
reply is `<name>.out.md` (the earlier `.prev.md`). A final message with no valid `crew-reply` block gives way to the last
transcript turn with one; with none anywhere it leaves `.unanswered` and, once per nonce, a `capture-continue:` line.
The same stop twice changes nothing. Usage goes to the task, a builder's reply to REPORT.md. Exit 0.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import hmac
import json
import re
import sys
import time
from pathlib import Path

from crew.core.replies import describe, diagnostic, expected, problem
from crew.core.review.review_render import Saver, provenance_path, saved_persona, store_reply
from crew.core.review.review_transcript import block_turn, first_prompt, model_of, needle_of, reply_and_origin, reply_of, saved_nonce, transcript_of
from crew.core.task.task_usage import record_usage, task_of
from crew.core.task.workflow import BUILDER, UNSAVED, save_report
from crew.lib.cli import MARKER
from crew.lib.files import atomic_write
from crew.lib.markdown import fill

ALREADY = "already saved"
SEEN_KEEP = 500
LOCK_WAIT = 10.0  # seconds: a stuck hook never stalls later stops longer than this; past it they run unlocked
GRACE = 600.0  # seconds after the newest dispatch before no subagent_stop since then means capture is not running
NO_RESEND = (
    "a resent prompt is not saved either: skip the resume, stop the run, report the harness status this error names, "
    "and tell the owner to run `crew doctor` from a terminal"
)


def uncaptured(review_dir: Path, names: list[str]) -> str:
    """Why capture is not running for `names` (dispatched, none saved, GRACE past, no subagent_stop since), else ""."""
    sent = [review_dir / f"{name}.expect" for name in names if (review_dir / f"{name}.expect").is_file()]
    if not sent or any((review_dir / f"{name}{kind}").is_file() for name in names for kind in (".out.md", ".unanswered")):
        return ""
    try:
        from crew.harness.crew_hook import capture_stalled  # deferred: the capture hook itself never needs it

        last = max(sent, key=lambda path: path.stat().st_mtime)
        newest, harness = last.stat().st_mtime, expected(review_dir, last.stem)[1]
        note = capture_stalled(newest, harness) if time.time() - newest >= GRACE else ""
    except (OSError, ValueError):  # a status that cannot be read leaves the caller's plain error, never another
        return ""
    return f"{len(sent)} dispatched (`*.expect`), 0 replies saved, no subagent_stop since: capture is not running ({note})" if note else ""


def no_reply(review_dir: Path, names: list[str]) -> tuple[str, str]:
    """Why none of `names` has a saved reply, and the caller's next step."""
    if dead := uncaptured(review_dir, names):
        return dead, NO_RESEND
    if empty := [name for name in names if (review_dir / f"{name}.unanswered").is_file()]:
        held = [f"{name}: {describe([(review_dir / f'{name}.unanswered').read_text(encoding='utf-8').strip()])}" for name in empty]
        return f"an empty reply from {' | '.join(held)}", "resume each once with those violations"
    sent = sum((review_dir / f"{name}.expect").is_file() for name in names)
    why = f"{sent} dispatched (`*.expect`), 0 replies saved yet" if sent else "nothing dispatched"
    return why, "send each dispatch prompt, wait for every completion notice, then call finish"


def add_capture_parsers(commands) -> None:
    commands.add_parser("capture", help="the subagent-stop hook: save the reply its marker names (payload on stdin)")


def write_unanswered(review_dir: Path, persona: str, error: object) -> None:
    """Leave `<persona>.unanswered` holding `error`, the reason the reply does not answer, on one line and nothing else:
    capture, finish and the report all show this text."""
    atomic_write(review_dir / f"{persona}.unanswered", f"{error}\n")


def keep_previous(review_dir: Path, persona: str) -> None:
    """Move the earlier reply to the marker, and its record, to `<persona>.prev.md` and `.prev.provenance.json`."""
    (review_dir / f"{persona}.out.md").replace(review_dir / f"{persona}.prev.md")
    record = provenance_path(review_dir, persona)
    if record.exists():
        record.replace(provenance_path(review_dir, f"{persona}.prev"))


def save_reply(payload: dict, found: list[dict], match: re.Match | None) -> str:
    """Save the reply the marker names; the one line saying what happened.

    The nonce is the check, never the agent id: `.expect` stays after a save and the record keeps the nonce, so any
    later, different reply to the same marker (a resume, whatever its id) becomes `<name>.out.md` and the earlier one
    `<name>.prev.md`: the latest reply to a marker is the reply. The same bytes again change nothing (`already
    saved`). A reply that does not answer leaves `<name>.unanswered` beside it, so the dispatch stays pending."""
    if not match:
        return "no marker in the dispatch prompt; nothing saved"
    review_dir, persona, nonce = Path(match.group(1)), saved_persona(match.group(2)), match.group(3)
    wanted = expected(review_dir, persona)[0]
    if not wanted:
        return f"{persona}: no {persona}.expect for this marker; nothing saved"
    if not hmac.compare_digest(wanted, nonce):
        return f"{persona}: the marker's nonce does not match {persona}.expect; nothing saved"
    previous = saved_nonce(review_dir, persona)
    if previous and previous != nonce:
        return f"{persona}: {persona}.out.md answers another dispatch (a name collision); kept"
    text, origin = reply_and_origin(found, payload)
    if (origin == "summary" or problem(text, persona)) and (earlier := block_turn(found, persona)):
        text, origin = earlier, "transcript"  # the final message has no block: the turn the agent wrote it in
    reply, out, pending = text.encode("utf-8"), review_dir / f"{persona}.out.md", review_dir / f"{persona}.unanswered"
    if previous is not None and out.read_bytes() == reply:
        return f"{persona}: {ALREADY} ({out.name} holds this reply); nothing changed"
    wrong = "the harness gave a summary, not the reply" if origin == "summary" else problem(text, persona)
    if wrong:
        write_unanswered(review_dir, persona, wrong)
    else:
        pending.unlink(missing_ok=True)
    if not text.strip():
        return f"{persona}: the reply is empty; nothing saved, {pending.name} written"
    if previous is not None:
        keep_previous(review_dir, persona)
    saver = Saver(review_dir, persona, payload["harness"], payload["agent_id"] or None, model_of(found, payload), previous is not None)
    saved = store_reply(saver, reply, nonce=nonce, reply_from=None if origin == "transcript" else origin)
    how = (", resumed; the earlier reply is " + f"{persona}.prev.md") if saver.resume else ""
    flag = f"; unanswered: {pending.name} written" if pending.exists() else ""
    via = f"; from the payload's {origin}" if origin != "transcript" else ""
    return f"saved {saved['saved']} ({saved['outcome']}{how}){flag}{via}"


def recorded_usage(payload: dict, found: list[dict], prompt: str, match: re.Match | None, accepted: bool) -> str:
    """Record the run's usage on its task (`task_usage`): the event's `stats` when its harness sends them, else the
    transcript's tokens. The marker's review directory names the task only when `save_reply` accepted that marker.
    "" when no task is named."""
    persona = match.group(2).strip().lower().removeprefix("reviewer-") if match else ""
    review_dir = Path(match.group(1)) if match and accepted else None
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else None
    return record_usage(prompt, found, payload["agent_type"] or "agent", persona, payload["agent_id"], review_dir, payload["harness"], stats)


def continue_text(payload: dict, found: list[dict], match: re.Match | None) -> str:
    """The resume text (`prompts/deliver-now.md`, shared with dispatch.md's no-reply rule) when the reply just handled
    left `<name>.unanswered`, this nonce was never continued and the harness can resume the run now (`resumable`),
    recorded in `<name>.continued`; else ""."""
    if not match:
        return ""
    review_dir, persona, nonce = Path(match.group(1)), saved_persona(match.group(2)), match.group(3)
    marker = review_dir / f"{persona}.continued"
    pending = review_dir / f"{persona}.unanswered"
    if not pending.exists():
        return ""
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == nonce:
        return ""
    if payload.get("resumable") is not True:
        return ""
    atomic_write(marker, nonce + "\n")
    return fill(__name__, "deliver-now.md", reason=" ".join(pending.read_text(encoding="utf-8").split()))


class Seen:
    """The stops already handled (`~/.agent/state/capture-seen.txt`), behind one lock, so two copies of one stop
    (a harness may fire one stop twice) run one after the other and the second changes nothing."""

    def __init__(self) -> None:
        self.path = Path.home() / ".agent" / "state" / "capture-seen.txt"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = (self.path.parent / "capture-reply.lock").open("a")
        self.busy = True
        deadline = time.monotonic() + LOCK_WAIT
        while self.busy and time.monotonic() < deadline:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.busy = False
            except BlockingIOError:
                time.sleep(0.1)

    @staticmethod
    def key(payload: dict, needle: str, reply: str, found: list[dict]) -> str:
        """One stop: the agent, its dispatch, its reply, and how far its transcript and loop had run, so a resume
        that grew the transcript (same reply text or not) is a new stop."""
        parts = (payload["harness"], payload["agent_id"], needle, hashlib.sha256(reply.encode()).hexdigest(), str(len(found)), str(payload.get("loop") or 0))
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()

    def keys(self) -> list[str]:
        return self.path.read_text(encoding="utf-8").split() if self.path.is_file() else []

    def add(self, key: str) -> None:
        atomic_write(self.path, "\n".join([*self.keys()[-SEEN_KEEP:], key]) + "\n")

    def close(self) -> None:
        self.lock.close()


def process(payload: dict) -> tuple[list[str], str]:
    """The outcome lines and the continue text for one normalised event."""
    if payload.get("stopped"):
        why = diagnostic(payload, [])
        return [f"status {payload.get('status')}; nothing saved, the dispatch stays pending ({why})"], ""
    read = transcript_of(payload)
    if isinstance(read, str):
        return [read], ""
    path, tried, found, task_prompt = read
    prompt = task_prompt or first_prompt(found)
    needle = needle_of(prompt)
    if not needle:
        readable = path or any(candidate.is_file() for candidate in tried)
        why = "no marker; nothing saved" if readable else "no transcript and no marker; nothing saved"
        lines = [why + ("" if path else f" ({diagnostic(payload, tried)})")]
        if payload["agent_type"].rsplit(":", 1)[-1] == "crew-builder":
            lines.append("no report saved: the dispatch prompt has no `crew-task: <TASK_DIR>` line")
        return lines, ""
    note = [f"no transcript; the marker is from the payload's task ({diagnostic(payload, tried)})"] if not path else []
    seen = Seen()
    if seen.busy:
        note.append(f"lock busy after {LOCK_WAIT:.0f} s; handled unlocked")
    try:
        key = seen.key(payload, needle, reply_of(found, payload), found)
        if key in seen.keys():
            return [f"{ALREADY} (agent {payload['agent_id'] or '-'}, the same reply); nothing changed"], ""
        lines, cont = handle(payload, found, prompt)
        if any(wrote(line) for line in lines):
            seen.add(key)  # a stop that wrote nothing stays unrecorded, so a repeat of it retries
        return note + lines, cont
    finally:
        seen.close()


def wrote(line: str) -> bool:
    """Whether an outcome line says state was written: a save, an already-saved reply, a pending mark, a usage line."""
    return line.startswith(("saved ", "recorded ")) or ALREADY in line or ".unanswered" in line


def capture_builder(payload: dict, prompt: str, reply: str, model: str | None, harness: str = "claude-code") -> str:
    """The hook's save for a `crew-builder` run, into the task its `crew-task:` line names; "" for any other agent."""
    if str(payload.get("agent_type") or "").rsplit(":", 1)[-1] != BUILDER:
        return ""
    task_dir = task_of(prompt, None)
    if task_dir is None:
        return UNSAVED + "the dispatch prompt has no `crew-task: <TASK_DIR>` line"
    return save_report(task_dir, reply, harness, str(payload.get("agent_id") or ""), model)


def handle(payload: dict, found: list[dict], prompt: str) -> tuple[list[str], str]:
    """Save the reply, then record the usage and the builder's report, unless the reply was already saved."""
    match = MARKER.search(prompt)
    try:
        lines = [save_reply(payload, found, match)]
    except (OSError, ValueError) as error:
        lines = [f"nothing saved: {error}"]
    if ALREADY in lines[0]:
        return lines, ""
    accepted = lines[0].startswith("saved ")
    cont = continue_text(payload, found, match) if accepted or "the reply is empty" in lines[0] else ""
    try:
        lines.append(recorded_usage(payload, found, prompt, match, accepted))
    except (OSError, ValueError) as error:
        lines.append(f"usage not recorded: {error}")
    try:
        lines.append(capture_builder(payload, prompt, reply_of(found, payload), model_of(found, payload), payload["harness"]))
    except (OSError, ValueError) as error:
        lines.append(f"no report saved: {error}")
    return lines, cont


def capture(args: argparse.Namespace) -> int:
    """The `capture` subcommand: one normalised subagent-stop event on stdin; `capture-reply:` outcome lines, and one
    `capture-continue:` line when the hook should ask the agent to deliver. Always exit 0."""
    try:
        event = json.loads(sys.stdin.read() or "{}")
        lines, cont = process({"harness": "unknown", "agent_id": "", "agent_type": "", **(event if isinstance(event, dict) else {})})
    except (OSError, ValueError) as error:
        lines, cont = [f"nothing saved: {error}"], ""
    for line in filter(None, "\n".join(lines).splitlines()):  # a save's warning is a line of its own
        print(f"capture-reply: {line}")
    if cont:
        print(f"capture-continue: {cont}")
    return 0
