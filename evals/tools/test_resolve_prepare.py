"""Resolver preparation writes evidence only; close validates a fresh thread snapshot."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from crew.core.review import resolve_prepare, review_pr_reads, review_records
from crew.lib.cli import StepFailed, ToolError


@pytest.fixture
def prepared(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    calls: list[tuple[str, dict]] = []

    def read(kind: str, **kwargs: object) -> SimpleNamespace:
        calls.append((kind, kwargs))
        records = {
            "view": {"branch": "feature", "title": "Title", "files": [{"path": "src/a.py", "additions": 1, "deletions": 0}], "headRefOid": "remote"},
            "threads": {"threads": [{"id": "THREAD_1", "comments": [{"body": "Please change this."}]}]},
            "head": {"files": ["src/a.py"]},
        }
        return SimpleNamespace(record=records[kind])

    monkeypatch.setattr(resolve_prepare, "pr_read", read)
    def guide(root: str, paths: list[str], **kwargs: object) -> SimpleNamespace:
        assert paths == ["src/a.py"]  # gh's file objects reduced to their paths
        return SimpleNamespace(files={"AGENTS.md": "Rules"}, note="")

    monkeypatch.setattr(resolve_prepare, "guidance", guide)
    monkeypatch.setattr(resolve_prepare, "mem_recall", lambda *args, **kwargs: SimpleNamespace(items=[]))
    monkeypatch.setattr(resolve_prepare, "repo_facts", lambda *args, **kwargs: SimpleNamespace(head="local"))
    return calls


def test_prepare_writes_nonempty_snapshot_and_dispatch_prompt(prepared: list[tuple[str, dict]], tmp: Path) -> None:
    result = resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4)
    text = Path(result.package).read_text()
    assert Path(result.package).is_file()
    assert [kind for kind, _ in prepared] == ["view", "threads", "head"]
    assert all(value in text for value in ('"repo": "owner/repo"', '"pr": 4', '"id": "THREAD_1"', "Please change this."))
    assert all(value in result.prompt for value in (result.package, "owner/repo", "4", str(tmp)))
    assert "## Provenance" in text and '[\n  "THREAD_1"\n]' in text.split("## Current thread ids")[1]


@pytest.mark.parametrize(("head", "stale"), [("remote", False), ("", True), ("local", True)])
def test_prepare_reads_the_pr_head_only_when_the_worktree_is_not_at_it(
    prepared: list[tuple[str, dict]], tmp: Path, monkeypatch: pytest.MonkeyPatch, head: str, stale: bool
) -> None:
    monkeypatch.setattr(resolve_prepare, "repo_facts", lambda *args, **kwargs: SimpleNamespace(head=head))
    result = resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4)
    assert result.stale is stale
    assert ("head" in [kind for kind, _ in prepared]) is stale
    assert ("## PR head" in Path(result.package).read_text()) is stale


def test_prepare_names_the_threads_step_when_the_threads_read_fails(prepared: list[tuple[str, dict]], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def read(kind: str, **kwargs: object) -> SimpleNamespace:
        if kind == "threads":
            raise ToolError("gh", "no threads", "threads")
        return SimpleNamespace(record={"branch": "feature", "title": "Title", "files": [], "headRefOid": "remote"})

    monkeypatch.setattr(resolve_prepare, "pr_read", read)
    with pytest.raises(StepFailed, match="threads"):
        resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4)


def test_prepare_reports_package_failure_without_lifecycle_state(prepared: list[tuple[str, dict]], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resolve_prepare, "package_text", lambda *args: (_ for _ in ()).throw(OSError("cannot package")))
    with pytest.raises(StepFailed, match="package"):
        resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4)


@pytest.fixture
def kept(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout holding a kept resolve plan for THREAD_1 whose close may not commit, post or ask gh anything."""
    import subprocess

    from crew.core.review import review_close
    from crew.core.review.review_plan import KeptPlan, plan_file, write_plan
    from crew.lib.git import head_sha

    monkeypatch.setenv("HOME", str(tmp / "home"))
    tree = (tmp / "tree").resolve()
    identity = ["-c", "user.name=t", "-c", "user.email=t@t"]
    for argv in (["init", "-q", "-b", "feat", str(tree)], ["-C", str(tree), *identity, "commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(["git", *argv], check=True, capture_output=True)
    replies = {"THREAD_1": {"comment_id": "1", "body": "Done.", "resolve": True}}
    write_plan(plan_file("o/r", 4), KeptPlan("o/r#4", str(tree), head_sha(tree), ("THREAD_1",), replies, (), False))
    monkeypatch.setattr(review_close, "owned_head", lambda *_args: None)
    monkeypatch.setattr(review_close, "gh", lambda *_args, **_kwargs: pytest.fail("the close posted"))
    monkeypatch.setattr(review_close, "commit_fixes", lambda *_args: (_ for _ in ()).throw(ToolError("failed", "reached commit", "commit")))
    return tree


def test_a_first_close_refuses_a_changed_thread_set_before_any_edit(kept: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from crew.core.review import review_close

    monkeypatch.setattr(review_pr_reads, "thread_pages", lambda *_args: ([{"id": "THREAD_2", "isResolved": False, "isOutdated": False}], False, None))
    with pytest.raises(ToolError, match="snapshot changed"):
        review_close.review_close(kept, "o/r", 4, "t", threads_only=True)


def test_a_resumed_close_is_not_refused_for_threads_its_earlier_run_answered(kept: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from crew.core.review import review_close
    from crew.core.review.review_close_records import begin, replies_hash
    from crew.core.review.review_plan import plan_file, read_plan
    from crew.core.review.review_vocabulary import CloseMode

    replies = read_plan(plan_file("o/r", 4)).replies
    begin("o/r", "o/r#4", [], None, replies_hash(replies), CloseMode.THREADS)  # the partial close: unfinished, same replies
    monkeypatch.setattr(review_pr_reads, "thread_pages", lambda *_args: ([{"id": "THREAD_1", "isResolved": True}], False, None))
    monkeypatch.setattr(review_records, "append_run", lambda *_args, **_values: None)
    with pytest.raises(ToolError, match="reached commit"):
        review_close.review_close(kept, "o/r", 4, "t", threads_only=True)


def test_fresh_thread_snapshot_refuses_before_starting_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(review_pr_reads, "thread_pages", lambda *_args: ([{"id": "THREAD_2", "isResolved": False, "isOutdated": False}], False, None))
    started: list[tuple[str, str, dict]] = []
    monkeypatch.setattr(review_records, "append_run", lambda run, event, **values: started.append((run, event, values)))
    with pytest.raises(ToolError, match="snapshot changed"):
        review_pr_reads.review_threads("owner/repo", 4, start_run=True, expected_thread_ids=["THREAD_1"])
    assert started == []


def test_fresh_thread_snapshot_starts_the_action_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(review_pr_reads, "thread_pages", lambda *_args: ([{"id": "THREAD_1", "isResolved": False, "isOutdated": False}], False, None))
    started: list[tuple[str, str, dict]] = []
    monkeypatch.setattr(review_records, "append_run", lambda run, event, **values: started.append((run, event, values)))
    result = review_pr_reads.review_threads("owner/repo", 4, start_run=True, expected_thread_ids=["THREAD_1"])
    assert result["run"].startswith("resolve owner/repo#4@")
    assert [event for _, event, _ in started] == ["start", "steps"]


@pytest.mark.parametrize(
    ("staged", "needs"),
    [
        ({"src/a.py": 3}, ""),
        ({"hooks/guard.sh": 1}, "full_review ^hooks/ matches hooks/guard.sh"),
        ({"AGENTS.md": 1}, "AGENTS.md changed"),
        ({f"src/f{n}.py": 1 for n in range(6)}, "6 files, 6 changed lines"),
        ({"src/big.py": 151}, "1 files, 151 changed lines"),
    ],
    ids=["small", "full-review-path", "agents-md", "six-files", "151-lines"],
)
def test_the_close_asks_for_a_staged_review_only_past_the_light_tier(tmp: Path, staged: dict[str, int], needs: str) -> None:
    """Resolve's approved edits commit without a `changes` review when they are small and touch no `full_review` path."""
    import subprocess

    from crew.core.review.review_plan import review_needed

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp / "AGENTS.md").write_text("# Repo\n\nfull_review: ^hooks/\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    for path, count in staged.items():
        (tmp / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp / path).write_text("".join(f"x{n}\n" for n in range(count)) if path != "AGENTS.md" else "# Repo\n\nfull_review: ^hooks/\nmore\n")
    git("add", "-A")
    found = review_needed(tmp, list(staged))
    assert (needs in found) if needs else found == "", found
