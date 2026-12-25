"""Resolver preparation writes evidence only; close validates a fresh thread snapshot."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from crew.core.review import resolve_prepare, review_plan, review_pr_reads, review_records
from crew.lib.cli import ToolError


@pytest.fixture
def prepared(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    calls: list[tuple[str, dict]] = []
    monkeypatch.setenv("HOME", str(tmp / "home"))
    answered = {"id": "THREAD_2", "comments": [{"body": "Why?", "author": {"login": "rev"}}, {"body": "Because.", "author": {"login": "me"}}]}

    def read(kind: str, **kwargs: object) -> SimpleNamespace:
        calls.append((kind, kwargs))
        records = {
            "view": {
                "branch": "feature",
                "title": "Title",
                "files": [{"path": "src/a.py", "additions": 1, "deletions": 0}],
                "headRefOid": "remote",
                "author": {"login": "me"},
            },
            "threads": {"threads": [{"id": "THREAD_1", "comments": [{"body": "Please change this."}]}, answered]},
            "checks": {"checks": [{"name": "Lint", "bucket": "fail", "log": "I001 unsorted imports"}, {"name": "Tests", "bucket": "pass"}], "failing": 1},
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
    assert [kind for kind, _ in prepared] == ["view", "threads", "checks", "head"]
    assert "I001 unsorted imports" in text.split("## Failing checks")[1] and '"Tests"' not in text
    assert all(value in text for value in ('"repo": "owner/repo"', '"pr": 4', '"id": "THREAD_1"', "Please change this."))
    assert all(value in result.prompt for value in (result.package, "owner/repo", "4", str(tmp)))
    assert "## Provenance" in text and '"THREAD_2"' in text.split("## Current thread ids")[1].split("##")[0]
    assert text.split("## Waiting threads")[1].split("##")[0].strip() == '[\n  "THREAD_1"\n]'  # THREAD_2 is answered
    assert review_plan.checks_planned("owner/repo", 4, "remote", ["Lint"])  # the next follow-up at this head stays quiet
    from crew.core.review import review_close

    review_close.discarded("owner/repo", 4)  # option 4: the deferred checks can be planned again at this head
    assert not review_plan.checks_planned("owner/repo", 4, "remote", ["Lint"])


def test_the_open_list_tells_awaiting_reviewer_from_unanswered(monkeypatch: pytest.MonkeyPatch) -> None:
    from crew.core.review import review_close

    asked = {"id": "T1", "comments": [{"author": {"login": "rev"}}]}
    answered = {"id": "T2", "comments": [{"author": {"login": "rev"}}, {"author": {"login": "me"}}]}
    outdated = {"id": "T3", "isOutdated": True, "comments": [{"author": {"login": "me"}}]}
    monkeypatch.setattr(review_close, "thread_pages", lambda *_args: ([asked, answered, outdated], False, None))
    monkeypatch.setattr(review_close, "pr_read", lambda *_args, **_kwargs: SimpleNamespace(record={"author": {"login": "me"}}))
    closed = review_close.Closed("", [])
    review_close.unanswered(closed, "o/r", 4)
    assert closed.open == ["thread T1: unanswered", "thread T2: awaiting reviewer", "thread T3: unanswered"]


def test_an_unread_check_list_is_noted_and_the_threads_still_go(prepared: list[tuple[str, dict]], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    read = resolve_prepare.pr_read

    def checks_fail(kind: str, **kwargs: object) -> SimpleNamespace:
        if kind == "checks":
            raise ToolError("gh", "HTTP 401: Bad credentials", "pr checks")
        return read(kind, **kwargs)

    monkeypatch.setattr(resolve_prepare, "pr_read", checks_fail)
    text = Path(resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4).package).read_text()
    assert "checks unavailable: HTTP 401: Bad credentials" in text and '"id": "THREAD_1"' in text
    assert not review_plan.checks_file("owner/repo", 4).exists()


@pytest.mark.parametrize(("head", "stale"), [("remote", False), ("local", True)])
def test_prepare_reads_the_pr_head_only_when_the_worktree_is_not_at_it(
    prepared: list[tuple[str, dict]], tmp: Path, monkeypatch: pytest.MonkeyPatch, head: str, stale: bool
) -> None:
    monkeypatch.setattr(resolve_prepare, "repo_facts", lambda *args, **kwargs: SimpleNamespace(head=head))
    result = resolve_prepare.resolve_prepare(str(tmp), "owner/repo", 4)
    assert result.stale is stale
    assert ("head" in [kind for kind, _ in prepared]) is stale
    assert ("## PR head" in Path(result.package).read_text()) is stale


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
    # The same changed set refuses a starting threads read before any run is recorded.
    started: list[str] = []
    monkeypatch.setattr(review_records, "append_run", lambda run, event, **values: started.append(event))
    with pytest.raises(ToolError, match="snapshot changed"):
        review_pr_reads.review_threads("o/r", 4, start_run=True, expected_thread_ids=["THREAD_1"])
    assert started == []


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


@pytest.mark.parametrize(
    ("staged", "needs"),
    [
        ({"src/a.py": 3}, ""),
        ({"hooks/guard.sh": 1}, "full_review ^hooks/ matches hooks/guard.sh"),
        ({"src/big.py": 151}, "1 files, 151 changed lines"),
    ],
    ids=["small", "full-review-path", "151-lines"],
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
