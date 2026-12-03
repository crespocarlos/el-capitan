"""`stage` on a real repository: the staged-index scan reads git's NUL-terminated `--raw` output."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from crew.core.review.review_commit import Commit, Stop, stage


def git(tree: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=a", *args], cwd=tree, check=True, capture_output=True)


@pytest.fixture
def tree(tmp: Path) -> Path:
    git(tmp, "init", "-q")
    (tmp / "a.txt").write_text("one\n", encoding="utf-8")
    git(tmp, "add", ".")
    git(tmp, "commit", "-qm", "init")
    return tmp


def test_stage_accepts_a_modified_file(tree: Path) -> None:
    (tree / "a.txt").write_text("two\n", encoding="utf-8")
    assert stage(Commit(tree, "main", "origin", "fix: a", "")) == ""


def test_stage_refuses_a_staged_secret_file(tree: Path) -> None:
    (tree / "deploy.pem").write_text("x\n", encoding="utf-8")
    git(tree, "add", "-f", "deploy.pem")
    with pytest.raises(Stop, match="deploy.pem"):
        stage(Commit(tree, "main", "origin", "fix: a", ""))
