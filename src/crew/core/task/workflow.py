"""The build workflow controller: the one module that moves a build through its steps and writes `scope`, `worker` and `report`.

`start` records the scope and its worker in `<task dir>/.task-id` (`workflow_state`), `save_report` is the one writer of
`REPORT.md`, and `complete` saves the builder's reply, ticks the completed tasks in SPEC.md and records the outcome. It
runs no process: it prints the narrowed `tests.unit` command (only the test files the build changed) for the main
session's shell, and ticks the met criteria once `verified=true` says that command passed.
"""

from __future__ import annotations

import hashlib
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path

from crew.core.replies import BuildReport, ReplyError, parse, problem
from crew.core.task.spec_meta import lenient_meta, runnable
from crew.core.task.task_progress import BUILDER_REPORT, append_metric
from crew.core.task.task_usage import is_task
from crew.core.task.workflow_state import WORKER_STALE_SECONDS, ReportStatus, ScopeStatus, read, update, worker_running
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write, utc_stamp
from crew.lib.git import GitError, base_ref, changed_paths, output
from crew.lib.markdown import render_round_trip, sections

__all__ = ["BUILDER", "Completion", "complete", "save_report", "start", "worker_running"]

REPORT_HEADING = "## Implementation Report"
BUILDER = "crew-builder"
UNSAVED = "no report saved: "
VERIFY_MARK = " — verify:"
VERIFY = re.compile(r"verify:[ \t]*\n?[ \t]*(`[^`\n]+`)?", re.IGNORECASE)
TEST_FILE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.(py|go)|[^/]+\.(test|spec)\.[cm]?[jt]sx?)$")
CHECKBOX = re.compile(r"^- \[[ xX]\] ")


@dataclass
class Item:
    """One checklist item `complete` may tick: a task or an acceptance criterion."""

    id: str
    label: str
    inspect: bool  # its `verify:` is not a command, so only the main session ticks it
    first_line: str
    cites: set[str] = field(default_factory=set)


@dataclass
class Completion:
    """`complete`'s answer: the saved report, one line per item, the ids ticked now, those still open, and the next move."""

    saved: str
    lines: list[str]
    ticked: list[str]
    open: list[str]
    next: str = ""
    run: str = ""  # the narrowed `tests.unit` command the main session still has to run before `verified=true`


def commits_ahead(tree: Path) -> int:
    """The commits `tree`'s branch holds beyond its base; 0 when the base cannot be resolved."""
    try:
        return int(output(tree, ["rev-list", "--count", f"{base_ref(tree)}..HEAD"]).strip() or 0)
    except (GitError, ValueError):
        return 0


def start(task_dir: str | Path, scope: list[str], worker: dict, whole: bool = True, unticked: list[str] | None = None, now: float | None = None) -> list[str]:
    """Record `scope` (task ids) as running under `worker` (`tree`, `harness`, `agent_id`), and answer the warnings.

    A `running` scope with a live worker is refused; a dead worker's is overwritten. A whole-scope dispatch (`whole`, no ids named) over commits already
    on the task branch is refused: the scope names the `unticked` ids instead, which is accepted over them."""
    directory, moment = Path(task_dir), time.time() if now is None else now
    tree = Path(str(worker.get("tree") or ""))
    ahead = commits_ahead(tree) if tree.is_dir() else 0
    open_ids = " ".join(unticked or scope)
    if whole and ahead and scope:
        raise ToolError(
            "refused",
            f"{ahead} commit(s) are already on the task branch of {tree}: a whole-scope dispatch would redo them",
            "start",
            f"pass tasks=[{open_ids}] (the unticked ids, or a subset of them)",
            1,
        )
    warnings = [f"{ahead} commit(s) already on the task branch"] if ahead else []

    def record(state: dict) -> None:
        if worker_running(directory, moment):
            raise ToolError(
                "refused",
                f"a worker is already running on {directory.name}",
                "start",
                f"call complete once it finishes, or wait for the {WORKER_STALE_SECONDS // 3600}-hour expiry",
                1,
            )
        state["scope"] = {"status": ScopeStatus.RUNNING.value, "tasks": list(scope)}
        state["worker"] = {"agent_id": "", "harness": "", **worker, "started": moment}
        state["report"] = {"status": ReportStatus.NONE.value}

    if scope:
        update(directory, record)
    return warnings


def save_report(task_dir: Path, reply: str, harness: str = "main-session", agent_id: str = "", model: str | None = None) -> str:
    """Save the report part of `reply` as REPORT.md, the one line saying what happened. A reply with no
    `## Implementation Report` heading, no valid `crew-reply` block, or for no task is refused (`no report saved: why`)."""
    parts = sections(reply)
    start_at = next((index for index, part in enumerate(parts) if part.heading.rstrip() == REPORT_HEADING), None)
    if start_at is None:
        return UNSAVED + f"the reply has no `{REPORT_HEADING}` heading"
    if not is_task(task_dir):
        return UNSAVED + f"{task_dir} is not a task directory under ~/.agent/tasks"
    text = render_round_trip(parts[start_at:]).rstrip() + "\n"
    wrong = problem(text, BUILDER)
    if wrong:
        return UNSAVED + f"the reply has no valid crew-reply block ({wrong})"
    digest = hashlib.sha256(text.encode()).hexdigest()
    try:
        before = read(task_dir).get("report", {}).get("sha256")
    except ToolError:
        before = None  # no record yet: `update` below starts one
    new = before != digest
    atomic_write(task_dir / "REPORT.md", text)
    saved = {
        "status": ReportStatus.SAVED.value,
        "sha256": digest,
        "harness": harness,
        "agent_id": agent_id or None,
        "model": model or None,
        "time": utc_stamp(),
    }
    update(task_dir, lambda state: state.update(report=saved))
    if new:
        append_metric(task_dir, " ".join([BUILDER_REPORT, *([f"agent_id={agent_id}"] if agent_id else []), "part=final"]))
    return f"saved {task_dir / 'REPORT.md'}"


def key_of(text: str) -> str:
    """A criterion's match key: its text before the first ` — verify:` outside backticks, whitespace folded (a line break
    before `verify:` included), with no checkbox."""
    folded = " ".join(CHECKBOX.sub("", text.strip()).split())
    for found in re.finditer(re.escape(VERIFY_MARK), folded):
        if folded.count("`", 0, found.start()) % 2 == 0:
            return folded[: found.start()]
    return folded


def command_of(block: str) -> str:
    """The one backticked command a `verify:` declaration opens with; "" for `inspect…` or any prose check."""
    found = VERIFY.search(block)
    command = (found.group(1) or "").strip("`").strip() if found else ""
    return command if runnable(command) else ""


def item_id(label: str) -> str:
    return "C" + hashlib.sha256(key_of(label).encode()).hexdigest()[:6]


def items_of(spec: str) -> tuple[list[Item], list[Item], set[str]]:
    """`(open tasks, open criteria, every open task id)` of the spec, each with its verify command."""
    from crew.core.task.task_artifacts import criteria  # deferred: the capture hook never loads the prepare stack
    from crew.core.task.task_prepare import tasks

    found, _ = tasks(spec)
    open_tasks = [Item(ident, key_of(block.splitlines()[0]), False, block.splitlines()[0]) for ident, done, block in found if not done]
    open_criteria = [Item(item_id(item), key_of(item), not command_of(item), item.splitlines()[0], cites) for item, _, cites in criteria(spec)[0]]
    return open_tasks, open_criteria, {item.id for item in open_tasks}


def ticked_text(spec: str, item: Item) -> str:
    """`spec` with `item`'s checkbox ticked."""
    lines = spec.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.rstrip("\r\n") == item.first_line:
            lines[index] = line.replace("- [ ]", "- [x]", 1)
            break
    return "".join(lines)


def tick(task_dir: Path, item: Item) -> None:
    path = task_dir / "SPEC.md"
    atomic_write(path, ticked_text(path.read_text(encoding="utf-8"), item))


@dataclass
class Plan:
    """What one `complete` call may tick: the report, the open items, and the ids the main session vouched for."""

    report: BuildReport
    tasks: list[Item]
    criteria: list[Item]
    open_ids: set[str]
    inspected: set[str]
    verified: bool


def deferral(plan: Plan, item: Item) -> str:
    """The later task ids a criterion cites that the report has not completed: it waits on them."""
    return " ".join(sorted(item.cites & plan.open_ids - set(plan.report.completed)))


def sort_out(task_dir: Path, plan: Plan) -> tuple[list[Item], list[str], list[str], list[str]]:
    """`(items to settle, lines, ids ticked now, ids left open)`: the reported tasks and criteria, minus a
    criterion that waits on a task not yet completed or whose check is `inspect` (named, never ticked here). It writes
    SPEC.md: a criterion in `inspected` is ticked here, only when its check is `inspect`; any other id is named as refused."""
    met = {key_of(each) for each in plan.report.criteria}
    ready, lines, ticked, left = [item for item in plan.tasks if item.id in plan.report.completed], [], [], []
    inspectable = {item.id for item in plan.criteria if item.inspect}
    lines += [f"{ident} refused: not an open criterion whose check is `inspect`, not ticked" for ident in sorted(plan.inspected - inspectable)]
    for item in plan.criteria:
        if item.id in plan.inspected and item.inspect:
            tick(task_dir, item)
            ticked.append(item.id)
            lines.append(f"{item.id} inspected, ticked: {item.label[:70]}")
        elif item.label not in met:
            continue
        elif waits := deferral(plan, item):
            left.append(item.id)
            lines.append(f"{item.id} deferred until {waits} is completed: {item.label[:70]}")
        elif item.inspect:
            left.append(item.id)
            lines.append(f"{item.id} inspect: not run; the main session ticks it with complete(inspected=[{item.id}]): {item.label[:70]}")
        else:
            ready.append(item)
    return ready, lines, ticked, left


def changed_tests(commands: tuple[str, ...], root: Path) -> tuple[str, ...]:
    """The one command `tests.unit` leaves for the build: each command keeps only the test files the build's diff against
    its base changed or added, and is dropped when none remain; a command naming no test file is the PR CI's. A diff that
    cannot be read runs `commands` whole."""
    try:
        changed = set(changed_paths(root, base_ref(root)))
    except GitError:
        return commands
    kept = []
    for command in commands:
        try:
            words = shlex.split(command)
        except ValueError:
            kept.append(command)
            continue
        if "cd" in words:  # its test paths are relative to another directory: never narrowed or dropped
            kept.append(command)
            continue
        tests = [word for word in words if TEST_FILE.search(word)]
        unchanged = [word for word in tests if word.removeprefix("./") not in changed]
        if len(unchanged) < len(tests):
            for word in unchanged:
                command = re.sub(rf"\s+{re.escape(word)}(?!\S)", "", command)
            kept.append(command)
    return (" && ".join(kept),) if kept else ()


def settle(task_dir: Path, plan: Plan, ready: list[Item], commands: tuple[str, ...]) -> tuple[list[str], list[str], list[str], str]:
    """`(ids ticked, ids left open, lines, command to run)` for `ready`: a completed task ticks on the report; a met
    criterion ticks when there is no command to run or the main session passed `verified`, else it stays open."""
    ticked, left, lines = [], [], []
    command = commands[0] if commands else ""
    if command and not plan.verified:
        lines.append(f"run: {command}")
    elif not command:
        lines.append("no tests.unit test file changed: criteria ticked on the report; the PR's CI runs the rest")
    for item in ready:
        if item in plan.tasks or not command or plan.verified:
            tick(task_dir, item)
            ticked.append(item.id)
        else:
            left.append(item.id)
    return ticked, left, lines, "" if plan.verified else command


def unmatched(plan: Plan) -> list[str]:
    """The reported task ids and criteria that match no open item of the spec: named, never ticked."""
    keys = {item.label for item in plan.criteria}
    lost = [f"{ident} is not an open task" for ident in plan.report.completed if ident not in plan.open_ids]
    return lost + [f"unmatched criterion, not ticked: {met[:80]}" for met in plan.report.criteria if key_of(met) not in keys]


def load_report(task_dir: Path) -> BuildReport:
    try:
        return parse((task_dir / "REPORT.md").read_text(encoding="utf-8"), BUILDER)
    except (OSError, ReplyError) as error:
        raise ToolError("unavailable", f"cannot read the saved builder report: {error}", "report", "save the builder's reply first") from error


def fail_scope(directory: Path) -> None:
    """A refusal before `finish` leaves no scope `running`: it would block a re-dispatch and keep the worker-tree guard denying."""

    def mark(state: dict) -> None:
        scope = state.get("scope")
        if isinstance(scope, dict) and scope.get("status") == ScopeStatus.RUNNING:
            scope["status"] = ScopeStatus.FAILED.value

    update(directory, mark)


def complete(task_dir: str | Path, reply: str = "", repo: str | Path | None = None, inspected: list[str] | None = None, verified: bool = False) -> Completion:
    """Save `reply` (else read REPORT.md), tick the completed tasks, print the `tests.unit` command, record the status.

    It runs no process. A met criterion ticks once `verified` says the printed command passed in the main session (at
    once when there is none), never on its own `verify:`; a criterion citing a task not yet completed waits, and
    `inspected` ticks criteria whose check is `inspect`."""
    directory = Path(task_dir)
    saved = save_report(directory, reply) if reply else ""
    if saved.startswith(UNSAVED):
        fail_scope(directory)
        raise ToolError("refused", saved, "save", "the reply must hold `## Implementation Report` and one crew-reply block")
    report = load_report(directory)
    tree = str(repo or read(directory).get("worker", {}).get("tree") or "")
    if not tree:
        fail_scope(directory)
        raise ToolError("refused", "the task record has no worker tree and no repo was passed", "complete", "pass repo=<the checkout the build ran in>", 1)
    root = Path(tree)
    try:
        inside = root.is_dir() and output(root, ["rev-parse", "--is-inside-work-tree"]).strip() == "true"
    except GitError:
        inside = False
    if not inside:
        fail_scope(directory)
        raise ToolError("refused", f"{root} is not a git work tree", "complete", "pass repo=<the checkout the build ran in>", 1)
    spec = (directory / "SPEC.md").read_text(encoding="utf-8")
    open_tasks, open_criteria, open_ids = items_of(spec)
    plan = Plan(report, open_tasks, open_criteria, open_ids, set(inspected or []), verified)
    lines: list[str] = []
    ticked: list[str] = []
    left: list[str] = []
    run = ""
    try:
        ready, lines, ticked, left = sort_out(directory, plan)
        if ready:
            commands = changed_tests(tuple(command for command in lenient_meta(spec).tests.get("unit", ()) if runnable(command)), root)
            done, rest, said, run = settle(directory, plan, ready, commands)
            ticked += done
            left += rest
            lines += said
    except (OSError, GitError) as error:
        lines.append(f"the ticking could not finish: {error}; nothing more ticked")
        left += [item.id for item in plan.tasks if item.id in report.completed and item.id not in ticked and item.id not in left]
    lines += unmatched(plan)
    return finish(directory, plan, Completion(saved or f"report {directory / 'REPORT.md'}", lines, ticked, left, run=run))  # always: the scope leaves `running`


def finish(directory: Path, plan: Plan, answer: Completion) -> Completion:
    """Record the scope and report status, and name the next move: the exact re-dispatch for what is still open."""
    scope = read(directory).get("scope", {}).get("tasks") or [item.id for item in plan.tasks]
    remaining = [item.id for item in plan.tasks if item.id in scope and item.id not in answer.ticked]
    failed = plan.report.status == "failed" or bool(remaining)
    update(
        directory,
        lambda state: state.update(
            scope={**state.get("scope", {}), "status": (ScopeStatus.FAILED if failed else ScopeStatus.DONE).value},
            report={**state.get("report", {}), "status": (ReportStatus.FAILED if plan.report.status == "failed" else ReportStatus.SAVED).value},
        ),
    )
    if remaining:
        answer.next = f'{" ".join(remaining)} not ticked: fix, then crew_task_prepare(stage="implement", task_dir="{directory}", tasks={remaining})'
    elif answer.run and answer.open:
        answer.next = f"run `{answer.run}` in the main session's shell; when it passes, call complete(verified=true)"
    elif answer.open:
        answer.next = f"after fixing, call complete again; an `inspect` criterion is ticked by complete(inspected={answer.open})"
    return answer
