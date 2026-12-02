"""Reconcile immutable builder evidence into the owning task's SPEC.md.

Claims fail closed: the saved report, current spec, finalized verification result and checkout
must still identify the same inputs.  A small durable journal makes retries idempotent.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from crew.core.replies import BuildReport, CriterionEvidence, TaskEvidence, parse
from crew.core.task.spec_meta import runnable
from crew.core.task.task_artifacts import criteria as unchecked_criteria
from crew.core.task.task_prepare import tasks
from crew.core.task.task_verify_env import tree_key
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write
from crew.lib.git import head_sha, run_git, toplevel

JOURNAL = "reconcile.json"
LOCK = ".reconcile.lock"
VERIFY_DECLARATION = re.compile(r"^\s*-\s+verify:\s*(.*)$", re.IGNORECASE)


@dataclass(frozen=True)
class Decision:
    identity: str
    accepted: bool
    reason: str
    command: str = ""


@dataclass(frozen=True)
class Reconciliation:
    applied: bool
    decisions: list[Decision]
    recovered: bool = False


def digest(value: bytes | str) -> str:
    """The stable SHA-256 identity of bytes, or UTF-8 text."""
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def gates_digest(path: Path) -> str:
    """The canonical digest of a final verification result."""
    try:
        return digest(json.dumps(json.loads(path.read_text(encoding="utf-8")), sort_keys=True, separators=(",", ":")))
    except (OSError, ValueError, TypeError) as error:
        raise ToolError("failed", f"cannot read finalized verification results: {error}", "gates") from None


def final_gates(path: Path) -> dict | None:
    """The complete successful verification result, or None."""
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        if (
            result.get("state") == "done"
            and result.get("verified") is True
            and result.get("partial") is False
            and result.get("verdict_exit") == 0
            and all(gate.get("exit") == 0 for gate in result.get("gates", []))
            and isinstance(result.get("head_sha"), str)
            and isinstance(result.get("content_tree_digest"), str)
        ):
            return result
    except (OSError, ValueError, AttributeError):
        pass
    return None


def verification_command(block: str) -> str:
    """The one declared machine-runnable `verify:` command in a task or criterion block."""
    lines = block.splitlines()
    found = []
    for index, line in enumerate(lines):
        declaration = VERIFY_DECLARATION.match(line)
        if declaration is None:
            continue
        value = declaration.group(1).strip()
        if not value and index + 1 < len(lines):
            value = lines[index + 1].strip()
        if value.startswith("`") and value.endswith("`"):
            value = value[1:-1].strip()
        found.append(value)
    return found[0] if len(found) == 1 and runnable(found[0]) else ""


def criteria(spec: str) -> list[tuple[str, str]]:
    """`(sha256, block)` for currently unchecked acceptance criteria."""
    return [(digest(block.removeprefix("- [ ] ")), block) for block, _, _ in unchecked_criteria(spec)[0]]


def report_evidence(report: BuildReport) -> list[TaskEvidence | CriterionEvidence]:
    """Every requested checkbox claim in report order."""
    return [*report.task_evidence, *report.criterion_evidence]


def item_map(spec: str) -> dict[str, tuple[str, str]]:
    """Claim identity to its checklist block and declared verification command."""
    found: dict[str, list[tuple[str, str]]] = {}
    for ident, _, block in tasks(spec)[0]:
        key = f"task:{ident}"
        found.setdefault(key, []).append((block, verification_command(block)))
    for ident, block in criteria(spec):
        key = f"criterion:{ident}"
        found.setdefault(key, []).append((block, verification_command(block)))
    return {key: values[0] if len(values) == 1 else ("", "") for key, values in found.items()}


def identity(evidence: TaskEvidence | CriterionEvidence) -> str:
    """The namespaced key preventing a task ID from colliding with a criterion hash."""
    return f"task:{evidence.task_id}" if isinstance(evidence, TaskEvidence) else f"criterion:{evidence.criterion_hash}"


def binding_problem(evidence: TaskEvidence | CriterionEvidence, key: str, items: dict[str, tuple[str, str]], spec_digest: str, repo: Path, gates: Path) -> str:
    """The first immutable binding mismatch for one claim, otherwise empty."""
    block = items.get(key)
    if block is None or not block[0]:
        return "identity does not resolve exactly once in SPEC.md"
    if evidence.spec_digest != spec_digest:
        return "SPEC.md digest changed"
    finalized = final_gates(gates)
    if finalized is None:
        return "verification result is incomplete or not finalized"
    if evidence.gates_digest != gates_digest(gates):
        return "verification-results digest changed"
    if evidence.head_sha != finalized["head_sha"]:
        return "verification result HEAD differs"
    if evidence.tree_digest != finalized["content_tree_digest"]:
        return "verification result content tree differs"
    if evidence.head_sha != head_sha(repo):
        return "checkout HEAD changed"
    if evidence.tree_digest != tree_key(repo):
        return "checkout content tree changed"
    if not block[1]:
        return "item has no machine-runnable verify command"
    if evidence.verify != block[1]:
        return "declared verify command differs"
    return ""


@contextmanager
def locked(task_dir: Path) -> Iterator[None]:
    """Hold the task-scoped reconciliation lock until the transaction is durable."""
    with (task_dir / LOCK).open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def load_report(task_dir: Path) -> tuple[str, BuildReport]:
    """The saved valid builder report and its digest."""
    path = task_dir / "REPORT.md"
    try:
        text = path.read_text(encoding="utf-8")
        return digest(text), parse(text, "crew-builder")
    except (OSError, ValueError) as error:
        raise ToolError("unavailable", f"cannot load saved builder report: {error}", "report") from None


def hydrate_snapshot(repo: Path, snapshot: Path, scratch: Path) -> None:
    """Apply the bound checkout's tracked and untracked content to its detached HEAD snapshot."""
    patch = scratch / "content.patch"
    patch.write_text(run_git(repo, ["diff", "HEAD", "--binary"]).stdout, encoding="utf-8")
    if patch.stat().st_size:
        run_git(snapshot, ["apply", "--binary", str(patch)])
    for name in run_git(repo, ["ls-files", "--others", "--exclude-standard"]).stdout.splitlines():
        source, target = repo / name, snapshot / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            target.symlink_to(source.readlink())
        else:
            shutil.copy2(source, target, follow_symlinks=False)


def run_claims(repo: Path, head: str, commands: list[str]) -> list[Decision]:
    """Run declared commands in an isolated copy of the bound implementation content."""
    with tempfile.TemporaryDirectory(prefix="crew-reconcile-") as scratch:
        decisions = []
        for index, command in enumerate(commands):
            snapshot = Path(scratch) / f"checkout-{index}"
            run_git(repo, ["worktree", "add", "--detach", str(snapshot), head])
            try:
                hydrate_snapshot(repo, snapshot, Path(scratch))
                done = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", command], cwd=snapshot, capture_output=True, text=True)
                decisions.append(Decision(command, done.returncode == 0, "" if done.returncode == 0 else f"verify command exited {done.returncode}", command))
            finally:
                run_git(repo, ["worktree", "remove", "--force", str(snapshot)], check=False)
                shutil.rmtree(snapshot, ignore_errors=True)
        return decisions


def updated_spec(spec: str, accepted: set[str]) -> str:
    """Tick only accepted top-level tasks and acceptance criteria."""
    changed = spec
    task_start = changed.index("## Tasks")
    cursor = task_start
    for ident, _, block in tasks(spec)[0]:
        line = block.splitlines()[0]
        start = changed.index(line, cursor)
        cursor = start + len(block)
        if f"task:{ident}" in accepted:
            changed = changed[:start] + line.replace("- [ ]", "- [x]", 1) + changed[start + len(line) :]
    for ident, block in criteria(spec):
        if f"criterion:{ident}" in accepted:
            changed = changed.replace(block.splitlines()[0], block.splitlines()[0].replace("- [ ]", "- [x]", 1), 1)
    return changed


def evidence_digest(report: BuildReport) -> str:
    """The canonical digest of exactly the checkbox claims a report requests."""
    return digest(json.dumps([asdict(item) for item in report_evidence(report)], sort_keys=True, separators=(",", ":")))


def recovered_decisions(prior: dict) -> list[Decision]:
    """The durable per-claim decisions from a prepared or committed journal."""
    return [Decision(**row) for row in prior.get("decisions", [])]


def recover_prepared(
    prior: dict,
    report_digest: str,
    claims_digest: str,
    spec: str,
    evidence: list[TaskEvidence | CriterionEvidence],
    items: dict[str, tuple[str, str]],
    repo: Path,
    gates: Path,
    journal: Path,
) -> Reconciliation | None:
    """Commit a prepared transaction without rerunning commands, or reject a conflicting one."""
    if prior.get("state") != "prepared" or prior.get("report_digest") != report_digest or prior.get("evidence_digest") != claims_digest:
        return None
    decisions = recovered_decisions(prior)
    current = digest(spec)
    if current == prior.get("spec_after"):
        atomic_write(journal, json.dumps({**prior, "state": "committed"}, indent=2) + "\n")
        return Reconciliation(True, decisions, True)
    if current != prior.get("spec_before"):
        return Reconciliation(False, [Decision(item.identity, False, "prepared journal conflicts with current SPEC.md", item.command) for item in decisions])
    if not decisions or not all(item.accepted for item in decisions):
        return Reconciliation(False, decisions)
    if any(binding_problem(item, identity(item), items, current, repo, gates) for item in evidence):
        return Reconciliation(False, [Decision(item.identity, False, "authoritative bindings changed", item.command) for item in decisions])
    replacement = updated_spec(spec, {item.identity for item in decisions})
    if digest(replacement) != prior.get("spec_after"):
        return Reconciliation(False, [Decision(item.identity, False, "prepared SPEC.md replacement changed", item.command) for item in decisions])
    atomic_write(journal.parent / "SPEC.md", replacement)
    atomic_write(journal, json.dumps({**prior, "state": "committed"}, indent=2) + "\n")
    return Reconciliation(True, decisions, True)


def reconcile(task_dir: Path, repo: Path) -> Reconciliation:
    """Validate a saved report and atomically apply all evidence-backed checkbox claims."""
    repo = toplevel(repo)
    gates = task_dir / "gates.json"
    with locked(task_dir):
        report_digest, report = load_report(task_dir)
        claims_digest = evidence_digest(report)
        journal = task_dir / JOURNAL
        prior = json.loads(journal.read_text(encoding="utf-8")) if journal.is_file() else {}
        if prior.get("state") == "committed" and prior.get("report_digest") == report_digest and prior.get("evidence_digest") == claims_digest:
            return Reconciliation(True, recovered_decisions(prior), True)
        spec_path = task_dir / "SPEC.md"
        spec = spec_path.read_text(encoding="utf-8")
        initial = digest(spec)
        items = item_map(spec)
        evidence = report_evidence(report)
        recovered = recover_prepared(prior, report_digest, claims_digest, spec, evidence, items, repo, gates, journal)
        if recovered is not None:
            return recovered
        preflight = [
            Decision(identity(item), not (reason := binding_problem(item, identity(item), items, initial, repo, gates)), reason, item.verify)
            for item in evidence
        ]
        if not evidence or not all(item.accepted for item in preflight):
            return Reconciliation(False, preflight)
        results = run_claims(repo, evidence[0].head_sha, [item.command for item in preflight])
        decisions = [Decision(check.identity, result.accepted, result.reason, check.command) for check, result in zip(preflight, results, strict=True)]
        if not all(item.accepted for item in decisions):
            return Reconciliation(False, decisions)
        if digest(spec_path.read_text(encoding="utf-8")) != initial or any(
            binding_problem(item, identity(item), items, initial, repo, gates) for item in evidence
        ):
            return Reconciliation(False, [Decision(item.identity, False, "authoritative bindings changed", item.command) for item in decisions])
        replacement = updated_spec(spec, {item.identity for item in decisions})
        prepared = {
            "state": "prepared",
            "report_digest": report_digest,
            "evidence_digest": claims_digest,
            "spec_before": initial,
            "spec_after": digest(replacement),
            "decisions": [asdict(item) for item in decisions],
            "command_results": [asdict(item) for item in decisions],
        }
        atomic_write(journal, json.dumps(prepared, indent=2) + "\n")
        atomic_write(spec_path, replacement)
        atomic_write(journal, json.dumps({**prepared, "state": "committed"}, indent=2) + "\n")
        return Reconciliation(True, decisions)
