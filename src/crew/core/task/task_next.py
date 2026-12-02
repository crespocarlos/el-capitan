"""The next step, from facts this module reads itself: one answer for every channel (`next-steps.json`, `lib.next_steps`).

The stage tools put the answer in their `next` (review-finish and its footer, review-close, task-ship, task-prepare);
`next_step` (`crew_next_step`) answers for the stage a skill names, or for a session the newest stage recorded. A fact
is read only when a guard tests it (`pr_open` asks gh); a review's records are imported only by what reads a review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from crew.core.review.review_vocabulary import PUSHED, CloseMode, Mode
from crew.core.task import task_prs
from crew.core.task.task_phases import phases
from crew.core.task.task_progress import GITHUB_PR_URL, metric, pr_urls, read_entries
from crew.core.task.task_state import TaskState, decide, load, load_rules, name, tampered
from crew.core.task.task_status import REVIEW_FILE, StatusError, head, read_status, recorded_review_dir, token, verdict_word
from crew.core.task.vocabulary import TaskStatus
from crew.lib.cli import ToolError
from crew.lib.files import parse_stamp
from crew.lib.next_steps import STAGE_BY_MODE, Stage, load_table, pick, resolve, sentence, stage_key, state_steps

if TYPE_CHECKING:
    from crew.core.review.review_close_records import CloseRecord

START_KEY = "build.start.none"
SPEC_DRAFTED = "build.spec.drafted"  # the spec stage's outcome: `task-prepare spec` answers with it
OPENED = "build.open-pr.opened"  # a ship's outcome, its answer when it ships no task
CHANGE_DONE = "build.change.done"  # the `change` stage where no task resolves; with a task, the stage answers as no stage does
# The stages a skill names when it ends in no stage tool, each answered by one key, or by the task's or review's.
STAGE_KEYS_BY_NAME = {
    Stage.ISSUE: "build.issue.filed",
    Stage.COMMIT: "build.commit.committed",
    Stage.RESOLVE: "respond.resolve.deferred",
    Stage.IMPLEMENT_FAILED: "build.implement.failed",
}
AUTO_MODES = (Mode.SELF, Mode.CHANGES, Mode.IDEA)  # the review modes auto-apply runs in (`build.auto.<mode>`)
CLOSE_KEYS = ("respond.push.pushed", "respond.push.none", "build.close.any", "respond.close.unreviewed", "respond.close.findings")
RESPOND_ADDRESSED = "respond.address.any"  # an address of the review a kept resolve plan's edits got; its review: `respond.changes.<verdict>`
STATE_KEYS = (SPEC_DRAFTED, "build.spec.approved", "build.implement.all_passed", OPENED, "build.hold.any")
# The PROGRESS entries that start or end a task's stage; a review's own `review` metric is not one.
TASK_EVENTS = ("TRANSITION", "SHIP", "PR")
TASK_METRICS = ("stage_start", "implement_start", "implement_complete", "commit")
CLOSED_PR = ("MERGED", "CLOSED")


def stage_keys() -> tuple[str, ...]:
    """Every key a stage can emit; crew-lint `next-step-gap` fails each one the table has no rule for."""
    from crew.core.review.review_vocabulary import Verdict

    reviews = [stage_key(mode, word) for mode in STAGE_BY_MODE for word in Verdict] + [respond_key(word) for word in Verdict]
    addressed = [f"build.address.{mode}" for mode in STAGE_BY_MODE] + [f"build.auto.{mode}" for mode in AUTO_MODES] + [RESPOND_ADDRESSED]
    return tuple(dict.fromkeys([*reviews, *addressed, *STATE_KEYS, *STAGE_KEYS_BY_NAME.values(), CHANGE_DONE, *CLOSE_KEYS, START_KEY]))


def respond_key(word: str) -> str:
    """The key of the `changes` review a kept resolve plan's edits got, by its verdict ("" for none)."""
    return f"respond.changes.{(word or 'incomplete').lower()}"


@dataclass
class Facts:
    """What a `when` guard tests (`lib.next_steps.FACTS`), each read on first use: from the task, the checkout `root`,
    the review the stage addressed (else the task's recorded one), and the verdict a review stage just derived; and the
    `subject` a command that takes one is given unless the caller names another (a kept resolve plan's PR)."""

    task: Path | None
    root: Path | None = None
    verdict: str = ""
    review: Path | None = None
    known: dict[str, object] = field(default_factory=dict)
    subject: str = ""

    def __call__(self, fact: str) -> object:
        if fact not in self.known:
            self.known[fact] = getattr(self, f"read_{fact}")()
        return self.known[fact]

    def read_status(self) -> str:
        return head(read_status(self.task / "SPEC.md")) if self.task else ""

    def read_no_task(self) -> bool:
        return self.task is None

    def read_verdict(self) -> str:
        return self.verdict.upper()

    def read_pr_open(self) -> bool:
        """The task's newest PR is not merged or closed (gh unable to say counts as open); with no task, a PR review
        is checked out at `root` (the owner's PR loop)."""
        if self.task is None:
            return self.root is not None and bool(checkout_pr_reviews(self.root))
        urls = pr_urls(self.task)
        return bool(urls) and task_prs.pr_state(urls[-1]) not in CLOSED_PR

    def read_phases_open(self) -> bool:
        if self.task is None:
            return False
        return any(phase.done < phase.total for phase in phases((self.task / "SPEC.md").read_text(encoding="utf-8")))

    def read_fixed(self) -> bool:
        from crew.core.review.review_records import decided

        review = self.review or (recorded_review_dir(self.task) if self.task else None)
        return review is not None and "fixed" in decided(review).values()


@dataclass
class NextStep:
    """The next step: its sentence, the rule key the stage answered with, the record that stage was read from, what
    could not be read (a session's close records), and `chain`: the command runs at once, with no stop."""

    next: str
    key: str
    source: str = ""
    warning: str = ""
    chain: bool = False


def step(key: str, facts: Facts, subject: str = "", source: str = "") -> NextStep:
    """`key`'s most specific rule the facts match, as its sentence and `chain`; ValueError `no next step defined for <key>`."""
    rule = pick(resolve(load_table(), key), facts)
    return NextStep(sentence(rule, subject or facts.subject), key, source, chain=bool(rule.get("chain")))


def answer(key: str, facts: Facts, subject: str = "") -> str:
    """The sentence of `step`."""
    return step(key, facts, subject).next


def implementing_step(r: TaskState) -> str:
    """The rule key for an IMPLEMENTING task, from its transition kind, checkboxes and review verdict."""
    kind = (decide(r, load_rules()) or {}).get("kind")
    verdict = r.verdict.lower()
    if kind in ("done", "pr-open"):
        return OPENED
    if kind == "ready":
        return "build.review.pass"
    if verdict == "block":
        review = recorded_review_dir(r.task)
        return review_key(review)[0] if review else "build.review.block"
    if r.open_tasks == 0 and r.done > 0 and verdict == "?":
        return "build.implement.all_passed"
    return "build.spec.approved"


def state_of(r: TaskState) -> str:
    """The task's contract state, "" when empty or outside the contract."""
    try:
        return token(r.status)
    except StatusError:
        return ""


def task_key(r: TaskState) -> str:
    """The rule key a task's state answers with; "" for a state with none (ABANDONED, a tampered or unknown status)."""
    state = state_of(r)
    if not state or tampered(r):
        return ""
    return implementing_step(r) if state == TaskStatus.IMPLEMENTING else state_steps().get(state, "")


def task_answer(task: Path, root: Path | None = None) -> NextStep:
    """The step after a task stage (ship, implement, spec): its state's rule, or a refusal naming a state with none."""
    key = task_key(load(task))
    if not key:
        raise ToolError("unavailable", f"no next step defined for the state of {task}", "next")
    return step(key, Facts(task, root), source=str(task))


def session_step(r: TaskState) -> dict[str, str]:
    """The session-start line's `{slug, status, next}`: `next` a backticked command or the rule's sentence, "" for a
    state with no rule; `status` "" when empty or outside the contract."""
    from crew.core.task.task_report import state_label

    key = task_key(r)
    rule = pick(resolve(load_table(), key), Facts(r.task)) if key else {}
    shown = f"`{rule['command']}`" if rule.get("command") else sentence(rule) if rule else ""
    return {"slug": name(r), "status": state_label(r) if state_of(r) else "", "next": shown}


def review_key(review: Path, mode: str = "", verdict: str | None = None, stage: Stage | None = None) -> tuple[str, Facts]:
    """A review's rule key and facts. Its mode, task, checkout and verdict come from its run record and report unless
    the review stage names them. `address` answers `build.address.<mode>`, `review-auto` `build.auto.<mode>`; with no
    stage, an outcome recorded means the review was addressed."""
    from crew.core.review.review_plan import resolving
    from crew.core.review.review_records import decided
    from crew.core.review.review_vocabulary import Verdict
    from crew.core.review.review_workspace import read_run

    run = read_run(review)
    mode = mode or str(run.get("mode"))
    if verdict is None:
        try:
            verdict = verdict_word((review / REVIEW_FILE).read_text(encoding="utf-8")) or ""
        except OSError:
            verdict = ""
    task = Path(run["task_dir"]) if run.get("task_dir") else review.parent.parent if review.parent.name == "review" else None
    root = run.get("checkout") if mode == Mode.PR else run.get("target")
    facts = Facts(task if task and (task / "SPEC.md").is_file() else None, Path(root) if root else None, verdict, review)
    if stage == Stage.REVIEW_AUTO:
        return f"build.auto.{mode}", facts
    addressed = stage == Stage.ADDRESS or (not stage and decided(review))
    word = verdict.upper() if verdict.upper() in set(Verdict) else ""
    plan = resolving(Path(root)) if mode == Mode.CHANGES and root else None
    if plan is not None:
        facts.subject = plan.target
        return (RESPOND_ADDRESSED if addressed else respond_key(word)), facts
    return (f"build.address.{mode}" if addressed else stage_key(mode, word)), facts


def review_answer(review: Path, mode: str, verdict: str) -> NextStep:
    """The step after a review: finish's footer and `next`, for the mode it ran and the verdict it just derived."""
    key, facts = review_key(review, mode, verdict)
    return step(key, facts, source=str(review))


def last_close(targets: set[str]) -> CloseRecord | None:
    """The newest finished close of `targets` (`owner/repo#pr`); ToolError when a close record cannot be read."""
    from crew.core.review.review_close_records import DONE, read_closes

    found = [close for target in sorted(targets) for close in read_closes(target.split("#")[0], target) if close.end == DONE]
    return max(found, key=lambda close: close.at) if found else None


def close_step(close: CloseRecord) -> NextStep:
    """The step after a finished close: crew-resolve's threads by whether it pushed, the owner's loop close one."""
    threads = "respond.push.pushed" if close.push == PUSHED else "respond.push.none"
    key = threads if close.mode == CloseMode.THREADS else "build.close.any"
    return step(key, Facts(None), source=close.target)


def close_answer(target: str) -> NextStep:
    """The step after the last close of `target` (`owner/repo#pr`): review-close's `next`."""
    close = last_close({target})
    if close is None:
        raise ToolError("unavailable", f"no finished close of {target}", "next")
    return close_step(close)


def review_dirs() -> list[tuple[Path, dict]]:
    """Every review directory outside a task with its run record, oldest first by its stamp."""
    from crew.core.review.review_workspace import REVIEWS, read_run

    found = sorted((path for path in (Path.home() / REVIEWS).glob("*/*") if (path / "run.json").is_file()), key=lambda path: path.name)
    return [(path, read_run(path)) for path in found]


def checkout_pr_reviews(root: Path) -> list[dict]:
    """The run records of the PR reviews checked out at `root`: the owner's PRs this checkout holds."""
    return [run for _, run in review_dirs() if run.get("mode") == Mode.PR and run.get("checkout") == str(root)]


def checkout_review(root: Path) -> Path | None:
    """The newest finished review outside a task whose recorded checkout is `root`."""
    mine = [path for path, run in review_dirs() if (path / REVIEW_FILE).is_file() and str(root) in (run.get("target"), run.get("checkout"))]
    return mine[-1] if mine else None


def pr_targets(task: Path) -> set[str]:
    """The task's PRs as close targets, `owner/repo#n` case-folded as `ledger_target` writes them."""
    return {f"{found.group(1)}#{found.group(2)}".casefold() for url in pr_urls(task) if (found := GITHUB_PR_URL.match(url))}


def task_time(task: Path) -> datetime | None:
    """When the task's newest stage started or ended in PROGRESS.md."""
    times = [e.at for e in read_entries(task) if e.at and (e.kind in TASK_EVENTS or (e.kind == "METRIC" and metric(e)[0] in TASK_METRICS))]
    return max(times) if times else None


def stamp(moment: datetime | None) -> int:
    return int(moment.timestamp()) if moment else -1


def newest(task: Path | None, top: Path) -> NextStep:
    """For a session: the step after the newest stage recorded, the task's PROGRESS, its or the checkout's review, or a
    close of its PRs (with no task, of the PR reviews checked out here); on a tie a close, then a review, then the task.
    An unreadable close record is a warning on the answer."""
    candidates: list[tuple[int, int, NextStep]] = []
    if task is not None and (key := task_key(load(task))):
        candidates.append((stamp(task_time(task)), 0, step(key, Facts(task, top), source=str(task))))
    review = recorded_review_dir(task) if task is not None else checkout_review(top)
    if review is not None and (review / REVIEW_FILE).is_file():
        key, facts = review_key(review)
        moment = datetime.fromtimestamp((review / REVIEW_FILE).stat().st_mtime, UTC)
        candidates.append((stamp(moment), 1, step(key, facts, source=str(review))))
    targets = pr_targets(task) if task is not None else {str(run.get("target")) for run in checkout_pr_reviews(top)}
    warning = ""
    try:
        if close := last_close(targets):
            candidates.append((stamp(parse_stamp(close.at)), 2, close_step(close)))
    except ToolError as error:
        warning = f"close records not read: {error}"
    chosen = max(candidates, key=lambda candidate: candidate[:2])[2] if candidates else step(START_KEY, Facts(None, top))
    chosen.warning = warning
    return chosen


def next_step(root: str, task_dir: str = "", stage: Stage | None = None, subject: str = "") -> NextStep:
    """The step after the stage that just ended, from the facts: the same answer a stage tool gives.

    Args:
        root: the checkout whose task, reviews and closes are read
        task_dir: this task (default: the checkout's task, as task-context resolves it)
        stage: the stage that ended with no stage tool (resolve: no close ran; change: a code change outside a
            crew workflow, reviewed next where no task resolves); none: the newest stage recorded
        subject: the argument the next command takes (issue: OWNER/REPO#N)
    """
    from crew.core.task.api import task_context

    top = Path(root).expanduser().resolve()
    try:
        found = task_context(root, task_dir)
        task = Path(found.task_dir) if found.state == "ok" else None
    except ToolError:
        if stage != Stage.CHANGE:
            raise
        task = None  # no task can be named for this checkout (a detached HEAD): the change is reviewed all the same
    if stage == Stage.CHANGE and task is None:
        return step(CHANGE_DONE, Facts(None, top), subject, str(top))
    if not stage or stage == Stage.CHANGE:
        return newest(task, top)
    if stage in STAGE_KEYS_BY_NAME:
        key = STAGE_KEYS_BY_NAME[stage]
        return step(key, Facts(task, top), subject, str(task or top))
    if stage in (Stage.IMPLEMENT, Stage.SPEC):
        if task is None:
            raise ToolError("unavailable", f"no task for {top}", "next", "pass task_dir")
        return task_answer(task, top)
    review = recorded_review_dir(task) if task is not None else checkout_review(top)
    if review is None:
        raise ToolError("unavailable", f"no finished review for {task or top}", "next", "pass task_dir, or run in the reviewed checkout")
    key, facts = review_key(review, stage=stage)
    return step(key, facts, subject, str(review))
