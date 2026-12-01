#!/usr/bin/env python3
"""The next-step table and its resolver: every stage a tool emits has a rule, every rule is well formed, and a stage
tool's `next` and `crew_next_step` give one answer, read from the facts.

The traced instances (T5.13 matrix) run through both channels: the review footer `persist_review` writes (finish's
`next`) or the close record (review-close's `next`), and `next_step` read afterwards from the same checkout.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from task_fixture import ANSWERED, record_status, spec_doc

from crew.core.review.review_models import to_finding
from crew.core.review.review_plan import Held, KeptPlan, unreviewed, write_plan
from crew.core.review.review_report import Persist, persist_review, review_outcomes, review_record_outcome
from crew.core.review.review_vocabulary import CODE_MODES, Mode, Outcome
from crew.core.review.review_workspace import manifest
from crew.core.review.review_workspace import write as write_manifest
from crew.core.task import task_prs
from crew.core.task.task_next import close_answer, next_step, session_step, stage_keys
from crew.core.task.task_state import load
from crew.core.task.task_status import NON_CODE_MODES
from crew.lib.cli import ToolError
from crew.lib.files import utc_stamp
from crew.lib.git import head_sha
from crew.lib.next_steps import known_stages, load_table, resolve, sentence, state_steps
from crew.scripts.maintenance import lint_files
from crew.scripts.maintenance.lint_references import routing_commands

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "src" / "crew" / "core" / "task" / "next-steps.json"
ROUTER = ROOT / lint_files.ROUTER
ONE_TASK = "## Tasks\n\n- [ ] T1: a\n"
PROGRAM = (
    "## Acceptance criteria\n\n### Phase 1: one (`p1`)\n\n- [x] a\n\n### Phase 2: two (`p2`)\n\n- [ ] b\n\n"
    "## Tasks\n\n**Phase 1** (PR `p1`)\n\n- [x] T1: a\n\n**Phase 2** (PR `p2`)\n\n- [ ] T2: b\n"
)
RULE = {"command": "crew commit", "why": "x"}


def table() -> dict:
    return load_table(TABLE)


def finding(label: str) -> dict:
    return {"title": "Guard missing", "label": label, "file": "a.ts", "line": 3, "disposition": "patch", "kind": "correctness",
            "confidence": 4, "verified": True, "evidence": "a.ts:3", "validation": "read a.ts:1-9; the guard is absent"}


@pytest.fixture
def repo(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout with an origin of o/r, HOME a scratch directory, and gh unable to say a PR's state."""
    monkeypatch.setenv("HOME", str(tmp / "home"))
    monkeypatch.setattr(task_prs, "pr_state", lambda url: "unknown")
    checkout = tmp / "r"
    for argv in (["init", "-q", "-b", "feat", str(checkout)], ["-C", str(checkout), "remote", "add", "origin", "https://github.com/o/r.git"]):
        subprocess.run(["git", *argv], check=True, capture_output=True)
    return checkout.resolve()


def make_task(home: Path, status: str, body: str = ONE_TASK, pr: str = "") -> Path:
    task = home / ".agent" / "tasks" / "T"
    task.mkdir(parents=True)
    (task / ".task-id").write_text(json.dumps({"uuid": "T", "repo_remote_url": "https://github.com/o/r.git", "branch": "feat", "slug": "t"}))
    (task / "SPEC.md").write_text(spec_doc("t", status, body))
    (task / "PROGRESS.md").write_text(f"[2026-01-01T00:00:00Z] PR: {pr}\n" if pr else "")
    return record_status(task, status)


def review(directory: Path, mode: str, findings: list[dict] | None, replies: dict[str, str] | None = None, **run: object) -> str:
    """Persist one review in `directory`, each lens answering its reply (default: adversarial approves), and return
    its `next`, checked to be the step its footer names."""
    directory.mkdir(parents=True)
    (directory / "run.json").write_text(json.dumps({"mode": mode, **run}))
    replies = replies or {"adversarial": ANSWERED}
    for lens, reply in replies.items():
        (directory / f"{lens}.in.md").write_text("in")
        (directory / f"{lens}.out.md").write_text(reply)
    parsed = None if findings is None else [to_finding(item, index) for index, item in enumerate(findings, 1)]
    extra = {"head": "a" * 40} if mode == "pr" else {}
    done = persist_review(Persist(directory, f"## Review: {mode}\n", parsed, mode, ["a.ts"], list(replies), **extra))  # type: ignore[arg-type]
    footer = next(line for line in Path(done.review).read_text().splitlines() if line.startswith("> Next: "))
    assert footer == f"> Next: {done.next}", footer
    return done.next


@pytest.mark.parametrize(
    ("status", "mode", "findings", "pr", "expected"),
    [
        ("APPROVED", "spec", None, "", "run `crew implement` to continue"),  # matrix-cc-02
        ("DRAFTING", "spec", None, "", "approve SPEC.md (Gate 1)"),
        ("DONE", "self", [], "https://github.com/o/r/pull/2", "none: the task is done"),  # matrix-cc-10
        # review 20261130171342329512 (architecture): a program's WARN self review
        ("IMPLEMENTING", "self", [finding("attention")], "", "decide: run `crew implement` for the next phase"),
        ("DRAFTING", "idea", [finding("blocking")], "", "run `crew review address` to continue"),  # matrix-cc-15
        ("DRAFTING", "idea", [finding("attention")], "", "run `crew spec` to continue"),
    ],
)
def test_a_task_reviews_next_step_follows_the_facts_in_both_channels(
    repo: Path, status: str, mode: str, findings: list[dict] | None, pr: str, expected: str
) -> None:
    """Finish's footer and `crew_next_step` name the same step, from the task's status, its phases and the verdict; a
    program never gets a bare `crew open pr`."""
    task = make_task(repo.parent / "home", status, PROGRAM if status == "IMPLEMENTING" else ONE_TASK, pr)
    footer = review(task / "review" / "20260101000000000001", mode, findings, task_dir=str(task), target=str(repo))
    assert footer.startswith(expected), footer
    assert "`crew open pr` to continue" not in footer
    assert next_step(str(repo), str(task)).next == footer


ASKED = ANSWERED.replace('"approve"', '"request-changes"')


@pytest.mark.parametrize(
    ("status", "findings", "replies", "expected"),
    [
        # matrix-cc-30 step 12: a spec review of an APPROVED spec that blocks, or that a lens never answered
        ("APPROVED", [finding("blocking")], None, "run `crew review address` to continue"),
        ("IMPLEMENTING", [], {"adversarial": ANSWERED, "architecture": "no block"}, "run `crew review spec` to continue"),
        # matrix-cc-30 step 14: every blocking finding relabelled, yet a lens still requests changes
        ("APPROVED", [finding("needs more info")], {"adversarial": ASKED}, "run `crew review address` to continue"),
        ("APPROVED", [finding("concern")], None, "run `crew implement` to continue"),
    ],
)
def test_a_spec_reviews_next_step_follows_its_verdict_before_the_status(
    repo: Path, status: str, findings: list[dict], replies: dict[str, str] | None, expected: str
) -> None:
    """BLOCK, or any lens requesting changes, goes to `crew review address`, INCOMPLETE reviews the spec again, and
    only a PASS or WARN reads the task's status."""
    task = make_task(repo.parent / "home", status)
    footer = review(task / "review" / "20260101000000000001", "spec", findings, replies, task_dir=str(task), target=str(repo))
    assert footer == expected, footer
    assert next_step(str(repo), str(task)).next == footer


@pytest.mark.parametrize(
    ("mode", "run", "expected"),
    [
        ("self", {"target": "{repo}"}, "run `crew open pr` to continue"),
        ("pr", {"repo": "r", "target": "o/r#5", "checkout": "{repo}"}, "on your own PR run `crew review address`"),
    ],
)
def test_a_review_with_no_task_answers_the_same_in_both_channels(repo: Path, mode: str, run: dict, expected: str) -> None:
    """A standalone review and a PR review are found from the checkout they record, with no task."""
    found = {key: value.format(repo=repo) for key, value in run.items()}
    footer = review(repo.parent / "home" / ".agent" / "reviews" / "r" / "20260101000000000001", mode, [], **found)
    assert footer.startswith(expected), footer
    assert next_step(str(repo)).next == footer


@pytest.mark.parametrize(("push", "expected"), [("", "none: nothing was pushed"), ("pushed", "none: the fixes are pushed")])
def test_a_resolve_close_answers_by_whether_it_pushed(repo: Path, push: str, expected: str) -> None:
    """matrix-cc-13: a crew-resolve close ends the respond workflow, since its edits were reviewed before the push;
    review-close's `next` and `crew_next_step` read the same close record."""
    pr_review(repo, repo)
    close(repo, "o/r#5", push)
    answer = close_answer("o/r#5").next
    assert answer.startswith(expected), answer
    assert next_step(str(repo)).next == answer


@pytest.mark.parametrize(
    ("findings", "addressed", "expected"),
    [([], "", "run `crew resolve PR o/r#5` to continue"), ([finding("attention")], "", "run `crew review address` to continue"),
     ([finding("attention")], "rejected", "run `crew resolve PR o/r#5` to continue"),
     ([finding("attention")], "fixed", "run `crew review changes` to continue")],
)
def test_a_changes_review_of_a_kept_resolve_plan_stays_in_the_respond_lane(repo: Path, findings: list, addressed: str, expected: str) -> None:
    """With a current resolve plan kept for this worktree, its edits' review hands on to the PR's close (clean, or once
    addressed with no fix), to `crew review address` (findings), or to a new review of a fix; never to `crew open pr`."""
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "c"], check=True)
    reviews = repo.parent / "home" / ".agent" / "reviews" / "r"
    write_plan(reviews / "resolve-5.json", KeptPlan("o/r#5", str(repo), head_sha(repo), "run", {}, ("a.ts",), False))
    directory = reviews / "20260101000000000001"
    footer = review(directory, "changes", findings, target=str(repo))
    assert footer == (expected if not addressed else "run `crew review address` to continue"), footer
    if addressed:
        record = {"review_dir": str(directory), "fingerprint": to_finding(findings[0], 1).fingerprint, "outcome": addressed}
        (reviews / "outcomes.jsonl").write_text(json.dumps(record) + "\n")
    assert next_step(str(repo), stage="address" if addressed else None).next == expected


def test_a_close_holds_a_block_that_only_an_assessment_raised_until_its_outcome_is_recorded(repo: Path) -> None:
    """A changes review with no finding left undecided is BLOCK when a lens requested changes; the close refuses the
    commit naming that lens until an outcome is recorded against the `assessment:<lens>` entry `crew_review_outcomes`
    lists, and `--no-review` still wins."""
    (repo / "a.ts").write_text("a\n")
    reviews = repo.parent / "home" / ".agent" / "reviews" / "r"
    plan = KeptPlan("o/r#5", str(repo), "h", "run", {}, ("a.ts",), False)
    directory = reviews / "20260101000000000001"
    review(directory, "changes", [], {"adversarial": ASKED}, target=str(repo))
    write_manifest(directory, manifest(repo, ["a.ts"]))
    (directory / "consolidation.json").write_text(json.dumps({"findings": []}))
    with pytest.raises(ToolError, match=r"is BLOCK: adversarial requested changes with no outcome \(record one against `assessment:adversarial`\)"):
        Held(plan, reviews / "resolve-5.json").check(repo)
    Held(replace(plan, no_review=True), reviews / "resolve-5.json").check(repo)
    (entry,) = review_outcomes(review_dir=str(directory)).findings
    assert entry["fingerprint"] == "assessment:adversarial", entry
    review_record_outcome(directory, entry["fingerprint"], entry["persona"], entry["label"], Outcome.REJECTED, "the approach is right")
    assert unreviewed(repo, plan) == ("", "")


def test_implement_chains_into_review_which_stops_at_its_verdict(repo: Path) -> None:
    """Once every task and verify passed, `crew review` runs at once; a review's verdict is a stop, and no `chain`
    rule names a command behind a gate."""
    task = make_task(repo.parent / "home", "IMPLEMENTING", "## Tasks\n\n- [x] T1: a\n")
    step = next_step(str(repo), str(task), "implement")
    assert (step.next, step.chain) == ("run `crew review` to continue", True), step
    review(task / "review" / "20260101000000000001", "self", [], task_dir=str(task), target=str(repo))
    stopped = next_step(str(repo), str(task))
    assert stopped.next.startswith("run `crew open pr`") and not stopped.chain, stopped
    chained = [rule["command"] for rules in table().values() for rule in rules if rule.get("chain")]
    assert chained and "crew open pr" not in chained, chained


@pytest.mark.parametrize(("mode", "answers_review"), [("spec", False), ("idea", False), ("self", True)])
def test_a_recorded_spec_review_is_no_code_review_for_an_implementing_task(repo: Path, mode: str, answers_review: bool) -> None:
    """A BLOCK spec review the task's run.json records leaves an all-done IMPLEMENTING task at its implement step; a
    BLOCK code review answers its review key."""
    task = make_task(repo.parent / "home", "IMPLEMENTING", "## Tasks\n\n- [x] T1: a\n")
    directory = task / "review" / "20260101000000000001"
    review(directory, mode, [finding("blocking")], task_dir=str(task), target=str(repo))
    (task / "REVIEW.md").unlink(missing_ok=True)
    (task / "run.json").write_text(json.dumps({"review_dir": str(directory)}))
    key = next_step(str(repo), str(task), "implement").key
    assert (key != "build.implement.all_passed") == answers_review, key


def test_every_review_mode_is_a_code_mode_or_a_non_code_mode() -> None:
    """A new `Mode` must be placed in one list, or a review of it would count as a code review of the built code."""
    assert all(mode in CODE_MODES or mode in NON_CODE_MODES for mode in Mode), [mode for mode in Mode if mode not in CODE_MODES and mode not in NON_CODE_MODES]


def pr_review(repo: Path, checkout: Path, target: str = "o/r#5") -> None:
    """A finished PR review of `target` whose run records `checkout`."""
    review(repo.parent / "home" / ".agent" / "reviews" / "r" / "20260101000000000001", "pr", [], repo="r", target=target, checkout=str(checkout))


def close(repo: Path, target: str, push: str = "") -> None:
    """A finished crew-resolve close of `target` in the repository's close records."""
    records = repo.parent / "home" / ".agent" / "reviews" / "r"
    records.mkdir(parents=True, exist_ok=True)
    at = utc_stamp()  # after the review it answers, as a close always is
    lines = [{"at": at, "id": target, "target": target, "mode": "threads", "replies_hash": "h"}]
    lines += [{"at": at, "id": target, "target": target, "commit": "abc", "push": push}] if push else []
    lines += [{"at": at, "id": target, "target": target, "end": "done"}]
    (records / "closes.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_with_no_task_only_this_checkouts_pr_reviews_and_their_closes_count(repo: Path) -> None:
    """Another checkout's PR review and another PR's close never answer for this checkout."""
    pr_review(repo, repo.parent / "elsewhere", "o/r#6")
    close(repo, "o/r#6")
    assert next_step(str(repo)).next == "run `crew spec` to continue"


@pytest.mark.parametrize(
    ("stage", "subject", "expected"),
    [
        ("issue", "o/r#9", "run `crew spec o/r#9` to continue"),
        ("commit", "", "run `crew open pr` to continue"),
        ("resolve", "", "none: every thread deferred; nothing posted"),
        ("implement-failed", "", "decide: retry the failed tasks, skip them, or stop here"),
    ],
)
def test_a_named_stage_answers_its_own_key_with_no_task(repo: Path, stage: str, subject: str, expected: str) -> None:
    assert next_step(str(repo), stage=stage, subject=subject).next == expected  # type: ignore[arg-type]


def test_a_change_with_no_task_is_reviewed_next(repo: Path) -> None:
    """A change made outside a crew workflow is reviewed next, where no task resolves and where none can be named (a
    detached HEAD, which the stage does not refuse); the rule carries its reason."""
    answers = [next_step(str(repo), stage="change")]  # type: ignore[arg-type]
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    for argv in ([*identity, "commit", "-q", "--allow-empty", "-m", "init"], ["checkout", "-q", "--detach"]):
        subprocess.run(["git", "-C", str(repo), *argv], check=True, capture_output=True)
    with pytest.raises(ToolError, match="Cannot resolve repo and branch"):
        next_step(str(repo))
    answers.append(next_step(str(repo), stage="change"))  # type: ignore[arg-type]
    assert [(answer.next, answer.key) for answer in answers] == [("run `crew review` to continue", "build.change.done")] * 2
    assert all(rule["why"].strip() for rule in resolve(table(), "build.change.done"))


def test_a_change_with_a_task_gets_the_task_next_step(repo: Path) -> None:
    """Where a task resolves, the `change` stage answers what no stage answers: the task's step, never the no-task rule."""
    make_task(repo.parent / "home", "APPROVED")
    answer = next_step(str(repo), stage="change")  # type: ignore[arg-type]
    assert answer == next_step(str(repo)) and answer.next == "run `crew implement` to continue" and answer.key != "build.change.done"


def fixed_review(repo: Path, task: Path, label: str = "attention") -> None:
    """A self review of `task` whose address recorded one fix."""
    directory = task / "review" / "20260101000000000001"
    review(directory, "self", [finding(label)], task_dir=str(task), target=str(repo))
    (task / "review" / "outcomes.jsonl").write_text(json.dumps({"review_dir": str(directory), "fingerprint": "f", "outcome": "fixed"}) + "\n")


@pytest.mark.parametrize(("state", "expected"), [("OPEN", "run `crew review close` to continue"), ("MERGED", "run `crew review` to verify")])
def test_an_addressed_self_review_in_the_owners_pr_loop_closes_never_commits(
    repo: Path, monkeypatch: pytest.MonkeyPatch, state: str, expected: str
) -> None:
    """A decided self review of a task whose PR is open is a round of the PR loop (`crew review close`); once the PR
    is merged it is not."""
    monkeypatch.setattr(task_prs, "pr_state", lambda url: state)
    task = make_task(repo.parent / "home", "IMPLEMENTING", pr="https://github.com/o/r/pull/2/files")
    fixed_review(repo, task)
    assert next_step(str(repo), str(task), "address").next.startswith(expected)


def test_a_task_whose_block_review_was_fixed_hands_on_to_a_new_review(repo: Path) -> None:
    """The task path reads the recorded review's outcomes too: the session line and `crew_next_step` see the fix."""
    task = make_task(repo.parent / "home", "IMPLEMENTING")
    fixed_review(repo, task, "blocking")
    expected = "run `crew review` to verify, or `crew commit` if satisfied"
    assert session_step(load(task))["next"] == expected
    assert next_step(str(repo), str(task)).next == expected


def test_a_phase_pr_of_a_program_hands_on_to_the_next_phase(repo: Path) -> None:
    """A program shipped with `phase=true` stays IMPLEMENTING with its PR open; its later phases are implemented next."""
    task = make_task(repo.parent / "home", "IMPLEMENTING", PROGRAM, pr="https://github.com/o/r/pull/2")
    assert next_step(str(repo), str(task), "implement").next == "run `crew implement` to continue"
    assert session_step(load(task))["next"] == "`crew implement`"


def test_a_close_written_for_a_mixed_case_repo_is_read_back(repo: Path) -> None:
    """The writer and the reader share one directory name, whatever the case of `--repo`."""
    from crew.core.review.review_close_records import begin, closes_file, write_close

    target = "Acme/Widgets#7".casefold()
    started = begin("Acme/Widgets", target, [], None, "h", "threads")
    write_close("Acme/Widgets", started, end="done")
    assert closes_file("Acme/Widgets") == closes_file("acme/widgets")
    assert close_answer(target).next == "none: nothing was pushed, so there is nothing to review"


def test_a_tasks_pr_urls_become_close_targets(repo: Path) -> None:
    from crew.core.task.task_next import pr_targets

    task = make_task(repo.parent / "home", "DONE", pr="https://github.com/Acme/Widgets/pull/5/files")
    assert pr_targets(task) == {"acme/widgets#5"}


def test_an_unreadable_close_record_is_a_warning(repo: Path) -> None:
    pr_review(repo, repo)
    (repo.parent / "home" / ".agent" / "reviews" / "r" / "closes.jsonl").mkdir(parents=True)
    found = next_step(str(repo))
    assert found.warning.startswith("close records not read: "), found


def test_an_address_that_fixed_nothing_keeps_the_change(repo: Path) -> None:
    task = make_task(repo.parent / "home", "IMPLEMENTING")
    review(task / "review" / "20260101000000000001", "self", [finding("attention")], task_dir=str(task), target=str(repo))
    assert next_step(str(repo), str(task), "address").next.startswith("none: no finding was fixed")


def test_a_lookup_failure_still_persists_the_review(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A gap in the table is a warning on a finished review, never a lost one."""
    from crew.core.review import review_report

    def gap(*_: object) -> object:
        raise ValueError("no next step defined for build.review.pass")

    monkeypatch.setattr(review_report, "review_answer", gap)
    directory = repo.parent / "home" / ".agent" / "reviews" / "r" / "20260101000000000001"
    directory.mkdir(parents=True)
    (directory / "adversarial.in.md").write_text("in")
    (directory / "adversarial.out.md").write_text(ANSWERED)
    done = persist_review(Persist(directory, "## Review: self\n", [], files=["a.ts"], personas=["adversarial"]))
    assert done.next == "" and done.warning.startswith("no next step: no next step defined"), done
    assert f"> Next: {done.warning}" in Path(done.review).read_text()


def test_an_addressed_review_hands_on_to_the_revision(repo: Path) -> None:
    """Once address records an outcome, `crew_next_step` answers for the addressed idea, not for its BLOCK again."""
    task = make_task(repo.parent / "home", "DRAFTING")
    directory = task / "review" / "20260101000000000001"
    review(directory, "idea", [finding("blocking")], task_dir=str(task), target=str(repo))
    (task / "review" / "outcomes.jsonl").write_text(json.dumps({"review_dir": str(directory), "fingerprint": "f", "outcome": "fixed"}) + "\n")
    assert next_step(str(repo), str(task)).next.startswith("run `crew spec` on the revised idea")


def test_a_checkout_with_nothing_recorded_starts_with_a_spec(repo: Path) -> None:
    assert next_step(str(repo)).next == "run `crew spec` to continue"


@pytest.mark.parametrize(("status", "expected"), [("APPROVED", "`crew implement`"), ("DONE", "none: the build is done; the draft PR is open")])
def test_the_session_line_reads_the_same_table(repo: Path, status: str, expected: str) -> None:
    """The session-start line backticks a command; `crew open pr` is fire and forget, so a DONE task has none."""
    assert session_step(load(make_task(repo.parent / "home", status)))["next"] == expected


def test_every_emitted_stage_has_a_rule_and_every_rule_is_emitted() -> None:
    """No gap (crew-lint `next-step-gap` holds the same) and no dead rule."""
    assert set(stage_keys()) == set(table())


def test_every_rule_states_one_outcome_and_a_reason() -> None:
    """A rule with no reason is unreviewable, and one with two outcomes is ambiguous."""
    for key, rules in table().items():
        for rule in rules:
            outcomes = [name for name in ("command", "human", "decide", "none") if rule.get(name)]
            assert len(outcomes) == 1, f"{key} names {outcomes}"
            assert rule["why"].strip(), f"{key} has no reason"


def test_every_command_is_one_the_router_knows() -> None:
    """A next step naming a command the router cannot route sends a session into a dead end."""
    verbs = routing_commands(ROUTER.read_text(encoding="utf-8"))
    for key, rules in table().items():
        for command in (rule["command"] for rule in rules if rule.get("command")):
            assert command.split()[1] in verbs, f"{key} names `{command}`, which the crew skill does not route"


def test_a_bare_stage_resolves_when_one_workflow_holds_it() -> None:
    assert sentence(resolve(table(), "review.block")[0]) == "run `crew review address` to continue"


def test_an_ambiguous_stage_names_the_candidates() -> None:
    """A stage two workflows both answer must refuse the short form rather than pick one."""
    with pytest.raises(ValueError, match="ambiguous"):
        resolve({**table(), "respond.review.block": [RULE]}, "review.block")


def test_an_unknown_stage_is_a_named_gap() -> None:
    with pytest.raises(ValueError, match=r"no next step defined for deploy\.done; known stages: .*review\.block"):
        resolve(table(), "deploy.done")


def test_every_state_but_implementing_has_a_session_start_step() -> None:
    """The session-start line reads its next step here (IMPLEMENTING is decided in code); a lost state prints none."""
    assert set(state_steps(TABLE)) == {"DRAFTING", "APPROVED", "ON-HOLD", "DONE"}


def test_a_pr_review_routes_the_owners_pr_to_the_review_loop() -> None:
    """A PR review posts nothing: its step is a person's action naming `crew review address`, which the router routes."""
    (rule,) = table()["build.review.pr"]
    assert "command" not in rule and "`crew review address`" in sentence(rule)
    assert "| `crew review address`" in ROUTER.read_text(encoding="utf-8")


def test_every_outcome_kind_renders_a_sentence() -> None:
    assert sentence(RULE) == "run `crew commit` to continue"
    assert sentence({"human": "paste it", "why": "x"}) == "paste it"
    assert sentence({"decide": "retry or stop", "why": "x"}) == "decide: retry or stop"
    assert sentence({"none": "nothing was pushed", "why": "x"}) == "none: nothing was pushed"


@pytest.mark.parametrize(
    ("broken", "needle"),
    [
        ({"rules": {"review": RULE}}, "<workflow>.<stage>.<outcome>"),
        ({"rules": {"build.review.pass": {"command": "crew commit"}}}, "needs a `why`"),
        ({"rules": {"build.review.pass": {**RULE, "human": "also this"}}}, "keep one of"),
        ({"rules": {"deploy.review.pass": RULE}}, "workflow must be"),
        ({"rules": {}}, "non-empty"),
        ({"rules": {"build.review.pass": RULE}, "state": {"DRAFTING": "build.spec.drafted"}}, "state.DRAFTING"),
        ({"rules": {"build.review.pass": [RULE, {**RULE, "when": {"mood": "good"}}]}}, "`when` tests only"),
        ({"rules": {"build.review.pass": [{**RULE, "when": {"status": "DONE"}}]}}, "exactly one rule has no `when`"),
        ({"rules": {"build.review.pass": [RULE, RULE]}}, "exactly one rule has no `when`"),
        ({"rules": {"build.review.pass": [RULE, {**RULE, "when": {"status": "DONE"}}, {**RULE, "when": {"pr_open": True}}]}},
         "neither is more specific"),
        ({"rules": {"build.review.pass": [RULE, {**RULE, "when": {"status": "DONE"}}, {**RULE, "when": {"pr_open": True, "fixed": True}}]}},
         "neither is more specific"),
        ({"rules": {"build.review.pass": [RULE, {**RULE, "when": {"fixed": True}}, {**RULE, "when": {"fixed": True}}]}}, "neither is more specific"),
        ({"rules": {"build.review.pass": {"command": "crew open pr", "chain": True, "why": "x"}}}, "never names a gated one"),
        ({"rules": {"build.review.pass": {"human": "approve", "chain": True, "why": "x"}}}, "never names a gated one or another outcome"),
        ({"rules": {"build.review.pass": RULE, "build.review.warn": {"same_as": "build.review.gone"}}}, "`same_as` names build.review.gone"),
        ({"rules": {"build.review.pass": RULE, "build.review.warn": {"same_as": "build.review.pass"},
                    "build.review.block": {"same_as": "build.review.warn"}}}, "`same_as` names build.review.warn"),
    ],
)
def test_a_malformed_table_is_refused_with_the_offending_key(tmp: Path, broken: dict, needle: str) -> None:
    """A table error names its key and rule, or the fixer has to diff the whole file to find it."""
    path = tmp / "next-steps.json"
    path.write_text(json.dumps(broken))
    with pytest.raises(ValueError) as refused:
        load_table(path)
    assert needle in str(refused.value), refused.value


def test_known_stages_are_short_keys_a_skill_can_quote() -> None:
    """A skill quotes `<stage>.<outcome>`; a stage list that needed the workflow would not resolve."""
    stages = known_stages(table())
    assert "review.block" in stages, stages
    assert all(len(stage.split(".")) == 2 for stage in stages), stages
