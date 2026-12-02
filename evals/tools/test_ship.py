"""`crew-task.py ship` and `review-close` against a local origin and a stub `gh`: the happy path, each stop, and a
re-run that resumes.

Every world is a bare repository served as `git@github.com:acme/widgets.git` through a fake ssh, a main checkout and
a worktree on the task's branch with one change; the spec's `tests` commands are chosen per test (ship runs none). Nothing reaches
GitHub: `gh pr create` prints a fixed PR URL, `pr list` answers it once `GH_OPEN` exists, `pr view` says CLOSED once
`GH_CLOSED` exists (with `--json ...author`, the PR in `GH_VIEW`), `api user` is `me`, the threads read answers
`GH_THREADS`, a thread reply or resolve and `pr comment` succeed (a reply to comment 10 fails while `GH_FAIL` exists).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from cli_runner import run as cli
from task_fixture import record_status, spec_doc

from crew.core.review import review_records, review_workspace
from crew.core.review.review_models import to_finding
from crew.core.task import task_progress, task_review, task_ship, task_state
from crew.core.task.task_ship_checks import MAX_BYTES
from crew.core.task.task_status import read_status

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"


PR = "https://github.com/acme/widgets/pull/7"
URL = "git@github.com:acme/widgets.git"
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
          "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_SSH_VARIANT": "simple"}
LISTED = json.dumps([{"url": PR, "headRepositoryOwner": {"login": "acme"}}])
GH_STUB = f"""#!/bin/sh
echo "$*" >> "$GH_CALLS"
case "$1 $2" in
  "pr create") echo "{PR}" ;;
  "pr list") if [ -f "$GH_OPEN" ]; then echo '{LISTED}'; else echo '[]'; fi ;;
  "pr view") case "$*" in *author*) cat "$GH_VIEW" ;; *) if [ -f "$GH_CLOSED" ]; then echo CLOSED; else echo OPEN; fi ;; esac ;;
  "pr comment") echo "{PR}#issuecomment-1" ;;
  "api user") echo me ;;
  "api graphql") case "$*" in *query=@*) cat "$GH_THREADS" ;; *) echo '{{}}' ;; esac ;;
  "api repos/acme/widgets/pulls/"*) case "$*" in *comments/10/*) if [ -f "$GH_FAIL" ]; then exit 1; fi ;; esac; echo '{{}}' ;;
  *) exit 1 ;;
esac
"""
FAKE_SSH = '#!/bin/sh\nfor arg; do last=$arg; done\ncd "$FAKE_SSH_ROOT" && exec sh -c "$last"\n'
TOKEN = "ghp_" + "a1" * 18


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def git(where: Path, *arguments: str, env: dict) -> str:
    return subprocess.run(["git", "-C", str(where), *arguments], check=True, capture_output=True, text=True,
                          env={**os.environ, **env}).stdout.strip()


def world(tmp: Path, *commands: str, boxes: str = "- [x] a", post_pr: list[str] | None = None) -> tuple[Path, Path, dict]:
    """(task dir, worktree, env): an IMPLEMENTING task on feat/x whose worktree changed a.txt and added new.txt."""
    origin, main, tree, task = tmp / "remote" / "acme" / "widgets.git", tmp / "main", tmp / "wt", tmp / "tasks" / "t1"
    executable(tmp / "bin" / "gh", GH_STUB)
    executable(tmp / "bin" / "ssh", FAKE_SSH)
    env = {**GIT_ID, "HOME": str(tmp), "PATH": f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
           "GIT_SSH": str(tmp / "bin" / "ssh"), "FAKE_SSH_ROOT": str(tmp / "remote"),
           "GH_CALLS": str(tmp / "calls"), "GH_OPEN": str(tmp / "open"), "GH_CLOSED": str(tmp / "closed"),
           "GH_VIEW": str(tmp / "view.json"), "GH_THREADS": str(tmp / "threads.json"), "GH_FAIL": str(tmp / "fail")}
    origin.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", URL, str(main)], check=True, capture_output=True, env={**os.environ, **env})
    (main / "a.txt").write_text("one\n", encoding="utf-8")
    (main / ".gitignore").write_text("debug.log\n", encoding="utf-8")
    for arguments in (["add", "."], ["commit", "-q", "-m", "base"], ["push", "-q", "origin", "HEAD:main"],
                      ["remote", "set-head", "origin", "main"], ["worktree", "add", "-q", "-b", "feat/x", str(tree)]):
        git(main, *arguments, env=env)
    (tree / "a.txt").write_text("two\n", encoding="utf-8")
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    (tree / "debug.log").write_text("ignored\n", encoding="utf-8")
    task.mkdir(parents=True)
    layers = dict(zip(("unit", "integration"), commands))
    metadata = {"post_pr": post_pr} if post_pr is not None else {}
    if layers:
        metadata["tests"] = layers
    (task / "SPEC.md").write_text(spec_doc("T", "IMPLEMENTING", f"{boxes}\n", **metadata), encoding="utf-8")
    record_status(task, "IMPLEMENTING")
    meta = {"slug": "t1", "branch": "feat/x", "worktree": str(tree), "repo_remote_url": URL}
    (task / ".task-id").write_text(json.dumps(meta), encoding="utf-8")
    (tmp / "body.md").write_text("The body.\n", encoding="utf-8")
    return task, tree, env


def ship(tmp: Path, env: dict, *target: str, base: str = "main",
         cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run task-ship with the approved base and target: TASK_DIR (and `--phase`), or nothing for the checkout's branch."""
    named = [f"--task-dir={word}" if not word.startswith("--") else word for word in target]
    shipped = ["--title", "feat(x): ship it", "--body-file", str(tmp / "body.md"), "--base", base, "--repo", "acme/widgets"]
    return cli(TOOL, "task-ship", *shipped, *named, env=env, cwd=cwd)


def progress(task: Path) -> str:
    return (task / "PROGRESS.md").read_text(encoding="utf-8") if (task / "PROGRESS.md").is_file() else ""


def steps(task: Path, branch: str = "feat/x") -> list[str]:
    """The steps recorded for `branch`, in order: each entry is `SHIP: <branch> <step> [value]`."""
    entries = [line.split("SHIP: ", 1)[1].split() for line in progress(task).splitlines() if "SHIP: " in line]
    return [words[1] for words in entries if words[0] == branch]


def status(task: Path) -> str:
    return read_status(task / "SPEC.md") or ""


def calls(tmp: Path) -> str:
    return (tmp / "calls").read_text(encoding="utf-8") if (tmp / "calls").is_file() else ""


def test_happy_path_rerun_and_a_closed_pr(tmp: Path) -> None:
    """The spec's tests fail, and ship still opens the PR: it runs none, verification is the controller's and CI's."""
    task, tree, env = world(tmp, "false", post_pr=["Scout suite passes on stateful classic"])
    result = ship(tmp, env, str(task))
    assert result.returncode == 0, result
    assert steps(task) == list(task_ship.STEPS) and status(task) == "DONE", (steps(task), result)
    pushed = git(tree, "ls-tree", "-r", "--name-only", "origin/feat/x", env=env).split()
    assert "new.txt" in pushed and "debug.log" not in pushed, pushed
    message = git(tree, "log", "-1", "--format=%B", "origin/feat/x", env=env)
    assert message.startswith("feat(x): ship it") and "Co-Authored-By: Claude" in message, message
    assert "pr create --draft --title feat(x): ship it" in calls(tmp), calls(tmp)
    assert "--base main --repo acme/widgets --head feat/x" in calls(tmp), calls(tmp)
    again = ship(tmp, env, str(task))
    assert again.returncode == 0 and again.stdout.count("already done") == len(task_ship.STEPS), again
    (tmp / "closed").touch()
    reopened = ship(tmp, env, str(task))
    assert reopened.returncode == 0 and calls(tmp).count("pr create") == 2, "a closed PR is opened again"


@pytest.mark.parametrize("label,base,branch,words", [
    ("a base other than the approved one", "develop", "feat/x", "--base develop disagrees with the default branch"),
    ("another branch", "main", "other", "not the task's branch feat/x"),
    ("a Status written outside crew-task", "main", "feat/x",
     "TAMPERED (spec says IMPLEMENTING, crew-task recorded DRAFTING)"),
])
def test_refuses_before_staging(tmp: Path, label: str, base: str, branch: str, words: str) -> None:
    task, tree, env = world(tmp, "true")
    if "TAMPERED" in words:
        (task / "PROGRESS.md").unlink()
    if branch != "feat/x":
        git(tree, "checkout", "-q", "-b", branch, env=env)
    result = ship(tmp, env, str(task), base=base)
    assert result.returncode == 2 and words in result.stderr and steps(task) == [], (label, result)


@pytest.mark.parametrize("name,size,words", [(".env.local", 8, "(looks like a secret)"),
                                             ("big.bin", MAX_BYTES + 1, "(larger than 1 MB)")])
def test_stops_on_a_risky_untracked_file(tmp: Path, name: str, size: int, words: str) -> None:
    task, tree, env = world(tmp, "true")
    (tree / name).write_bytes(b"x" * size)
    result = ship(tmp, env, str(task))
    assert result.returncode == 1 and f"{name} {words}" in result.stderr, result
    assert not git(tree, "diff", "--cached", "--name-only", env=env) and steps(task) == [], "nothing is staged"


def test_stops_on_a_token_in_a_tracked_file(tmp: Path) -> None:
    task, tree, env = world(tmp, "true")
    (tree / "a.txt").write_text(f"token = {TOKEN}\n", encoding="utf-8")
    result = ship(tmp, env, str(task))
    assert result.returncode == 1 and "a.txt contain a credential-like token" in result.stderr, result
    assert steps(task) == ["stage"], steps(task)


def test_stops_on_a_conflict(tmp: Path) -> None:
    task, _, env = world(tmp, "true")
    (tmp / "main" / "a.txt").write_text("three\n", encoding="utf-8")
    git(tmp / "main", "commit", "-q", "-am", "moved on", env=env)
    git(tmp / "main", "push", "-q", "origin", "HEAD:main", env=env)
    result = ship(tmp, env, str(task))
    assert result.returncode == 1 and "conflicts in: a.txt" in result.stderr, result
    assert steps(task) == ["stage", "commit"] and status(task) == "IMPLEMENTING", steps(task)


def test_root_other_than_the_recorded_worktree_is_refused(tmp: Path) -> None:
    task, tree, env = world(tmp, "true")
    result = ship(tmp, env, str(task), f"--root={tmp / 'main'}")
    assert result.returncode == 2 and f"root {tmp / 'main'} is not the task's recorded worktree {tree}" in result.stderr, result
    assert steps(task) == [] and "pr " not in calls(tmp), "nothing shipped from either tree"


def advance_base(tmp: Path, env: dict, name: str) -> None:
    (tmp / "main" / name).write_text("base\n", encoding="utf-8")
    git(tmp / "main", "add", name, env=env)
    git(tmp / "main", "commit", "-q", "-m", f"base adds {name}", env=env)
    git(tmp / "main", "push", "-q", "origin", "HEAD:main", env=env)


def test_a_rerun_merges_the_base_once_and_reuses_the_open_pr(tmp: Path) -> None:
    task, tree, env = world(tmp, "true")
    refused = tmp / "refuse-push"
    executable(tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive",
               f'#!/bin/sh\nwhile read -r _ _ ref; do [ "$ref" = refs/heads/feat/x ] && [ -e {refused} ] && exit 1; done\nexit 0\n')
    refused.touch()
    advance_base(tmp, env, "b.txt")
    result = ship(tmp, env, str(task))
    assert result.returncode == 1 and "git push failed" in result.stderr, result
    assert steps(task) == ["stage", "commit", "merge"] and "pr " not in calls(tmp), steps(task)
    advance_base(tmp, env, "c.txt")
    refused.unlink()
    (tmp / "open").touch()
    resumed = ship(tmp, env, str(task))
    assert resumed.returncode == 0 and status(task) == "DONE" and "pr create" not in calls(tmp), resumed
    assert all(f"{step} already done" in resumed.stdout for step in ("stage", "commit", "merge")), resumed.stdout
    files = git(tree, "ls-tree", "--name-only", "HEAD", env=env).split()
    assert git(tree, "rev-list", "--merges", "--count", "HEAD", env=env) == "1" and "b.txt" in files and "c.txt" not in files, files


def record_review(tmp: Path, stamp: str, tree: Path, files: dict[str, str] | None = None, task_dir: Path | None = None,
                  finished: bool = True, light: bool = False, mode: str = "self", without_files: bool = False) -> Path:
    """A `mode` review of the checkout `tree` under `~/.agent/reviews/widgets/<stamp>`, as `crew review` records one with
    no task (`task_dir` names one otherwise): its manifest `files` (default: the blob id of each path `tree` changed
    since `origin/main`; `without_files` writes a manifest with no `files` key), `light` a light-tier run config."""
    review = tmp / ".agent" / "reviews" / "widgets" / stamp
    review.mkdir(parents=True)
    record = {"mode": mode, "task_dir": str(task_dir) if task_dir else None, "target": str(tree.resolve())}
    (review / "run.json").write_text(json.dumps(record), encoding="utf-8")
    seen = changed_blobs(tree) if files is None else files
    (review / "manifest.json").write_text(json.dumps({"root": str(tree.resolve()), **({} if without_files else {"files": seen})}), encoding="utf-8")
    if light:
        (review / "assemble.json").write_text(json.dumps({"light": "a small change"}), encoding="utf-8")
    if finished:
        (review / "consolidation.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
        (review / "REVIEW.md").write_text("Verdict: PASS\n", encoding="utf-8")
    return review.resolve()


def changed_blobs(tree: Path) -> dict[str, str]:
    """`{path: blob id}` of each file `tree` changed since `origin/main`, committed or not."""
    changed = git(tree, "diff", "--name-only", "origin/main", env=GIT_ID).split()
    changed += git(tree, "ls-files", "--others", "--exclude-standard", env=GIT_ID).split()
    return {path: git(tree, "hash-object", path, env=GIT_ID) for path in changed if (tree / path).is_file()}


def no_task_case(case: str, tmp: Path, task: Path, tree: Path, env: dict) -> Path | None:
    """Record the reviews of `case` for the checkout `tree`; the review a shipping case's first step names."""
    if case in ("uncommitted edits", "light tier"):
        return record_review(tmp, "20261201000001", tree, light=case == "light tier")
    if case == "an earlier merged branch":
        advance_base(tmp, env, "old.txt")
        record_review(tmp, "20261201000001", tree, files={"old.txt": git(tmp / "main", "hash-object", "old.txt", env=env)})
    elif case == "edited after the review":
        record_review(tmp, "20261201000001", tree)
        (tree / "a.txt").write_text("three\n", encoding="utf-8")
    elif case == "no files":
        record_review(tmp, "20261201000001", tree, without_files=True)
    elif case == "a changes review":
        record_review(tmp, "20261201000001", tree, mode="changes")
    elif case == "held back":
        (tree / "big.bin").write_bytes(b"x" * (300 * 1024))
        record_review(tmp, "20261201000001", tree, files={path: sha for path, sha in changed_blobs(tree).items() if path != "big.bin"})
    elif case == "deleted after its review":
        record_review(tmp, "20261201000001", tree)
        (tree / "a.txt").unlink()
    elif case in ("a reviewed deletion", "deletion only"):
        (tree / "a.txt").unlink()
        if case == "deletion only":
            (tree / "new.txt").unlink()
        return record_review(tmp, "20261201000001", tree)
    elif case == "unfinished newest":
        record_review(tmp, "20261201000001", tree)
        record_review(tmp, "20261201000002", tree, finished=False)
    elif case == "another checkout":
        record_review(tmp, "20261201000001", tmp / "main")
    elif case == "a task's":
        record_review(tmp, "20261201000001", tree, task_dir=task)
    return None


@pytest.mark.parametrize(("case", "words"), [
    ("no review", "no crew review of"),
    ("uncommitted edits", "covers the 2 changed file(s)"),
    ("light tier", "covers the 2 changed file(s)"),
    ("an earlier merged branch", "not in review {review}: a.txt, new.txt"),
    ("edited after the review", "changed since review {review}: a.txt"),
    ("no files", "{review} records no reviewed files"),
    ("deletion only", "covers the 1 changed file(s)"),
    ("a reviewed deletion", "covers the 2 changed file(s)"),
    ("deleted after its review", "changed since review {review}: a.txt"),
    ("held back", "review held back big.bin (untracked, too large); `git add -N big.bin` and run crew review"),
    ("a changes review", "is a `changes` review"),
    ("unfinished newest", "is unfinished (no consolidation.json)"),
    ("another checkout", "no crew review of"),
    ("a task's", "belongs to the task"),
])
def test_no_task_ship_needs_a_finished_review_of_this_branch(tmp: Path, case: str, words: str) -> None:
    """With no task, ship needs the newest code review of the checkout to be finished, of no task, and to have seen
    every path the checkout changed since the merge base with the base, at its current bytes."""
    task, tree, env = world(tmp, "true")
    review = no_task_case(case, tmp, task, tree, env)
    before = git(tree, "rev-parse", "HEAD", env=env)
    result = ship(tmp, env, f"--root={tree}", "--json", cwd=ROOT)
    if review is None:
        error = json.loads(result.stdout)["error"]["message"]
        newest = sorted((tmp / ".agent" / "reviews" / "widgets").glob("*")) or [Path()]
        expected = words.format(review=newest[-1].resolve())
        assert result.returncode == 2 and expected in error and "crew review" in error, (expected, error)
        assert "pr create" not in calls(tmp) and git(tree, "rev-parse", "HEAD", env=env) == before, "nothing committed"
        return
    first = json.loads(result.stdout)["data"]["steps"][0]
    assert result.returncode == 0 and first == f"review {review} {words}", (first, result)


def test_no_task_review_of_uncommitted_edits_covers_a_rerun_after_ships_own_commit(tmp: Path) -> None:
    """Ship's own commit, and its merge of a moved base, change no reviewed bytes: a rerun after a failed push ships."""
    _, tree, env = world(tmp, "true")
    review = record_review(tmp, "20261201000001", tree)
    refused = tmp / "refuse-push"
    executable(tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive",
               f'#!/bin/sh\nwhile read -r _ _ ref; do [ "$ref" = refs/heads/feat/x ] && [ -e {refused} ] && exit 1; done\nexit 0\n')
    refused.touch()
    advance_base(tmp, env, "b.txt")
    stopped = ship(tmp, env, f"--root={tree}", cwd=ROOT)
    assert stopped.returncode == 1 and "git push failed" in stopped.stderr and not git(tree, "status", "--porcelain", env=env), stopped
    refused.unlink()
    result = ship(tmp, env, f"--root={tree}", "--json", cwd=ROOT)
    assert result.returncode == 0 and json.loads(result.stdout)["data"]["steps"][0] == f"review {review} covers the 2 changed file(s)", result


def test_no_task_base_merge_that_changes_a_reviewed_file_refuses_before_push(tmp: Path) -> None:
    """A base merge that changes reviewed bytes refuses after the merge, the same way on a rerun; a fresh review ships."""
    _, tree, env = world(tmp, "true")
    lines = [f"line {number}\n" for number in range(1, 11)]
    (tmp / "main" / "m.txt").write_text("".join(lines), encoding="utf-8")
    for arguments in (["add", "m.txt"], ["commit", "-q", "-m", "base adds m.txt"], ["push", "-q", "origin", "HEAD:main"]):
        git(tmp / "main", *arguments, env=env)
    git(tree, "fetch", "-q", "origin", env=env)
    git(tree, "merge", "-q", "--ff-only", "origin/main", env=env)
    (tree / "m.txt").write_text("".join(["branch 1\n", *lines[1:]]), encoding="utf-8")
    review = record_review(tmp, "20261201000001", tree)
    (tmp / "main" / "m.txt").write_text("".join([*lines[:-1], "base 10\n"]), encoding="utf-8")
    for arguments in (["commit", "-q", "-am", "base edits m.txt"], ["push", "-q", "origin", "HEAD:main"]):
        git(tmp / "main", *arguments, env=env)
    expected = f"the base merge changed m.txt since review {review}; run crew review"
    for attempt in ("first", "rerun"):
        result = ship(tmp, env, f"--root={tree}", "--json", cwd=ROOT)
        error = json.loads(result.stdout)["error"]["message"]
        assert result.returncode == 2 and expected in error and "pr create" not in calls(tmp), (attempt, error)
    assert "feat/x" not in git(tree, "ls-remote", "--heads", "origin", env=env), "nothing pushed"
    fresh = record_review(tmp, "20261201000002", tree)
    shipped = ship(tmp, env, f"--root={tree}", "--json", cwd=ROOT)
    assert shipped.returncode == 0 and json.loads(shipped.stdout)["data"]["steps"][0] == f"review {fresh} covers the 3 changed file(s)", shipped


def test_no_task_unreviewed_ships_with_the_reason_in_the_pr_body_once(tmp: Path) -> None:
    """`unreviewed=<reason>` ships with no review: the steps name it and each body sent to `gh` carries one line, also
    when a re-run creates the PR again; `body_file` is never rewritten."""
    _, tree, env = world(tmp, "true")
    body = (tmp / "body.md").read_bytes()
    shipped = ship(tmp, env, f"--root={tree}", "--unreviewed=hotfix", "--json", cwd=ROOT)
    assert shipped.returncode == 0 and json.loads(shipped.stdout)["data"]["steps"][0] == "shipped without a review: hotfix", shipped
    (tmp / "closed").touch()
    again = ship(tmp, env, f"--root={tree}", "--unreviewed=hotfix", cwd=ROOT)
    assert again.returncode == 0 and calls(tmp).count("pr create") == 2, calls(tmp)
    assert calls(tmp).count("Shipped without a review: hotfix") == 2 and (tmp / "body.md").read_bytes() == body, calls(tmp)


def test_no_task_unreviewed_line_already_in_the_body_is_not_repeated(tmp: Path) -> None:
    _, tree, env = world(tmp, "true")
    (tmp / "body.md").write_text("The body.\n\nShipped without a review: hotfix\n", encoding="utf-8")
    shipped = ship(tmp, env, f"--root={tree}", "--unreviewed=hotfix", cwd=ROOT)
    assert shipped.returncode == 0 and calls(tmp).count("Shipped without a review: hotfix") == 1, calls(tmp)


@pytest.mark.parametrize(("label", "words"), [
    ("blank", "unreviewed=<reason> needs a non-blank reason"),
    ("with a task", "unreviewed=<reason> is for a ship with no task_dir"),
])
def test_no_task_unreviewed_refusals(tmp: Path, label: str, words: str) -> None:
    task, tree, env = world(tmp, "true")
    target = [f"--root={tree}", "--unreviewed=  "] if label == "blank" else [str(task), "--unreviewed=hotfix"]
    result = ship(tmp, env, *target, cwd=ROOT)
    assert result.returncode == 2 and words in result.stderr and "pr create" not in calls(tmp), (label, result)


def test_no_task_ships_the_checkout_named_by_root(tmp: Path) -> None:
    _, tree, env = world(tmp, "true")
    record_review(tmp, "20261201000001", tree)
    refused = ship(tmp, env, cwd=tree)
    assert refused.returncode == 2 and "pass root" in refused.stderr, "the cwd is never the checkout"
    result = ship(tmp, env, f"--root={tree}", cwd=ROOT)
    assert result.returncode == 0 and "pr create" in calls(tmp) and PR in result.stdout, result
    assert "none: the build is done; the draft PR is open" in result.stdout, "`crew open pr` is fire and forget"


def test_a_next_step_lookup_failure_after_the_pr_opened_is_a_warning(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The PR is open and the task DONE: a gap in the next-step table must not fail the ship."""
    task, _, env = world(tmp, "true")

    def gap(*_: object) -> object:
        raise ValueError("no next step defined for build.open-pr.opened")

    monkeypatch.setattr(task_ship, "task_answer", gap)
    result = ship(tmp, env, "--json", str(task))
    data = json.loads(result.stdout)["data"]
    assert result.returncode == 0 and status(task) == "DONE", result
    assert data["next"] == "" and data["warning"] == "no next step: no next step defined for build.open-pr.opened", data


def test_the_review_gate_reads_the_task_worktree_not_the_cwd(tmp: Path) -> None:
    """A review of the worktree's HEAD covers it even when ship runs from another repository, where that commit is
    unknown."""
    task, tree, env = world(tmp, "true")
    (task / "REVIEW.md").write_text(f"Verdict: PASS\n\nReviewed at: {git(tree, 'rev-parse', 'HEAD', env=env)}\n", encoding="utf-8")
    result = ship(tmp, env, str(task), cwd=ROOT)
    assert result.returncode == 0 and status(task) == "DONE", result


def test_refuses_while_an_adversarial_finding_is_neither_emitted_nor_given_an_outcome(tmp: Path) -> None:
    task, tree, env = world(tmp, "true")
    code_review(task, "r0", "self", tree)
    review = code_review(task, "r1", "self", tree, finished=False)
    (task / "run.json").write_text(json.dumps({"review_dir": str(review)}), encoding="utf-8")
    held = ship(tmp, env, str(task))
    assert held.returncode == 2 and f"the review {review} of" in held.stderr and "finish that review or run a new one" in held.stderr, held
    assert not steps(task), "the worktree's own unfinished review holds ship; it never falls back to the older r0"
    (review / "consolidation.json").write_text("{", encoding="utf-8")
    corrupt = ship(tmp, env, str(task))
    assert corrupt.returncode == 2 and f"cannot read the findings of {review}" in corrupt.stderr and "Traceback" not in corrupt.stderr, corrupt
    cut = {"title": "Gate fails open", "label": "attention", "persona": ["adversarial"], "disposition": "dropped",
           "reason": "past the review's cap", "fingerprint": "f1"}
    other = {**cut, "title": "Polish", "persona": ["code-quality"], "fingerprint": "f2"}
    old = {**cut, "title": "Pre-existing race", "disposition": "defer", "reason": "pre-existing", "fingerprint": "f3"}
    relabelled = {**cut, "title": "Relabelled", "label": "needs more info", "uncapped": True, "reason": "refused: …", "fingerprint": "f4"}
    merged = {**relabelled, "title": "Merged", "disposition": "merged", "fingerprint": "f5"}
    refuted = {**relabelled, "title": "Refuted", "probe": "refuted", "reason": "refuted by the probe", "fingerprint": "f6"}
    (review / "consolidation.json").write_text(json.dumps({"findings": [cut, other, old, relabelled, merged, refuted]}), encoding="utf-8")
    refused = ship(tmp, env, str(task))
    assert refused.returncode == 2 and f"{review} neither emitted" in refused.stderr and "\n- Gate fails open [f1]\n" in refused.stderr, refused
    assert "\n- Relabelled [f4]" in refused.stderr, "the stamp, not the label it ends with, holds ship"
    assert "Polish" not in refused.stderr and not steps(task), "another lens's cut finding does not hold ship"
    assert "Pre-existing race" not in refused.stderr, "a deferred pre-existing finding never holds ship"
    assert "Merged" not in refused.stderr and "Refuted" not in refused.stderr, "a merged or refuted finding never holds ship"
    assert all(outcome in refused.stderr for outcome in ("fixed", "deferred", "rejected")), "the refusal names the outcome to record"
    records = [{"review_dir": str(review), "fingerprint": fingerprint, "outcome": "deferred"} for fingerprint in ("f1", "f4")]
    (task / "review" / "outcomes.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    assert ship(tmp, env, str(task)).returncode == 0 and status(task) == "DONE"


def test_phases_keep_the_task_implementing_and_start_fresh_on_a_new_branch(tmp: Path) -> None:
    task, tree, env = world(tmp, "true", boxes="- [x] phase one\n- [ ] phase two", post_pr=["Scout suite passes on stateful classic"])
    refused = ship(tmp, env, str(task))
    assert refused.returncode == 2 and "1 unchecked criteria" in refused.stderr, "plain ship needs every box"
    first = ship(tmp, env, str(task), "--phase")
    assert first.returncode == 0 and status(task) == "IMPLEMENTING", first
    assert f"PR: {PR}" in progress(task) and steps(task) == list(task_ship.STEPS[:-1]), progress(task)
    git(tree, "checkout", "-q", "-b", "feat/y", env=env)
    (tree / "b.txt").write_text("phase two\n", encoding="utf-8")
    meta = json.loads((task / ".task-id").read_text(encoding="utf-8"))
    (task / ".task-id").write_text(json.dumps({**meta, "branch": "feat/y"}), encoding="utf-8")
    second = ship(tmp, env, str(task), "--phase")
    assert second.returncode == 0 and "already done" not in second.stdout, second
    assert steps(task, "feat/y") == list(task_ship.STEPS[:-1]) and calls(tmp).count("pr create") == 2, progress(task)


def code_review(task: Path, stamp: str, mode: str, root: Path | None, commit: str = "", finished: bool = True) -> Path:
    """A review run of `task` under its `review/<stamp>`: `root` its manifest's checkout (None: a legacy run with none),
    `commit` its `Reviewed at:`, and `finished` whether it wrote `consolidation.json`."""
    review = task / "review" / stamp
    review.mkdir(parents=True)
    (review / "run.json").write_text(json.dumps({"mode": mode, "task_dir": str(task)}), encoding="utf-8")
    if root is not None:
        (review / "manifest.json").write_text(json.dumps({"root": str(root.resolve()), "files": {}}), encoding="utf-8")
    if finished:
        (review / "consolidation.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
        (review / "REVIEW.md").write_text(f"Verdict: PASS\n\nReviewed at: {commit}\n" if commit else "Verdict: PASS\n", encoding="utf-8")
    return review.resolve()


def test_each_worktree_ships_against_its_own_review(tmp: Path) -> None:
    """One task, branches in parallel worktrees: ship and the done move take the newest finished code review recorded
    for the shipped worktree (with no recorded root, one reviewed at an ancestor of its HEAD), past newer reviews of
    other worktrees, a running one and an idea review; a worktree no review fits is refused with every candidate named."""
    task, first, env = world(tmp, "true")
    trees, heads = {"feat/x": first, "feat/y": tmp / "wt2", "feat/z": tmp / "wt3"}, {}
    for branch, tree in trees.items():  # feat/z starts from feat/x: the review of feat/x reviewed an ancestor of it
        if branch != "feat/x":
            git(tmp / "main", "worktree", "add", "-q", "-b", branch, str(tree), *(["feat/x"] if branch == "feat/z" else []), env=env)
        (tree / f"{branch[-1]}.txt").write_text("reviewed\n", encoding="utf-8")
        git(tree, "add", ".", env=env)
        git(tree, "commit", "-q", "-m", f"work on {branch}", env=env)
        heads[branch] = git(tree, "rev-parse", "HEAD", env=env)
    reviews = {branch: code_review(task, f"2026113000000{n}", mode, trees[branch], heads[branch])
               for n, (branch, mode) in enumerate((("feat/x", "self"), ("feat/y", "changes")), 1)}
    running = code_review(task, "20261130000003", "self", tmp / "another-worktree", finished=False)
    idea = code_review(task, "20261130000004", "idea", None, git(tmp / "main", "rev-parse", "HEAD", env=env))
    (task / "run.json").write_text(json.dumps({"review_dir": str(idea)}), encoding="utf-8")
    meta = json.loads((task / ".task-id").read_text(encoding="utf-8"))

    def on(branch: str, *extra: str) -> subprocess.CompletedProcess:
        (task / ".task-id").write_text(json.dumps({**meta, "branch": branch, "worktree": str(trees[branch])}), encoding="utf-8")
        return ship(tmp, env, str(task), *extra)

    refused = on("feat/z")
    assert refused.returncode == 2 and not steps(task, "feat/z") and str(idea) not in refused.stderr, refused
    assert f"{running}: unfinished (no consolidation.json)" in refused.stderr, refused.stderr
    assert all(f"{reviews[branch]}: a review of {trees[branch].resolve()}" in refused.stderr for branch in reviews), refused.stderr
    legacy = code_review(task, "20261130000005", "self", None, heads["feat/z"])
    shipped = {branch: on(branch, "--phase", "--json") for branch in ("feat/z", "feat/x")} | {"feat/y": on("feat/y", "--json")}
    assert all(result.returncode == 0 for result in shipped.values()) and status(task) == "DONE", shipped
    data = {branch: json.loads(result.stdout)["data"]["steps"][0] for branch, result in shipped.items()}
    assert data["feat/z"] == f"review read from {legacy}", data
    assert all(data[branch].startswith(f"review read from {reviews[branch]}; passed over {legacy}: Reviewed at") for branch in reviews), data


def test_close_takes_an_ancestor_review_of_another_worktree_and_a_stopped_run_holds(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`crew review close` runs in the PR's checkout: with no review of it, the review of the worktree its HEAD descends
    from closes the task, where ship stays strict; a newer run that stopped before recording its checkout holds both."""
    task, tree, env = world(tmp, "true")
    monkeypatch.setenv("HOME", str(tmp))
    git(tree, "add", ".", env=env)
    git(tree, "commit", "-q", "-m", "reviewed", env=env)
    reviewed = code_review(task, "20261130000001", "self", tree, git(tree, "rev-parse", "HEAD", env=env))
    pr_tree = tmp / "pr"
    git(tmp / "main", "worktree", "add", "-q", "-b", "pr-head", str(pr_tree), "feat/x", env=env)
    (pr_tree / "p.txt").write_text("answered\n", encoding="utf-8")
    git(pr_tree, "add", ".", env=env)
    git(pr_tree, "commit", "-q", "-m", "answer the review", env=env)
    strict = task_review.branch_review(task, pr_tree)
    assert strict.missing and f"{reviewed}: a review of {tree.resolve()}" in strict.problem(pr_tree), "ship stays strict"
    chosen = task_review.close_review(task, pr_tree)
    assert chosen.directory == reviewed and task_review.done_problems(task_state.load(task), pr_tree, chosen) == [], chosen
    stopped = code_review(task, "20261130000002", "self", None, finished=False)
    for held in (task_review.branch_review(task, tree), task_review.close_review(task, pr_tree)):
        assert held.held == stopped and "finish that review or run a new one" in held.problem(tree), held


OWN_PR = {"headRefName": "feat/x", "headRepository": {"name": "widgets"}, "headRepositoryOwner": {"login": "acme"}, "author": {"login": "me"}}
POSTS = ("/replies", "threadId=", "pr comment")  # a reply, a resolve, the summary


def crew_review(tmp: Path, name: str, mode: str, target: str, decided: dict[str, tuple[str, str] | None]) -> Path:
    """A finished review whose `run.json` names `mode` and `target`, one `a.txt:1` finding per title with its outcome
    and reason (None: no decision); called again on `name`, it records the new decisions."""
    review = tmp / ".agent" / "reviews" / "widgets" / name
    review.mkdir(parents=True, exist_ok=True)
    (review / "run.json").write_text(json.dumps({"mode": mode, "target": target}), encoding="utf-8")
    found = [{"title": title, "label": "attention", "file": "a.txt", "line": 1, "disposition": "patch"} for title in decided]
    (review / "consolidation.json").write_text(json.dumps({"findings": found}), encoding="utf-8")
    records = [{"review_dir": str(review), "fingerprint": to_finding(each, 1).fingerprint, "outcome": decided[each["title"]][0],
                "reason": decided[each["title"]][1]} for each in found if decided[each["title"]]]
    with (review.parent / "outcomes.jsonl").open("a", encoding="utf-8") as journal:
        journal.writelines(json.dumps(each) + "\n" for each in records)
    return review


def closes(tmp: Path) -> list[dict]:
    """The lines of `closes.jsonl` beside the reviews."""
    return [json.loads(line) for line in (tmp / ".agent" / "reviews" / "widgets" / "closes.jsonl").read_text(encoding="utf-8").splitlines()]


def close(tmp: Path, env: dict, tree: Path, replies: dict, *named: str, view: dict | None = None,
          threads: bool = True) -> subprocess.CompletedProcess:
    """`review-close` on PR 7, whose head is `view` (default: the owner's feat/x); T_3 stays unresolved on GitHub, and
    without `threads` the threads read fails."""
    (tmp / "view.json").write_text(json.dumps(view or OWN_PR), encoding="utf-8")
    nodes = [{"id": thread, "isResolved": False} for thread in ("T_1", "T_2", "T_3")]
    page = {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": nodes}}}}}
    (tmp / "threads.json").write_text(json.dumps(page), encoding="utf-8")
    if not threads:
        (tmp / "threads.json").unlink()
    arguments = ["--root", str(tree), "--repo", "acme/widgets", "--pr", "7", "--title", "fix(x): answer the review", "--replies", json.dumps(replies)]
    return cli(TOOL, "review-close", *arguments, *named, "--json", env=env, cwd=ROOT)


ANSWERED = {"T_1": {"comment_id": 9, "body": "Fixed in {commit}: one call."}, "T_2": {"comment_id": 10, "body": "Which way?", "resolve": False}}


def test_close_commits_pushes_answers_the_threads_then_posts_the_summary(tmp: Path) -> None:
    """The newest PR review comes from the review directories, a later self-review round in the PR's tree joins the
    summary, and the unanswered thread T_3 is listed as open. With the runs ledger pruned, a second close still finds
    the review and reports only the decisions the first did not."""
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "old", "pr", "acme/widgets#7", {"Stale one": None})
    crew_review(tmp, "r1", "pr", "acme/widgets#7",
                {"Fixed one": ("fixed", "applied"), "Rejected one": ("rejected", "the caller already checks"), "Open one": None})
    crew_review(tmp, "r2", "self", str(tree.resolve()), {"Round one": ("fixed", "applied")})
    closed = json.loads(close(tmp, env, tree, ANSWERED).stdout)["data"]
    sha = git(tree, "rev-parse", "--short", "origin/feat/x", env=env)
    assert closed["commit"] == sha and git(tree, "log", "-1", "--format=%s", "origin/feat/x", env=env) == "fix(x): answer the review"
    log = calls(tmp)
    order = [log.index(part) for part in (f"comments/9/replies -f body=Fixed in {sha}: one call.", "threadId=T_1", "comments/10/replies", "pr comment 7")]
    assert order == sorted(order) and "threadId=T_2" not in log, log
    assert closed["resolved"] == ["T_1"] and closed["comment"].endswith("#issuecomment-1"), closed
    summary = log[log.index("pr comment 7"):]
    assert f"Fixed in {sha}" in summary and "Round one" in summary and "Stale one" not in summary, summary
    assert "Rejected one — `a.txt:1`: the caller already checks" in summary, summary
    assert closed["open"] == ["- [attention] Open one — `a.txt:1` (no decision)", "thread T_2: replied, left open", "thread T_3: unanswered"], closed
    (tree / "a.txt").write_text("three\n", encoding="utf-8")
    crew_review(tmp, "r3", "self", str(tree.resolve()), {"Round two": ("fixed", "applied")})
    review_records.ledger().unlink()
    again = json.loads(close(tmp, env, tree, {}).stdout)["data"]
    second = calls(tmp).rsplit("pr comment 7", 1)[1]
    assert again["commit"] != sha and "Round two" in second and "Fixed one" not in second and "Round one" not in second, second
    assert [line.get("end") for line in closes(tmp) if line.get("end")] == ["done", "done"], closes(tmp)


@pytest.mark.parametrize(("view", "refusal"), [
    ({**OWN_PR, "headRefName": "feat/other"}, "the checkout's branch feat/x is not the PR's head branch feat/other"),
    ({**OWN_PR, "author": {"login": "colleague"}}, "the gh user me is not the PR's author colleague"),
    ({**OWN_PR, "headRepositoryOwner": {"login": "someone"}}, "origin acme/widgets is not the PR's head repository someone/widgets"),
])
def test_close_refuses_a_pr_that_is_not_the_owners_checkout(tmp: Path, view: dict, refusal: str) -> None:
    _, tree, env = world(tmp, "true")
    result = close(tmp, env, tree, ANSWERED, "--review-dir", str(crew_review(tmp, "r1", "pr", "acme/widgets#7", {})), view=view)
    assert result.returncode == 2 and refusal in result.stdout, result
    assert git(tree, "status", "--porcelain", env=env) and not any(post in calls(tmp) for post in POSTS), calls(tmp)


def test_close_refuses_a_fix_claim_on_the_commit_a_finished_close_named(tmp: Path) -> None:
    """After a close named HEAD, a close with nothing new to commit or push cannot claim a fix in `{commit}`."""
    _, tree, env = world(tmp, "true")
    review = crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    assert close(tmp, env, tree, {}).returncode == 0
    before = len(calls(tmp))
    result = close(tmp, env, tree, ANSWERED, "--review-dir", str(review))
    assert result.returncode == 1 and "nothing to commit" in result.stdout and not any(post in calls(tmp)[before:] for post in POSTS), result


def test_resolve_closes_with_replies_only_naming_the_hand_pushed_head(tmp: Path) -> None:
    """crew resolve PR's Act step: no summary, the resolve run passed through, the owner's login read in any case; the
    fixes the owner committed and pushed by hand are HEAD, which no close named yet."""
    _, tree, env = world(tmp, "true")
    git(tree, "add", "-A", env=env)
    git(tree, "commit", "-q", "-m", "fixes committed by hand", env=env)
    git(tree, "push", "-q", "origin", "HEAD:refs/heads/feat/x", env=env)
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    replies = {"T_1": {"comment_id": 9, "body": "Kept as is: the caller checks it."}}
    flags = ("--threads-only", "--snapshot", "T_1", "T_2", "T_3")
    closed = json.loads(close(tmp, env, tree, replies, *flags, view={**OWN_PR, "author": {"login": "Me"}}).stdout)["data"]
    head = git(tree, "rev-parse", "--short", "HEAD", env=env)
    assert closed["commit"] == head and closed["resolved"] == ["T_1"] and "pr comment" not in calls(tmp), (closed, calls(tmp))
    assert closed["open"] == ["thread T_2: unanswered", "thread T_3: unanswered"], closed
    resolve = next(run for run in review_records.read_runs() if run.id.startswith("resolve acme/widgets#7@"))
    assert resolve.completed == ("T_1",) and resolve.steps == ("T_1", "T_2", "T_3"), resolve  # the close started this run from the live threads


@pytest.mark.parametrize(("paths", "refusal"), [(["a.txt"], "not approved: new.txt"), (["a.txt", "new.txt", "b.txt"], "approved but unchanged: b.txt")])
def test_resolve_close_refuses_staged_files_other_than_the_approved_paths(tmp: Path, paths: list[str], refusal: str) -> None:
    _, tree, env = world(tmp, "true")
    result = close(tmp, env, tree, ANSWERED, "--threads-only", "--snapshot", "T_1", "T_2", "T_3", "--paths", *paths)
    assert result.returncode == 1 and refusal in result.stdout and "run `crew resolve PR` again" in result.stdout, result
    assert unpushed(tmp, tree, env)


def unpushed(tmp: Path, tree: Path, env: dict) -> bool:
    """Nothing was committed or posted: HEAD is the base, and no reply, resolve or summary reached gh."""
    return git(tree, "rev-parse", "HEAD", env=env) == git(tree, "rev-parse", "origin/main", env=env) and not any(post in calls(tmp) for post in POSTS)


RESOLVE = ("--threads-only", "--snapshot", "T_1", "T_2", "T_3", "--paths", "a.txt", "new.txt")
PLAN = Path(".agent") / "reviews" / "widgets" / "resolve-7.json"


def changes_review(tmp: Path, tree: Path, name: str, verdict: str, decided: dict[str, tuple[str, str] | None]) -> Path:
    """A finished `crew review changes` of the worktree's current a.txt and new.txt bytes."""
    review = crew_review(tmp, name, "changes", str(tree.resolve()), decided)
    (review / "REVIEW.md").write_text(f"## Review: changes\n\nVerdict: {verdict}\n", encoding="utf-8")
    review_workspace.write(review, review_workspace.manifest(tree.resolve(), ["a.txt", "new.txt"]))
    return review


@pytest.mark.parametrize("verdict", ["PASS", "WARN", "--no-review", "resumed --no-review"])
def test_resolve_pushes_its_edits_only_after_their_review_and_resumes_the_kept_plan(tmp: Path, verdict: str) -> None:
    """crew resolve PR: the close keeps the plan and commits nothing until a `crew review changes` of the staged bytes
    passes, or has every finding decided; an address round's fix changes the bytes, so it is reviewed again. The resumed
    close, given no replies, posts the plan's; a `--no-review` answer, given first or on a resume, closes at once."""
    _, tree, env = world(tmp, "true")
    if verdict == "--no-review":
        assert close(tmp, env, tree, ANSWERED, *RESOLVE, verdict).returncode == 0
    else:
        held = close(tmp, env, tree, ANSWERED, *RESOLVE)
        assert held.returncode == 1 and "run `crew review changes` to continue" in held.stdout and unpushed(tmp, tree, env), held
        if verdict in ("PASS", "WARN"):
            review = changes_review(tmp, tree, "99990101000000000000", verdict, {"Open one": None})
        if verdict == "WARN":
            stopped = close(tmp, env, tree, {}, "--threads-only")
            assert stopped.returncode == 1 and "run `crew review address` to continue" in stopped.stdout and unpushed(tmp, tree, env), stopped
            crew_review(tmp, review.name, "changes", str(tree.resolve()), {"Open one": ("fixed", "applied")})
            (tree / "a.txt").write_text("two, fixed\n", encoding="utf-8")
            unseen = close(tmp, env, tree, {}, "--threads-only")
            assert unseen.returncode == 1 and "run `crew review changes` to continue" in unseen.stdout and unpushed(tmp, tree, env), unseen
            changes_review(tmp, tree, "99990101000000000001", "PASS", {})
        resumed = ("--no-review",) if verdict.startswith("resumed") else ()
        assert close(tmp, env, tree, {}, "--threads-only", *resumed).returncode == 0
    sha = git(tree, "rev-parse", "--short", "origin/feat/x", env=env)
    assert f"comments/9/replies -f body=Fixed in {sha}: one call." in calls(tmp) and "pr comment" not in calls(tmp), calls(tmp)
    assert not (tmp / PLAN).exists(), "a finished close drops the kept plan"


@pytest.mark.parametrize(("case", "refusal"), [
    ("corrupt", "is not a kept resolve plan"), ("old version", "schema_version 0 is not 2"),
    ("another worktree", "keeps a plan for /elsewhere"), ("head moved", "HEAD moved since"), ("discard", ""),
])
def test_a_kept_plan_resumes_only_where_and_while_it_was_kept(tmp: Path, case: str, refusal: str) -> None:
    """A resume reads a valid plan of this worktree at the HEAD it was kept at, or refuses naming why; review-rounds
    offers only that plan, and a defer answer discards it with nothing posted."""
    _, tree, env = world(tmp, "true")
    assert close(tmp, env, tree, ANSWERED, *RESOLVE).returncode == 1
    plan = json.loads((tmp / PLAN).read_text(encoding="utf-8"))
    edits = {"corrupt": "{", "old version": json.dumps({**plan, "schema_version": 0}), "another worktree": json.dumps({**plan, "worktree": "/elsewhere"})}
    if case in edits:
        (tmp / PLAN).write_text(edits[case], encoding="utf-8")
    if case == "head moved":
        git(tree, "commit", "-q", "--allow-empty", "-m", "by hand", env=env)
    if case in ("head moved", "discard"):
        rounds = json.loads(cli(TOOL, "review-rounds", "--root", str(tree), "--repo", "acme/widgets", "--pr", "7", "--json", env=env, cwd=ROOT).stdout)
        assert (rounds["data"]["plan"] or {}).get("replies") == (None if case == "head moved" else ANSWERED), rounds
    resumed = close(tmp, env, tree, {}, "--threads-only", *(("--discard-plan",) if case == "discard" else ()))
    assert (resumed.returncode == 0) == (not refusal) and refusal in resumed.stdout and not any(post in calls(tmp) for post in POSTS), resumed
    assert (tmp / PLAN).exists() == (case != "discard")


@pytest.mark.parametrize(("corrupt", "refusal"), [(False, "run `crew review PR` first"), (True, "run `crew review` again")])
def test_close_refuses_with_no_pr_review_or_a_corrupt_round(tmp: Path, corrupt: bool, refusal: str) -> None:
    _, tree, env = world(tmp, "true")
    if corrupt:
        crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
        round_dir = crew_review(tmp, "r2", "self", str(tree.resolve()), {})
        (round_dir / "consolidation.json").write_text("{", encoding="utf-8")
    result = close(tmp, env, tree, ANSWERED)
    assert result.returncode == 2 and refusal in result.stdout, result
    assert git(tree, "status", "--porcelain", env=env) and not any(post in calls(tmp) for post in POSTS), calls(tmp)


def test_close_rerun_after_a_failed_push_pushes_then_replies_with_the_local_commit(tmp: Path) -> None:
    """The first run commits, the push is rejected and nothing is posted; the re-run pushes that commit and names it.
    Its failed last read still returns the result, with a warning."""
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    executable(tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive", "#!/bin/sh\nexit 1\n")
    stopped = close(tmp, env, tree, ANSWERED)
    assert stopped.returncode == 1 and "close stopped at push" in stopped.stdout and not any(post in calls(tmp) for post in POSTS), stopped
    local = git(tree, "rev-parse", "--short", "HEAD", env=env)
    (tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive").unlink()
    closed = json.loads(close(tmp, env, tree, ANSWERED, threads=False).stdout)["data"]
    assert closed["commit"] == local == git(tree, "rev-parse", "--short", "origin/feat/x", env=env), closed
    assert f"comments/9/replies -f body=Fixed in {local}: one call." in calls(tmp) and f"Fixed in {local}" in calls(tmp).split("pr comment 7")[1]
    assert "could not be read" in closed["warning"] and closed["comment"], closed


def test_close_rerun_after_a_failed_push_and_a_rebase_still_reports_every_decision(tmp: Path) -> None:
    """The stopped close's commit is rebased away by `git pull --rebase`: the re-run resumes it, names the rebased HEAD,
    and reports every decision, since the stopped close posted nothing."""
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    hook = tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive"
    executable(hook, "#!/bin/sh\nexit 1\n")
    assert "close stopped at push" in close(tmp, env, tree, ANSWERED).stdout
    hook.unlink()
    git(tmp / "main", "commit", "-q", "--allow-empty", "-m", "a colleague's commit", env=env)
    git(tmp / "main", "push", "-q", "origin", "HEAD:refs/heads/feat/x", env=env)
    git(tree, "pull", "-q", "--rebase", "origin", "feat/x", env=env)
    closed = json.loads(close(tmp, env, tree, ANSWERED).stdout)["data"]
    summary = calls(tmp).split("pr comment 7")[1]
    assert "1 fixed" in summary and f"Fixed in {closed['commit']}" in summary and "Fixed one" in summary, summary


def linked(tmp: Path, task: Path) -> None:
    """The task found from its worktree (`~/.agent/tasks`), with the PR recorded."""
    (tmp / ".agent" / "tasks").mkdir(parents=True)
    (tmp / ".agent" / "tasks" / "t1").symlink_to(task)
    task_progress.append_pr(task, PR)


def test_close_rerun_after_the_owner_pushed_by_hand_names_the_commit_and_moves_the_task(tmp: Path) -> None:
    task, tree, env = world(tmp, "true")
    linked(tmp, task)
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    hook = tmp / "remote" / "acme" / "widgets.git" / "hooks" / "pre-receive"
    executable(hook, "#!/bin/sh\nexit 1\n")
    assert "close stopped at push" in close(tmp, env, tree, ANSWERED).stdout
    hook.unlink()
    git(tree, "push", "-q", "origin", "HEAD:refs/heads/feat/x", env=env)
    closed = json.loads(close(tmp, env, tree, ANSWERED).stdout)["data"]
    local = git(tree, "rev-parse", "--short", "HEAD", env=env)
    assert closed["commit"] == local and f"comments/9/replies -f body=Fixed in {local}: one call." in calls(tmp), closed
    assert status(task) == "DONE", closed


def test_an_abandoned_close_then_a_new_round_posts_the_new_replies_and_names_no_stale_commit(tmp: Path) -> None:
    """A close stops mid-replies after pushing; the owner runs another round instead of re-running it. The next close,
    with new replies, abandons the first: it answers T_1 again with the new commit, and with nothing new it refuses."""
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    (tmp / "fail").write_text("", encoding="utf-8")
    assert "close stopped at thread T_2" in close(tmp, env, tree, ANSWERED).stdout
    (tmp / "fail").unlink()
    stale = git(tree, "rev-parse", "--short", "HEAD", env=env)
    again = {"T_1": {"comment_id": 9, "body": "Also fixed in {commit}."}}
    assert "nothing to commit" in close(tmp, env, tree, again).stdout
    (tree / "a.txt").write_text("three\n", encoding="utf-8")
    closed = json.loads(close(tmp, env, tree, again).stdout)["data"]
    assert closed["commit"] != stale and f"Also fixed in {closed['commit']}." in calls(tmp) and closed["skipped"] == [], closed
    assert [line["end"] for line in closes(tmp) if "end" in line] == ["abandoned", "done"], closes(tmp)


def test_a_decision_recorded_between_a_stopped_close_and_its_rerun_is_posted_once(tmp: Path) -> None:
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Open one": None})
    (tmp / "fail").write_text("", encoding="utf-8")
    assert "close stopped at thread T_2" in close(tmp, env, tree, ANSWERED).stdout
    (tmp / "fail").unlink()
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Open one": ("rejected", "not a bug")})
    assert close(tmp, env, tree, ANSWERED).returncode == 0
    assert close(tmp, env, tree, {}).returncode == 0
    assert calls(tmp).count("pr comment 7") == 2 and calls(tmp).count("not a bug") == 1, calls(tmp)


@pytest.mark.parametrize("edits", [True, False])
def test_close_rerun_after_a_gh_error_mid_replies_posts_only_the_missing_replies(tmp: Path, edits: bool) -> None:
    """The re-run resumes the close given the same replies; either way HEAD reaches origin, so the task is DONE."""
    task, tree, env = world(tmp, "true")
    linked(tmp, task)
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    replies, flags = ANSWERED, ()
    if not edits:
        git(tree, "add", "-A", env=env)
        git(tree, "commit", "-q", "-m", "nothing left to commit", env=env)
        git(tree, "push", "-q", "origin", "HEAD:refs/heads/feat/x", env=env)
        replies, flags = {**ANSWERED, "T_1": {"comment_id": 9, "body": "Kept as is."}}, ("--threads-only", "--snapshot", "T_1", "T_2", "T_3")
    (tmp / "fail").write_text("", encoding="utf-8")
    stopped = close(tmp, env, tree, replies, *flags)
    assert stopped.returncode == 1 and "close stopped at thread T_2" in stopped.stdout and "pr comment" not in calls(tmp), stopped
    (tmp / "fail").unlink()
    closed = json.loads(close(tmp, env, tree, replies, *flags).stdout)["data"]
    log = calls(tmp)
    assert (log.count("comments/9/replies"), log.count("comments/10/replies"), log.count("pr comment 7")) == (1, 2, int(edits)), log
    assert (closed["skipped"], closed["replied"], closed["resolved"]) == (["T_1"], ["T_2"], ["T_1"]), closed
    assert status(task) == "DONE", closed


@pytest.mark.parametrize("first", [(), ("--threads-only", "--snapshot", "T_1", "T_2", "T_3")])
def test_a_close_after_a_finished_close_at_the_same_head_posts_a_new_summary(tmp: Path, first: tuple[str, ...]) -> None:
    """The first close (the loop's, or crew resolve PR's) finished at HEAD; the next round only rejects a finding, so
    the next close commits nothing, yet it is a close of its own: it posts the rejection and skips no thread."""
    _, tree, env = world(tmp, "true")
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Open one": None})
    replies = {"T_1": {"comment_id": 9, "body": "Done."}}
    assert close(tmp, env, tree, replies, *first).returncode == 0
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Open one": ("rejected", "not a bug")})
    closed = json.loads(close(tmp, env, tree, replies).stdout)["data"]
    summary = calls(tmp).rsplit("pr comment 7", 1)[1]
    assert calls(tmp).count("pr comment 7") == 2 - bool(first) and "Open one — `a.txt:1`: not a bug" in summary, summary
    assert closed["commit"] == "" and closed["skipped"] == [] and closed["replied"] == ["T_1"], closed


@pytest.mark.parametrize(("boxes", "done"), [("- [x] a", True), ("- [ ] a", False)])
def test_close_moves_the_prs_task_to_done_only_with_nothing_open(tmp: Path, boxes: str, done: bool) -> None:
    task, tree, env = world(tmp, "true", boxes=boxes)
    linked(tmp, task)
    crew_review(tmp, "r1", "pr", "acme/widgets#7", {"Fixed one": ("fixed", "applied")})
    closed = json.loads(close(tmp, env, tree, ANSWERED).stdout)["data"]
    assert (read_status(task / "SPEC.md") == "DONE") == done and ("task t1: 1 unchecked criteria/tasks" in closed["open"]) != done, closed
