"""Review records: deferred and dropped findings beside the report, the outcome journal, and the runs ledger.

Dedupe keys on title and anchor, not the rendered label, so a raised score never appends twice. `crew review address`
appends one outcome per decision to `<review>/outcomes.jsonl` or `<task>/review/outcomes.jsonl`; `outcomes` reads
both. The ledger, `~/.agent/state/runs.jsonl`, gets a stamped JSON line when a review or a PR resolve starts, ends or
completes a step (the TUI's Runs tab); lines of one run share an `id`, and a later one updates the earlier ones.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

from crew.core.review.review_models import Finding, score_move
from crew.core.review.review_render import label_with_score
from crew.core.review.review_vocabulary import ACTED_LABELS, EMITTED, LABELS, OUTCOMES, PERSONAS, PROBE_OUTCOMES, canonical_personas
from crew.core.task.task_progress import append_metric, has_metric
from crew.lib.files import parse_stamp, utc_date, utc_iso, utc_stamp

# Disposition → the file it is recorded in, and the reason written when the finding states none.
RECORDED = (("DEFERRED.md", "defer", "pre-existing or out of scope"), ("DROPPED.md", "dropped", "dropped in consolidation"))
RECORDED_DISPOSITIONS = frozenset(disposition for _, disposition, _ in RECORDED)
JOURNAL = "outcomes.jsonl"


def identity(finding: Finding) -> str:
    """The dedupe key: the title and its anchor, which survive a score change or a new reason."""
    where = f"{finding.text('file')}:{finding.text('line')}".strip(":")
    return f"{finding.title} — `{where}`"


def line(finding: Finding, stamp: str, default_reason: str) -> str:
    """One record line: when, its label and score, its title, its anchor, and why."""
    reason = finding.text("reason") or default_reason
    return f"- [{stamp}] {label_with_score(finding)} {identity(finding)} — {reason}\n"


def append(owner: Path, rows: list[Finding]) -> dict[str, int]:
    """Append each deferred and dropped finding, skipping one already recorded. Returns the counts."""
    stamp = utc_date()
    counts: dict[str, int] = {}
    for filename, disposition, default_reason in RECORDED:
        selected = [f for f in rows if f.disposition == disposition]
        if not selected:
            continue
        path = owner / filename
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        written = 0
        with path.open("a", encoding="utf-8") as handle:
            for finding in selected:
                if identity(finding) in existing:
                    continue
                handle.write(line(finding, stamp, default_reason))
                written += 1
        counts[filename] = written
    return counts


def total_bytes(review_dir: Path, personas: list[str], suffix: str) -> int:
    """The summed size of every `<persona><suffix>` in the run directory, missing files as zero."""
    return sum((review_dir / f"{persona}{suffix}").stat().st_size for persona in personas if (review_dir / f"{persona}{suffix}").is_file())


def measured_personas(review_dir: Path) -> list[str]:
    """The personas this run actually wrote a package for, in canonical order.

    Derived from the directory rather than from `--personas`: a persist that names a subset would
    otherwise record one package's bytes as the run's cost, and `shared_prefix=0` for a run whose
    head is in fact shared, which is indistinguishable from a head that diverges at byte 0.

    `explorer` is dispatched by hand and never gets a lens package, so it is excluded — the same
    rule `assemble_inputs.reviewer_personas` applies to the same registry.
    """
    lenses = [persona for persona in PERSONAS if persona != "explorer"]
    return [persona for persona in canonical_personas(lenses, split_commas=False) if (review_dir / f"{persona}.in.md").is_file()]


def shared_prefix(review_dir: Path, personas: list[str]) -> int:
    """The longest byte prefix common to every `<persona>.in.md`, or 0 with fewer than two."""
    return common_prefix([(review_dir / f"{persona}.in.md").read_bytes() for persona in personas if (review_dir / f"{persona}.in.md").is_file()])


def common_prefix(texts: list[bytes]) -> int:
    """The length of the longest byte prefix common to every text, or 0 with fewer than two."""
    return len(os.path.commonprefix(texts)) if len(texts) >= 2 else 0  # noqa: PLR2004 - a prefix is shared by two


def cost_line(review_dir: Path, personas: list[str], mapped: bool) -> str:
    """What the run cost, as one METRIC payload, so a later run can be compared with it.

    `run=` carries the review directory's name, which is its timestamp: it is what lets a later
    aggregate tell one review from a re-persist of the same packages.
    """
    return (
        f"review run={review_dir.name} "
        f"in_bytes={total_bytes(review_dir, personas, '.in.md')} "
        f"out_bytes={total_bytes(review_dir, personas, '.out.md')} "
        f"personas={len(personas)} "
        f"shared_prefix={shared_prefix(review_dir, personas)} "
        f"mapped={1 if mapped else 0}"
    )


def record_cost(owner: Path | None, review_dir: Path, mapped: bool) -> str:
    """Append the cost line through `task_progress.append_metric`; "" when the run has no task directory.

    `owner` is the task directory `persist` already resolved, so the `.task-id`-versus-`SPEC.md`
    question is answered once, and a review that fell back to a temp path still records its cost
    because its owner came from the caller rather than from parent links. `append_metric` is the one
    METRIC writer (`crew-tool.py task-log` calls it too). Nothing here may fail a review that already
    persisted, so a rejected payload or a failed write is reported and swallowed.
    """
    if owner is None or not owner.is_dir():
        return ""
    personas = measured_personas(review_dir)
    if not personas:
        return ""
    payload = cost_line(review_dir, personas, mapped)
    if has_metric(owner, "review", run=review_dir.name):
        return payload
    try:
        append_metric(owner, payload)
    except (OSError, ValueError) as error:
        print(f"warning: cost metric not recorded: {error}", file=sys.stderr)
    return payload


def journals(review_dir: Path) -> list[Path]:
    """Every journal one review directory can own, without duplicates."""
    candidates = [review_dir / JOURNAL, review_dir.parent / JOURNAL]
    return [path for index, path in enumerate(candidates) if path not in candidates[:index]]


def read_journal(path: Path) -> list[dict]:
    """The parseable records of one journal; a damaged line is skipped, never guessed at."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    records: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and isinstance(record.get("fingerprint"), str):
            records.append(record)
    return records


def owner(path: Path, record: dict) -> Path:
    """The review directory a record attributes itself to, resolved.

    `outcome --review-dir .` records the literal `.`, so a relative value is resolved against the
    journal holding it rather than against whoever reads the journal later.
    """
    named = Path(str(record.get("review_dir") or ".")).expanduser()
    return named.resolve() if named.is_absolute() else (path.parent / named).resolve()


def decisions(review_dir: Path) -> dict[str, dict]:
    """Fingerprint → its record for one review directory, the last record winning.

    Last wins because append-only position encodes sequence and an outcome can change: a `deferred`
    fix applied in a later pass is `fixed`, and the earlier line is history rather than truth. The
    task-level journal holds every review of the task, so a record counts only for the review it names.
    """
    target = review_dir.resolve()
    found: dict[str, dict] = {}
    for path in journals(review_dir):
        for record in read_journal(path):
            value = str(record.get("outcome") or "").strip().lower()
            if value and owner(path, record) == target:
                found[record["fingerprint"]] = {**record, "outcome": value}
    return found


def decided(review_dir: Path) -> dict[str, str]:
    """Fingerprint → outcome for one review directory."""
    return {fingerprint: record["outcome"] for fingerprint, record in decisions(review_dir).items()}


def summary(review_dir: Path) -> dict:
    """What one review recorded: counts per outcome and the fingerprints behind them."""
    outcomes = decided(review_dir)
    counts: dict[str, int] = {}
    for value in outcomes.values():
        counts[value] = counts.get(value, 0) + 1
    return {"recorded": len(outcomes), "outcomes": dict(sorted(counts.items())), "fingerprints": sorted(outcomes)}


def missing(review_dir: Path, acted: list[str]) -> list[str]:
    """The acted fingerprints with no recorded outcome, so a summary can fail instead of claim.

    `acted` is what the run applied or rejected. Nothing else needs an outcome: a nit left alone is
    a decision the run did not make, and demanding one for every finding would block a commit on
    polish nobody classified.
    """
    outcomes = decided(review_dir)
    return [fingerprint for fingerprint in acted if fingerprint not in outcomes]


def unhandled(review_dir: Path) -> list[str]:
    """Each adversarial finding stamped `uncapped` (blocking or attention as raised, whatever its label now) the review
    neither emitted nor has an outcome for, as `title [fingerprint]`; a probe's refutation settles one, and a
    pre-existing one deferred to DEFERRED.md never holds. A review written before the stamp holds on the label alone.
    Raises OSError or ValueError when `consolidation.json` is missing or holds no findings list."""
    path = review_dir / "consolidation.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    findings = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise ValueError(f"{path} holds no findings list")
    outcomes = decided(review_dir)
    return [
        f"{f.get('title')} [{f.get('fingerprint')}]"
        for f in findings
        if "adversarial" in f.get("persona", [])
        and (f.get("uncapped") or f.get("label") in ACTED_LABELS)
        and f.get("disposition") not in (*EMITTED, "merged", "defer")
        and f.get("probe") != "refuted"
        and f.get("fingerprint") not in outcomes
    ]


def ship_hold(review_dir: Path) -> str:
    """Why ship waits on this review: it has no `consolidation.json`, or `unhandled` findings, each named with the
    directory an outcome is recorded against; "" when none. Raises OSError or ValueError on an unreadable file."""
    if not (review_dir / "consolidation.json").is_file():
        return f"the latest review {review_dir} has no consolidation.json; finish that review or run a new one"
    open_findings = unhandled(review_dir)
    if not open_findings:
        return ""
    listed = "".join(f"\n- {finding}" for finding in open_findings)
    return (
        f"the latest review {review_dir} neither emitted nor recorded an outcome for:{listed}\n"
        "Decide each like an emitted finding and record it with crew_review_record_outcome (that review_dir and fingerprint): "
        "fixed when the fix round fixed it, deferred with a reason when it is left for later, rejected when it is wrong."
    )


@dataclass
class Outcome:
    """One decision on a finding, as the journal records it; `confidence`/`confidence_from` a settled score move."""

    review_dir: Path
    fingerprint: str
    persona: str
    label: str
    outcome: str
    reason: str
    memory_id: list[str] = field(default_factory=list)
    confidence: int | None = None
    confidence_from: int | None = None
    validation: str | None = None
    probe: str | None = None


def append_outcome(args: Outcome) -> dict:
    """Append one audit record for a decision, carrying the score it was made under; the record written."""
    for value, allowed, flag in ((args.label, LABELS, "label"), (args.outcome, OUTCOMES, "outcome"), (args.probe, {None, *PROBE_OUTCOMES}, "probe")):
        if value not in allowed:
            raise ValueError(f"--{flag} {value!r} is not one of {sorted(map(str, allowed - {None}))}")
    record = {
        "ts": utc_iso(),
        "review_dir": str(args.review_dir),
        "fingerprint": args.fingerprint,
        "persona": canonical_personas(args.persona),
        "label": args.label,
        "outcome": args.outcome,
        "reason": args.reason,
        "memory_ids": args.memory_id,
    }
    record.update(score_move(args))
    target = args.review_dir.parent / JOURNAL
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    return record


@dataclass(frozen=True)
class Run:
    """One run of the ledger, its lines merged; times in POSIX seconds, `outcome` and `report` empty until it ends;
    `steps` its step ids and `completed` those done, in the order they were. A review's `id` is its directory, a
    resolve's the `resolve owner/repo#N@<stamp>-<hex>` a threads read returns, a close's its `closes.jsonl` id, with
    the threads it replied to (`completed`) and its summary comment (`report`)."""

    id: str
    started: float
    last_moved: float
    kind: str = ""
    mode: str = ""
    target: str = ""
    task: str = ""
    outcome: str = ""
    report: str = ""
    steps: tuple[str, ...] = ()
    completed: tuple[str, ...] = ()


def ledger() -> Path:
    return Path.home() / ".agent" / "state" / "runs.jsonl"


def append_run(run_id: str, event: str, **values: str | list[str]) -> None:
    """Append one line (`event` is `start`, `steps` or `end`); a write that fails never fails the run it records.
    `task_gc` prunes lines by their `at` stamp after `sessions_days`: telemetry, never a record a command depends on."""
    line, path = json.dumps({"at": utc_stamp(), "id": run_id, "event": event, **values}, separators=(",", ":")), ledger()
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def read_runs(path: Path | None = None) -> list[Run]:
    """Each run once, its lines merged in file order, oldest first; `completed` adds up across lines."""
    merged: dict[str, dict] = {}
    try:
        lines = (path or ledger()).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("id"):
            run = merged.setdefault(record["id"], {"started": record.get("at", ""), "completed": []})
            done = run["completed"] + [step for step in ids(record.pop("completed", [])) if step not in run["completed"]]
            run.update(record, completed=done)
    return [run_of(record) for record in merged.values()]


def ledger_target(top: Path | None, repo: str = "", pr: int = 0) -> str:
    """The target key of a review (its ledger line and `run.json`) or a close: a self review's resolved checkout path;
    a PR's `repo#pr`, case-folded."""
    return str(top.resolve()) if top is not None else f"{repo}#{pr}".casefold()


def ids(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def run_of(record: dict) -> Run:
    """The `Run` of one run's merged lines."""
    text = {item.name: str(record.get(item.name, "")) for item in fields(Run) if item.default == ""}
    steps, completed = tuple(ids(record.get("steps"))), tuple(record["completed"])
    return Run(record["id"], seconds(record["started"]), last_moved(record["id"], record.get("at", "")), **text, steps=steps, completed=completed)


def seconds(stamp: str) -> float:
    parsed = parse_stamp(stamp)
    return parsed.timestamp() if parsed else 0.0


def last_moved(run_id: str, at: str) -> float:
    """The newest of the run's last line and the top-level entries of its review directory (an id that is a path)."""
    try:
        changed = [entry.stat().st_mtime for entry in os.scandir(run_id)] if Path(run_id).is_absolute() else []
    except OSError:  # no such directory, or an entry renamed away while it was read
        changed = []
    return max([seconds(at), *changed])


def open_run(prefix: str) -> str:
    """The id of the newest run started as `<prefix>@<stamp>`, for its end line; `prefix` when none was."""
    ids = [run.id for run in read_runs() if run.id.startswith(prefix + "@")]
    return ids[-1] if ids else prefix
