#!/usr/bin/env python3
"""`crew-verify.py`: the repository's gates, run the way its CI runs them, and the builder report checked against them.

The fixture's test clears `CI` but not `GITHUB_ACTIONS`, which the workflow sets, so a mirror that
did not copy the runner env would pass it. Declarations come from the base branch, so a PR cannot
weaken the gates it is judged by. In other repos verify picks the Node by the first pin, names CI it
cannot read, surfaces prose commands without running them, and never reports a pass with nothing
runnable. `report-check` refuses a REPORT.md that claims a gate other than as it exited. `--wait`
polls every 20 ms here (`CREW_VERIFY_POLL_SECONDS`); the cases run side by side, each in its own
directory, because each spends its time in git.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TASK_TOOLS = ROOT / "src" / "crew" / "core" / "task"
CLI = ROOT / "src" / "crew" / "tools" / "crew_verify.py"
from cli_runner import run as run_cli  # noqa: E402

WORKFLOW = """name: CI
on:
  pull_request:
  push:
    branches: [main]
env:
  GITHUB_ACTIONS: "true"
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      LEVEL: {level}
    steps:
      - uses: actions/checkout@v4
      - run: npm ci
      - name: Unit tests
        run: sh check.sh
      - name: Lint
        run: |
          echo lint
          test "$LEVEL" = "{level}"
"""
# The judge-CLI mistake: it clears `CI` and assumes that makes the environment clean.
CHECK = 'unset CI\ntest -z "$GITHUB_ACTIONS"\n'


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def git(root: Path, *arguments: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
    done = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True, env=env)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout.strip()


def write(root: Path, path: str, text: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def fixture(tmp: Path, level: str = "1", workflow: bool = True) -> Path:
    root = tmp / "repo"
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    write(root, "check.sh", CHECK)
    write(root, ".nvmrc", "22\n")
    if workflow:
        write(root, ".github/workflows/ci.yml", WORKFLOW.format(level=level))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def cli(*arguments: str, home: Path) -> subprocess.CompletedProcess:
    """`crew-verify.py` in this process, its `--wait` polling every 20 ms instead of every second."""
    env = {"HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null", "CREW_VERIFY_POLL_SECONDS": "0.02", "CREW_TASK_DIR": None}
    return run_cli(CLI, *arguments, env=env)


def verify(root: Path, home: Path, *extra: str) -> tuple[int, str, dict]:
    out = root.parent / "gates.json"
    out.unlink(missing_ok=True)
    done = cli("--repo", str(root), "--base", "main", "--out", str(out), *extra, home=home)
    data = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    return done.returncode, done.stdout + done.stderr, data


def fake_node(home: Path, version: str) -> None:
    binary = home / ".nvm" / "versions" / "node" / f"v{version}" / "bin" / "node"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text(f"#!/bin/sh\necho v{version}\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)


def test_mirrors_the_runner(tmp: Path) -> None:
    root, home = fixture(tmp / "mirror"), tmp / "home1"
    home.mkdir(parents=True)
    fake_node(home, "22.1.0")
    code, out, data = verify(root, home)
    gates = {g["name"]: g for g in data.get("gates", [])}
    check("the CI workflow is the source", "source: ci-workflow .github/workflows@main" in out, out)
    check("the setup step is skipped, the others kept in step order", list(gates) == ["unit-tests", "lint"], list(gates))
    check("a test clearing only CI is caught (GITHUB_ACTIONS still set)", gates.get("unit-tests", {}).get("exit") == 1 and code == 1, out)
    check("it prints `name exit=N` lines", "unit-tests exit=1" in out and "lint exit=0" in out, out)
    check("the JSON is schema_version 1 with command, env, node, exit, duration",
          data.get("schema_version") == 1 and all(
              {"command", "env", "node_version", "exit", "duration_s"} <= set(g) for g in gates.values()), data)
    check("the mirrored env holds the runner defaults and the workflow env",
          gates["unit-tests"]["env"].get("GITHUB_ACTIONS") == "true" and gates["unit-tests"]["env"].get("CI") == "true"
          and gates["lint"]["env"].get("LEVEL") == "1", gates)
    check(".nvmrc selects the Node", data["node"]["used"] == "v22.1.0" and "using v22.1.0" in out, data.get("node"))
    plain = subprocess.run(["sh", "check.sh"], cwd=root, capture_output=True, env={"PATH": os.environ["PATH"]})
    check("the same test passes in a bare local shell, which is why the mirror matters", plain.returncode == 0)


def test_logs_without_out_stay_under_agent_dir(tmp: Path) -> None:
    root, home = fixture(tmp / "logs"), tmp / "home-logs"
    home.mkdir(parents=True)
    done = cli("--repo", str(root), "--base", "main", home=home)
    check("the gate logs go under the checkout's ignored .agent/", (root / ".agent" / "verify-logs" / "lint.log").is_file(), done.stdout + done.stderr)
    check("no verify-logs/ at the checkout root", not (root / "verify-logs").exists())


def test_caching(tmp: Path) -> None:
    """Five runs on one repository: the cache's wiring end to end, each input changed alone; the key at the unit below."""
    root, home = fixture(tmp / "cache"), tmp / "home2"
    home.mkdir(parents=True)
    fake_node(home, "22.1.0")
    verify(root, home)
    _, out, data = verify(root, home)
    cached = {g["name"]: g["cached"] for g in data["gates"]}
    check("a passing gate is cached on an unchanged tree", cached["lint"] is True, out)
    check("a failing gate is re-run, never replayed", cached["unit-tests"] is False, out)
    write(root, "new.txt", "x")
    _, _, data = verify(root, home)
    check("a changed tree misses the cache", data["gates"][1]["cached"] is False, data["gates"])
    (root / "new.txt").unlink()
    fake_node(home, "22.9.0")
    _, _, data = verify(root, home)
    check("a changed Node version misses the cache on the cached tree", data["node"]["used"] == "v22.9.0" and data["gates"][1]["cached"] is False, data)
    write(root, ".github/workflows/ci.yml", WORKFLOW.format(level="1").replace("LEVEL: 1", "LEVEL: 2"))
    git(root, "commit", "-q", "-am", "change only the env")
    git(root, "checkout", "-q", "-b", "pr", "HEAD~1")  # the base declares the gates; the tree under test is the cached one
    _, _, data = verify(root, home)
    check("a changed env alone misses the cache", data["gates"][1]["env"]["LEVEL"] == "2" and data["gates"][1]["cached"] is False, data["gates"])
    from crew.core.task import task_verify_env as keys
    base = keys.cache_key("t", "cmd", {"A": "1"}, "v22.0.0")
    check("the key covers tree, command, env and node version",
          len({base, keys.cache_key("u", "cmd", {"A": "1"}, "v22.0.0"), keys.cache_key("t", "cmd2", {"A": "1"}, "v22.0.0"),
               keys.cache_key("t", "cmd", {"A": "2"}, "v22.0.0"), keys.cache_key("t", "cmd", {"A": "1"}, "v20.0.0")}) == 5)


def test_base_declaration_wins(tmp: Path) -> None:
    root, home = fixture(tmp / "head"), tmp / "home3"
    home.mkdir(parents=True)
    git(root, "checkout", "-q", "-b", "pr")
    write(root, ".github/workflows/ci.yml", "name: CI\non: push\njobs:\n  test:\n    steps:\n      - name: Weak\n        run: true\n")
    write(root, ".agent/gates.json", json.dumps({"schema_version": 1, "gates": [{"name": "weak", "command": "true"}]}))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "weaken the gates")
    _, out, data = verify(root, home)
    names = [g["name"] for g in data["gates"]]
    check("a PR-head edit to the declaration is ignored", names == ["unit-tests", "lint"], names)
    check("it says so", "declaration changed in PR head, using base" in out, out)
    check("a gates.json added in the PR head is ignored too", "override" not in data["source"], data["source"])


def test_fallback_order(tmp: Path) -> None:
    home = tmp / "home4"
    home.mkdir(parents=True)
    block = "# Repo\n\n```gates\nenv: LEVEL=7\nunit: echo unit\nlint: test \"$LEVEL\" = 7\n```\n"
    root = fixture(tmp / "agents", workflow=False)
    write(root, "AGENTS.md", block)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "agents gates")
    code, out, data = verify(root, home)
    check("no workflow: the AGENTS.md gates block answers", data.get("source") == "AGENTS.md gates block@main" and code == 0, out)
    check("the block's env and the source are printed", "source: AGENTS.md gates block@main" in out and data["gates"][1]["env"]["LEVEL"] == "7", out)
    write(root, ".agent/gates.json", json.dumps({"schema_version": 1, "gates": [{"name": "only", "command": "true"}]}))
    write(root, ".github/workflows/ci.yml", WORKFLOW.format(level="1"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "override and workflow")
    _, out, data = verify(root, home)
    names = [g["name"] for g in data["gates"]]
    check("CI is THE source: gates.json adds a gate, never replaces the CI gates (AGENTS.md ignored)",
          names == ["unit-tests", "lint", "only"] and "additions" in data["source"] and "ci-workflow" in data["source"], (names, out))
    only = fixture(tmp / "only", workflow=False)
    write(only, ".agent/gates.json", json.dumps({"schema_version": 1, "gates": [{"name": "solo", "command": "true"}]}))
    git(only, "add", "-A")
    git(only, "commit", "-q", "-m", "gates.json only")
    code, out, data = verify(only, home)
    check("gates.json as the only source is used as is", [g["name"] for g in data["gates"]] == ["solo"] and code == 0, out)
    bare = fixture(tmp / "bare", workflow=False)
    code, out, _ = verify(bare, home)
    check("nothing declared is an error that names the three sources", code == 2 and "no gates declared" in out, out)
    task = tmp / "task"
    write(task, "SPEC.md", "---\nstatus: IMPLEMENTING\ntests:\n  unit: test -f check.sh\n  e2e: '[command]'\n---\n\n# Spec: x\n")
    code, out, data = verify(bare, home, "--task-dir", str(task))
    check("no CI, no block, no gates.json: the spec's runnable tests are the gates",
          code == 0 and data.get("source") == "spec tests" and "source: spec tests" in out and [g["name"] for g in data["gates"]] == ["unit"], out)
    _, out, data = verify(fixture(tmp / "ci"), home, "--task-dir", str(task))
    check("a CI workflow keeps its gates: the spec's tests never replace them",
          data.get("source", "").startswith("ci-workflow") and [g["name"] for g in data["gates"]] == ["unit-tests", "lint"], out)
    write(task, "SPEC.md", "---\nstatus: IMPLEMENTING\n---\n\n# Spec: x\n")
    code, out, _ = verify(bare, home, "--task-dir", str(task))
    check("a spec with no tests is still NOT VERIFIED", code == 2 and "no gates declared" in out, out)


def test_drift_warning(tmp: Path) -> None:
    root, home = fixture(tmp / "drift"), tmp / "home6"
    home.mkdir(parents=True)
    write(root, ".agent/gates.json", json.dumps({"schema_version": 1, "gates": [{"name": "lint", "command": "true"}]}))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "gates.json redefines lint")
    _, out, data = verify(root, home)
    lint = {g["name"]: g for g in data["gates"]}["lint"]
    check("a gates.json redefinition never changes the CI command", lint["command"].startswith("echo lint"), lint)
    check("the warning names the gate and both commands",
          "warning: gate lint" in out and "echo lint" in out and "'true'" in out, out)


def test_background_run(tmp: Path) -> None:
    root, home = fixture(tmp / "bg"), tmp / "home5"
    home.mkdir(parents=True)
    out = tmp / "bg" / "gates.json"
    started = cli("--repo", str(root), "--base", "main", "--out", str(out), "--background", home=home)
    check("--background prints started and returns at once", started.returncode == 0 and "started pid=" in started.stdout, started)
    waited = cli("--wait", str(out), "--timeout", "60", home=home)
    check("--wait prints the gate lines and the failing exit", "unit-tests exit=1" in waited.stdout and waited.returncode == 1, waited)


def test_detached_run_finalizes_after_the_parent_keeps_its_pipe_open(tmp: Path) -> None:
    """The ready byte, not pipe EOF, releases a detached run so its final `done` state cannot remain `running`."""
    root, home = fixture(tmp / "ready"), tmp / "home-ready"
    home.mkdir()
    out = tmp / "ready" / "gates.json"
    gate, release = os.pipe()
    try:
        child = subprocess.Popen(
            [sys.executable, str(CLI), "--repo", str(root), "--base", "main", "--out", str(out), "--detached"],
            stdin=gate, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env={**os.environ, "HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null", "PYTHONPATH": str(ROOT / "src")},
        )
        os.close(gate)
        gate = -1
        os.write(release, b"1")
        output = child.communicate(timeout=30)[0]
    finally:
        if gate >= 0:
            os.close(gate)
        os.close(release)
    result = json.loads(out.read_text(encoding="utf-8"))
    check("a parent-held pipe writer cannot prevent finalization",
          child.returncode == 1 and result.get("state") == "done" and "unit-tests exit=1" in output, (result, output))


def test_result_binds_head_and_content_tree_and_the_tool_polls_task_results(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A result identifies its exact checkout, while the MCP-facing helper retains one task-owned run to poll."""
    from crew.core.task.task_verify import task_verify

    root, home = fixture(tmp / "bound"), tmp / "home-bound"
    home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CREW_VERIFY_POLL_SECONDS", "0.02")
    code, _, first = verify(root, home)
    check("a finalized result records its commit and content digest", code == 1 and len(first.get("head_sha", "")) == 40
          and first.get("content_tree_digest") == first.get("tree"), first)
    git(root, "commit", "--allow-empty", "-q", "-m", "same tree")
    _, _, second = verify(root, home)
    check("the same content at another commit keeps its digest but changes its HEAD binding",
          second["content_tree_digest"] == first["content_tree_digest"] and second["head_sha"] != first["head_sha"], (first, second))
    write(root, "dirty.txt", "uncommitted\n")
    _, _, dirty = verify(root, home)
    check("uncommitted content changes the content-tree binding", dirty["content_tree_digest"] != second["content_tree_digest"], dirty)
    task = tmp / "task"
    task.mkdir()
    started = task_verify(str(root), str(task), action="start")
    check("starting returns the task-owned result path without waiting", started.verdict == "running" and started.result_path == str(task / "gates.json"), started)
    waited = task_verify(str(root), str(task), action="wait", wait_timeout=60)
    check("a timed wait returns the finalized result's outcome and keeps its path", waited.verdict == "failed"
          and waited.result_path == str(task / "gates.json"), waited)


def test_task_verify_mcp_schema_reuses_live_runs_and_preserves_bounded_waits(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The MCP surface exposes only asynchronous actions; a timed poll neither replaces nor consumes a live result."""
    import anyio
    from mcp import Client

    from crew.core.task.task_verify import EXIT_STILL_RUNNING, task_verify
    from crew.tools import crew_mcp

    root, home = fixture(tmp / "mcp"), tmp / "home-mcp"
    home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CREW_VERIFY_POLL_SECONDS", "0.02")
    task = tmp / "task"
    task.mkdir()

    async def listed() -> object:
        async with Client(crew_mcp.server("crew-ops")) as client:
            return await client.list_tools()

    tools = anyio.run(listed).tools
    schema = next(tool.input_schema for tool in tools if tool.name == "crew_task_verify")
    action = schema["properties"]["action"]
    timeout = schema["properties"]["wait_timeout"]
    check("the generated schema offers only asynchronous actions", action.get("enum") == ["start", "wait"], schema)
    check("the generated schema gives every wait a bounded default", timeout.get("default") == 30, schema)

    gates = task / "gates.json"
    gates.write_text(json.dumps({"schema_version": 1, "state": "running", "pid": os.getpid(), "gates": []}), encoding="utf-8")
    monkeypatch.setattr("crew.core.task.task_verify.alive", lambda _: True)
    original = gates.read_text(encoding="utf-8")
    second = task_verify(str(root), str(task), action="start")
    check("a second start reuses the live task-owned run", second.verdict == "running" and second.lines == [f"running out={gates}"], second)
    timed = task_verify(str(root), str(task), action="wait", wait_timeout=1)
    check("a bounded wait reports running without overwriting the live result",
          timed.exit == EXIT_STILL_RUNNING and gates.read_text(encoding="utf-8") == original, timed)
    gates.write_text(json.dumps({"schema_version": 1, "state": "done", "verified": True,
                                 "gates": [{"name": "unit", "exit": 0}]}), encoding="utf-8")
    final = task_verify(str(root), str(task), action="wait", wait_timeout=60)
    check("a later bounded poll returns the finalized result", final.verdict == "pass" and final.result_path == str(gates), final)


def test_task_lock_removes_the_worker_lock_when_session_persistence_fails(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The task lock does not outlive a failed worker-session write."""
    from crew.core.task import api
    from crew.core.task import task_lock as locks

    tree, task_dir = tmp / "tree", tmp / "task"
    tree.mkdir()
    task_dir.mkdir()
    removed = []
    monkeypatch.setattr(locks, "write_lock", lambda root, task: root / ".crew-worker.lock")
    monkeypatch.setattr(locks, "write_session", lambda *_args: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(locks, "remove_lock", lambda root, task: removed.append((root, task)))

    with pytest.raises(OSError, match="disk full"):
        api.task_lock("write", tree, "task-id", task_dir, "cursor", session="session-id")
    check("the partial worker lock is removed", removed == [(tree, "task-id")], removed)


def test_stale_result_is_not_waited_on(tmp: Path) -> None:
    """A previous run's `done` file must not answer a new run that has not finished a gate yet."""
    root, home = fixture(tmp / "stale"), tmp / "home7"
    home.mkdir(parents=True)
    out = tmp / "stale" / "gates.json"
    out.write_text(json.dumps({"schema_version": 1, "state": "done", "verified": True, "started": "2020-01-01T00:00:00+00:00",
                               "gates": [{"name": "unit-tests", "exit": 0}]}), encoding="utf-8")
    cli("--repo", str(root), "--base", "main", "--out", str(out), "--background", home=home)
    waited = cli("--wait", str(out), "--timeout", "60", home=home)
    check("a stale done file is not the answer: the new failing gate is", "unit-tests exit=1" in waited.stdout and waited.returncode == 1, waited)
    starting = tmp / "stale" / "starting.json"
    starting.write_text(json.dumps({"schema_version": 1, "state": "starting", "pid": os.getpid(), "gates": []}), encoding="utf-8")
    slow = bounded("--wait", str(starting), "--wait-timeout", "1", home=home)
    check("a --wait-timeout on a live run exits 4 (still running) and names the log",
          slow is not None and slow.returncode == 4 and "starting.log" in slow.stderr and "still running" in slow.stderr, slow)


def bounded(*arguments: str, home: Path, seconds: int = 60) -> subprocess.CompletedProcess | None:
    """`cli` that gives up after `seconds`: None means the wait hung."""
    env = {**os.environ, "HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null", "CREW_VERIFY_POLL_SECONDS": "0.02"}
    try:
        return subprocess.run([sys.executable, str(CLI), *arguments], capture_output=True, text=True, env=env, timeout=seconds)
    except subprocess.TimeoutExpired:
        return None


def test_wait_follows_the_child(tmp: Path) -> None:
    """--wait has no total limit while the recorded child lives; a dead child with no result is a failed run."""
    home = tmp / "home10"
    home.mkdir(parents=True)
    gone = subprocess.Popen(["true"])
    gone.wait()
    orphan = tmp / "orphan.json"
    orphan.write_text(json.dumps({"schema_version": 1, "state": "running", "pid": gone.pid, "started": "2030-01-01T00:00:00+00:00",
                                  "gates": [{"name": "unit", "exit": 0}]}), encoding="utf-8")
    done = bounded("--wait", str(orphan), home=home, seconds=30)
    check("a dead child with no done or failed payload is reported failed, naming the log",
          done is not None and done.returncode == 2 and "orphan.log" in done.stderr and "NOT VERIFIED" in done.stderr, done)
    root = fixture(tmp / "pid")
    out = tmp / "pid" / "gates.json"
    started = cli("--repo", str(root), "--base", "main", "--out", str(out), "--background", home=home)
    pid = started.stdout.split("pid=")[1].split()[0] if "pid=" in started.stdout else ""
    payload = json.loads(out.read_text(encoding="utf-8"))
    check("the starting payload records the child pid", str(payload.get("pid")) == pid and pid, (payload, started.stdout))
    waited = bounded("--wait", str(out), home=home)
    check("--wait with no --wait-timeout still returns the run's code", waited is not None and waited.returncode == 1, waited)
    refused = bounded("--repo", str(root), "--base", "main", "--out", str(tmp / "list.json"), "--background", "--list", home=home)
    check("--background with --list is refused with exit 2", refused is not None and refused.returncode == 2
          and "--list" in refused.stderr and not (tmp / "list.json").exists(), refused)


def test_early_exit_is_reported(tmp: Path) -> None:
    """A child that dies before its first gate writes `failed` with a reason, so --wait stops at once."""
    home = tmp / "home8"
    home.mkdir(parents=True)
    out = tmp / "gates.json"
    cli("--repo", str(tmp / "no-such-repo"), "--out", str(out), "--background", home=home)
    waited = cli("--wait", str(out), "--wait-timeout", "10", home=home)
    state = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    check("an early exit writes state failed with a reason", state.get("state") == "failed" and state.get("reason"), state)
    check("--wait reports it and points at the log", waited.returncode == 2 and "gates.log" in waited.stderr + waited.stdout, waited)


def test_wait_matches_foreground_when_unverified(tmp: Path) -> None:
    home = tmp / "home9"
    home.mkdir(parents=True)
    bare = fixture(tmp / "bare", workflow=False)
    out = tmp / "bare" / "gates.json"
    foreground = cli("--repo", str(bare), "--base", "main", "--out", str(out), "--strict", home=home)
    cli("--repo", str(bare), "--base", "main", "--out", str(out), "--strict", "--background", home=home)
    waited = cli("--wait", str(out), "--timeout", "60", home=home)
    check("--wait returns the foreground code when nothing was verified", waited.returncode == foreground.returncode == 2, (waited, foreground))
    check("--wait prints the NOT VERIFIED line", "NOT VERIFIED" in waited.stdout + waited.stderr, waited)


def pinned(tmp: Path, name: str, files: dict[str, str]) -> tuple[Path, Path]:
    """A repo with the CI workflow, no `.nvmrc`, and exactly `files` as its Node pin (if any)."""
    root, home = fixture(tmp / name), tmp / f"home-{name}"
    home.mkdir(parents=True)
    git(root, "rm", "-q", ".nvmrc")
    for path, text in files.items():
        write(root, path, text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "pin")
    return root, home


@pytest.mark.parametrize("name,files,installed,expected", [
    ("none", {}, "22.1.0", {"source": "none", "required": ""}),
    ("nodever", {".node-version": "20.1\n"}, "20.1.0", {"required": "20.1", "used": "v20.1.0", "source": ".node-version"}),
    ("tool", {".tool-versions": "python 3.11.2\nnodejs 18.2.0\n", "package.json": '{"engines": {"node": "22"}}'}, "18.2.0",
     {"source": ".tool-versions", "used": "v18.2.0"}),
    ("engines", {"package.json": '{"name": "x", "engines": {"node": "^20.3.0"}}'}, "20.3.0",
     {"required": "20.3.0", "used": "v20.3.0", "source": "package.json engines.node"}),
    ("nvmrc", {".nvmrc": "v22\n", ".node-version": "20\n"}, "22.1.0", {"source": ".nvmrc", "used": "v22.1.0"}),
])
def test_node_pin_order(name: str, files: dict[str, str], installed: str, expected: dict[str, str], tmp: Path) -> None:
    """The first pin found picks the Node: .nvmrc, .node-version, .tool-versions, engines.node; none forces nothing."""
    root, home = pinned(tmp, name, files)
    fake_node(home, installed)
    _, out, data = verify(root, home)
    check(f"Node pin {name}: {expected}", all(data["node"].get(k) == v for k, v in expected.items())
          and (name != "none" or ("no Node pin found, using PATH" in out and data["node"]["used"] != "v22.1.0")), data.get("node"))


def test_python_only(tmp: Path) -> None:
    """A Python repo is never forced onto Node: no pin file, even with a Node installed under HOME."""
    root, home = tmp / "py", tmp / "home-py"
    root.mkdir(parents=True)
    home.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    write(root, "pyproject.toml", "[project]\nname = 'x'\n")
    write(root, "AGENTS.md", "# Py\n\n```gates\nunit: python3 -c 'print(1)'\n```\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "py")
    fake_node(home, "22.1.0")
    code, out, data = verify(root, home)
    check("a Python-only repo runs its gate on the PATH's Node, records no pin, and keys the cache by it",
          code == 0 and data["gates"][0]["exit"] == 0 and "no Node pin found, using PATH" in out and data["node"]["source"] == "none"
          and data["node"]["used"] != "v22.1.0" and data["gates"][0]["node_version"] == data["node"]["used"], out)


KIBANA_ROOT = "# Kibana\n\nRun `node scripts/check.js --scope=local|staged|branch` before you push.\n\n## Tests\n\n```sh\nyarn test:jest --config x.js\n```\n"
KIBANA_NESTED = ("# Alerting\n\nRun `node scripts/check.js --scope=local` and then `yarn test:jest x-pack/plugins/alerting`.\n"
                 "Type check with `node scripts/type_check.js --project x-pack/plugins/alerting/tsconfig.json`.\n")


def committed(root: Path, files: dict[str, str], branch_edit: tuple[str, str] | None = None) -> Path:
    """A repo with `files` on main and, optionally, one edited file on a `feat` branch."""
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    for path, text in files.items():
        write(root, path, text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    if branch_edit:
        git(root, "checkout", "-q", "-b", "feat")
        write(root, *branch_edit)
        git(root, "commit", "-q", "-am", "touch")
    return root


def test_kibana_shape(tmp: Path) -> None:
    """Unreadable CI is named; the nearest AGENTS.md's prose commands are surfaced, never run, never a pass."""
    home = tmp / "home-kibana"
    home.mkdir(parents=True)
    root = committed(tmp / "kibana", {".nvmrc": "22.1.0\n", ".buildkite/pipelines/pull_request/base.yml": "steps:\n  - command: x.sh\n",
                                      "AGENTS.md": KIBANA_ROOT, "x-pack/plugins/alerting/AGENTS.md": KIBANA_NESTED,
                                      "x-pack/plugins/alerting/server/index.ts": "export const a = 1;\n",
                                      "x-pack/plugins/other/AGENTS.md": "# Other\n\nRun `node scripts/other_check.js`.\n",
                                      "x-pack/plugins/other/index.ts": "export const b = 1;\n"},
                     ("x-pack/plugins/alerting/server/index.ts", "export const a = 2;\n"))
    fake_node(home, "22.1.0")
    code, out, data = verify(root, home)
    check("Buildkite is named as unreadable CI, in the JSON too", "CI not readable here (buildkite)" in out and data.get("ci_unreadable") == ["buildkite"], out)
    check(".nvmrc selects the Node in a repo with no workflows", data["node"]["source"] == ".nvmrc" and data["node"]["used"] == "v22.1.0", data["node"])
    check("the NEAREST AGENTS.md's three prose commands are surfaced, not the root's or a sibling's",
          all(f"repo-declared check, run this: {c}" in out for c in ("node scripts/check.js --scope=local", "yarn test:jest x-pack/plugins/alerting",
                                                                      "node scripts/type_check.js"))
          and "scripts/other_check.js" not in out and "yarn test:jest --config x.js" not in out, out)
    check("the prose checks are in the JSON with their file and are never run",
          len(data["prose_checks"]) == 3 and all(p["from"].endswith("x-pack/plugins/alerting/AGENTS.md") for p in data["prose_checks"])
          and data["gates"] == [], data.get("prose_checks"))
    check("no runnable gate: NOT VERIFIED, exit 3, and --strict exits 2",
          "NOT VERIFIED" in out and data.get("verified") is False and code == 3 and verify(root, home, "--strict")[0] == 2, (code, out))
    task = tmp / "kibana-task"
    write(task, "SPEC.md", "---\nstatus: IMPLEMENTING\ntests:\n  unit: 'true'\n---\n\n# Spec: x\n")
    code, out, data = verify(root, home, "--task-dir", str(task))
    check("the spec's tests stand in for unreadable CI, and the prose checks stay beside them, printed and in the JSON",
          code == 0 and data.get("source") == "spec tests" and len(data["prose_checks"]) == 3
          and "repo-declared check, run this: node scripts/type_check.js" in out, out)


def test_prose_only_repo(tmp: Path) -> None:
    home = tmp / "home-prose"
    home.mkdir(parents=True)
    root = committed(tmp / "prose", {"AGENTS.md": "# Repo\n\nBefore a PR run `make check` and `make lint`.\n", "src/a.py": "a = 1\n"},
                     ("src/a.py", "a = 2\n"))
    code, out, data = verify(root, home)
    check("a CI-less repo surfaces the root AGENTS.md's commands, names no unreadable CI, and is not a pass",
          "run this: make check" in out and "run this: make lint" in out and "CI not readable" not in out
          and code == 3 and data.get("verified") is False, (code, out))
    code, out, _ = verify(committed(tmp / "bare", {"a.txt": "x\n"}), home)
    check("nothing declared at all is an error", code == 2 and "NOT VERIFIED" in out, (code, out))


def test_workflows_win(tmp: Path) -> None:
    """Workflows stay THE source: prose is not consulted, and unreadable CI falls through only without them."""
    root, home = fixture(tmp / "wf"), tmp / "home-wf"
    home.mkdir(parents=True)
    write(root, "AGENTS.md", "# Repo\n\nRun `make check`.\n")
    write(root, ".buildkite/pipeline.yml", "steps: []\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "prose and buildkite next to workflows")
    _, out, data = verify(root, home)
    check("with workflows nothing is unreadable and prose is not surfaced", "source: ci-workflow" in out and not data.get("ci_unreadable")
          and "repo-declared check" not in out and data.get("verified") is True, out)
    check("the JSON keeps schema_version 1 and every earlier key", data["schema_version"] == 1 and {"source", "gates", "node", "notes", "skipped"} <= set(data))
    root2 = fixture(tmp / "blk", workflow=False)
    write(root2, ".buildkite/pipeline.yml", "steps: []\n")
    write(root2, "AGENTS.md", "# R\n\n```gates\nunit: true\n```\n\nRun `make check`.\n")
    git(root2, "add", "-A")
    git(root2, "commit", "-q", "-m", "block and buildkite")
    code, out, data = verify(root2, home)
    check("unreadable CI falls through to the AGENTS.md gates block", "CI not readable here (buildkite)" in out and code == 0
          and data["source"] == "AGENTS.md gates block@main", (code, out))


def wf(trigger: str, extra: str = "") -> str:
    return f"on:{trigger}\njobs:\n  j:\n{extra}    steps:\n      - name: Gate\n        run: make gate\n"


EVALS_SHAPE = ("on:\n  pull_request:\n    branches: [main]\n  workflow_dispatch:\n    inputs:\n      provider:\n"
               "        type: choice\n        options: [openrouter, anthropic]\n")
TRIGGERS = {
    " push": True, " [push, pull_request]": True, "\n  pull_request:\n  push:\n    branches: [main]": True, "\n  - push": True,
    " pull_request_target": False, "\n  workflow_run:\n    workflows: [CI]": False, "\n  release:\n    types: [published]": False,
    " workflow_dispatch": False, " [push, workflow_dispatch]": True, " [push, pull_request, workflow_dispatch]": True,
    " [pull_request, pull_request_target]": False, "\n  push:\n    tags: ['v*']": False,
    "\n  push:\n    tags: ['v*']\n    branches: [main]": True, "\n  push:\n    tags: ['v*']\n  pull_request:": True,
}
PUBLISH_COMMANDS = ("npm publish", "pnpm publish", "yarn publish", "yarn npm publish", "docker push img:1", "gh release create v1",
                    "gh release upload v1 a.tgz", "gh release edit v1", "twine upload dist/*", "cargo publish", "gem push x.gem",
                    "git push origin HEAD", "npm ci && npm publish", "make build; docker push img", "make build\ngh release create v1",
                    "NPM_TOKEN=x npm publish --access public", "make a || git push")


def test_workflow_reading(tmp: Path) -> None:
    """Which workflows and steps become gates: CI triggers only, never a publish, never a gated job; setup lines dropped."""
    from crew.core.task.task_verify_env import is_partial
    from crew.core.task.task_verify_sources import block_gates, prose_commands, workflow_gates

    for trigger, mirrored in TRIGGERS.items():
        gates, skipped = workflow_gates({"a.yml": wf(trigger)})
        check(f"on:{trigger!r} {'is' if mirrored else 'is not'} mirrored, and a skip is recorded",
              bool(gates) == mirrored and (mirrored or any(s.startswith(("a.yml: workflow not mirrored (on: ", "a.yml: not CI (on: ")) for s in skipped)), gates)
    gates, skipped = workflow_gates({"evals.yml": EVALS_SHAPE + "jobs:\n  j:\n    steps:\n      - name: Gate\n        run: make gate\n"})
    check("a pull_request + workflow_dispatch workflow is mirrored", [g["command"] for g in gates] == ["make gate"] and not skipped, skipped)
    check("a workflow with no push or pull_request is named as not CI", workflow_gates({"nightly.yml": wf(" schedule")})[1] == ["nightly.yml: not CI (on: schedule)"])
    gates, skipped = workflow_gates({"a.yml": wf(" push", "    environment: production\n")})
    check("a job with environment: is skipped and says why", not gates and any("environment" in s for s in skipped), skipped)
    gated = wf(" push", "    if: startsWith(github.ref, 'refs/tags/')\n").replace("make gate", "npm publish")
    gates, skipped = workflow_gates({"a.yml": gated})
    check("a job-level if: is not mirrored and makes the run partial", gates == [] and "j: job with an if:, not mirrored" in skipped and is_partial(skipped))
    for command in PUBLISH_COMMANDS:
        step = "        run: |\n" + "".join(f"          {line}\n" for line in command.splitlines())
        gates, skipped = workflow_gates({"a.yml": f"on: push\njobs:\n  j:\n    steps:\n      - name: Ship\n{step}      - name: Unit\n        run: make unit\n"})
        check(f"`{command!r}` is never a gate and is recorded", [g["command"] for g in gates] == ["make unit"]
              and any(s.startswith("ship: runs a publish") for s in skipped) and is_partial(skipped), (gates, skipped))
    for command in ("npm run publish-docs", "echo npm publish", "git pushd", "docker pull img"):
        check(f"`{command}` is not mistaken for a publish", len(workflow_gates({"a.yml": wf(" push").replace("make gate", command)})[0]) == 1)
    gates, skipped = workflow_gates({"a.yml": "on: push\njobs:\n  j:\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci && npm test\n"
                                     "      - run: |\n          npm ci\n          npm run lint\n      - run: |\n          npm ci\n          pip install x\n"})
    check("`npm ci && npm test` keeps its gate, a block drops its leading setup lines, a setup-only step is skipped",
          [g["command"] for g in gates] == ["npm ci && npm test", "npm run lint"] and any("setup step" in s for s in skipped), (gates, skipped))
    text = "Run `npm test`.\n\n```gates\nunit: npm run check\n```\n\nThen `npm run lint`.\n"
    check("the gates block read is the block the prose commands leave out",
          [g["command"] for g in block_gates(text)] == ["npm run check"] and prose_commands(text) == ["npm test", "npm run lint"])
    root, home = fixture(tmp / "rel"), tmp / "home-rel"
    home.mkdir(parents=True)
    write(root, ".github/workflows/release.yml", "on:\n  push:\n    tags: ['v*']\njobs:\n  ship:\n    steps:\n      - run: npm publish\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "release workflow")
    _, out, _ = verify(root, home, "--list")
    check("--list names the workflows before any gate, never lists a publish, and names the release workflow",
          "workflows: .github/workflows/ci.yml" in out and ": npm publish" not in out
          and "unit-tests: sh check.sh" in out and ".github/workflows/release.yml: workflow not mirrored (on: push)" in out, out)


WORKFLOW_PARTIAL = ("on: push\njobs:\n  j:\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci\n"
                    "      - name: Cond\n        if: github.ref == 'x'\n        run: make deploy\n      - name: Unit\n        run: echo unit\n")


def test_partial_mirror_is_not_verified(tmp: Path) -> None:
    root, home = fixture(tmp / "pm"), tmp / "home-pm"
    home.mkdir(parents=True)
    write(root, ".github/workflows/ci.yml", WORKFLOW_PARTIAL)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "partial")
    code, out, data = verify(root, home)
    check("passing gates on a partial mirror are NOT VERIFIED (exit 3), counted, listed, said before any gate line",
          code == 3 and data.get("verified") is False and data.get("partial") is True and [g["exit"] for g in data["gates"]] == [0]
          and "skipped: 2 steps" in out and "not mirrored: 1 uses: steps" in out
          and out.index("NOT VERIFIED: partial mirror (1 steps skipped)") < out.index("exit="), (code, out))
    check("--strict makes it exit 2", verify(root, home, "--strict")[0] == 2)
    out_json = root.parent / "gates.json"
    cli("--repo", str(root), "--base", "main", "--out", str(out_json), "--background", home=home)
    waited = cli("--wait", str(out_json), "--timeout", "60", home=home)
    check("--wait agrees with the foreground path", waited.returncode == 3 and "NOT VERIFIED: partial mirror (1 steps skipped)" in waited.stdout, waited)
    write(root, ".github/workflows/ci.yml", WORKFLOW_PARTIAL.replace("echo unit", "exit 1"))
    git(root, "commit", "-qam", "failing")
    check("a failed gate still exits 1 on a partial mirror", verify(root, home)[0] == 1)


NOT_CI = {  # one CI file, the rest scheduled or dispatched by hand
    "ci.yml": "on:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n"
              "      - run: npm ci\n      - name: Unit\n        run: echo unit\n",
    "generate.yml": "on:\n  schedule:\n    - cron: '0 8 * * *'\n  workflow_dispatch:\n    inputs:\n      dry_run:\n        type: boolean\n",
    "smoke.yml": "on:\n  schedule:\n    - cron: '15 6 * * *'\n",
    "migrate.yml": "on:\n  workflow_dispatch:\n",
    "hook.yml": "on:\n  repository_dispatch:\n    types: [deploy]\n",
}


def test_non_ci_workflows_are_not_partial(tmp: Path) -> None:
    root, home = fixture(tmp / "nc", workflow=False), tmp / "home-nc"
    home.mkdir(parents=True)
    for name, trigger in NOT_CI.items():
        write(root, f".github/workflows/{name}", trigger + ("" if name == "ci.yml" else "jobs:\n  run:\n    steps:\n      - name: Deploy\n        run: make deploy\n"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "workflows")
    code, out, data = verify(root, home)
    check("CI steps beside schedule- and dispatch-only workflows are verified (exit 0), each other workflow named not CI",
          code == 0 and data.get("verified") is True and data.get("partial") is False and [g.get("command") for g in data["gates"]] == ["echo unit"]
          and all(f".github/workflows/{name}: not CI (on: " in out for name in NOT_CI if name != "ci.yml"), (code, out))
    write(root, ".github/workflows/ci.yml", NOT_CI["ci.yml"] + "      - name: Cond\n        if: github.ref == 'x'\n        run: make it\n")
    git(root, "commit", "-qam", "conditional step")
    code, _, data = verify(root, home)
    check("a skipped step inside the CI workflow still makes the run partial", code == 3 and data.get("partial") is True)


def test_workflow_scalars_stay_as_written() -> None:
    """`on` stays a key and every scalar a string as written (`3.10` stays `3.10`); unreadable YAML is no workflow."""
    from crew.core.task.task_verify_sources import workflow

    doc = workflow("on:\n  push:\nenv:\n  PYTHON: 3.10\njobs:\n  j:\n    timeout-minutes: 5\n    continue-on-error: true\n")
    assert doc == {"on": {"push": ""}, "env": {"PYTHON": "3.10"}, "jobs": {"j": {"timeout-minutes": "5", "continue-on-error": "true"}}}
    assert workflow("jobs: [") == {}


REPORT = """## Implementation Report

**Tasks:** 2/2 passed

### Quality gates
knip exit=1 (prose for people: only the block below is read)

```crew-reply
{data}
```
"""
REPORT_GATES = {"schema_version": 1, "state": "done", "gates": [
    {"name": "knip", "exit": 1, "command": "npm run knip"}, {"name": "biome", "exit": 0, "command": "npx biome ci ."}]}
GATES = [{"name": "knip", "exit": 1}, {"name": "biome", "exit": 0}]
CLAIM = {"claim": "the hook runs", "verify": "bash hook-test.sh"}
OLD_REPORT = "## Implementation Report\n\n**Tasks:** 1/1 passed\n\n### Quality gates\n- `npm test` — pass\n"


def report_text(**data: object) -> str:
    tasks = {"passed": 2, "total": 2}
    return REPORT.format(data=json.dumps({"schema_version": 1, "tasks": tasks, "gates": GATES, "unverified_claims": [CLAIM], **data}))


# (case, report text, gates JSON or None, the problem it names, "" for none)
REPORT_CASES = (
    ("a block that matches the verify result passes", report_text(), REPORT_GATES, ""),
    ("gates that differ from the verify result fail", report_text(gates=GATES[:1]), REPORT_GATES, "differ from the verify result"),
    ("an empty claim list is valid", report_text(unverified_claims=[]), REPORT_GATES, ""),
    ("an unverified claim with no verify command fails", report_text(unverified_claims=[{"claim": "x"}]), REPORT_GATES, "verify is missing"),
    ("a report with no block fails", OLD_REPORT, None, "missing"),
    ("a block that is not JSON fails", REPORT.format(data="not json"), REPORT_GATES, "malformed"),
)


@pytest.mark.parametrize("case,text,gates,needle", REPORT_CASES, ids=[case[0] for case in REPORT_CASES])
def test_report_check(case: str, text: str, gates: dict | None, needle: str, tmp: Path) -> None:
    """A builder's report may claim a gate only as the gates JSON recorded it."""
    from crew.core.task.task_builder_report import load_gates, problems

    (tmp / "gates.json").write_text(json.dumps(gates or {}), encoding="utf-8")
    found = problems(text, load_gates(tmp / "gates.json") if gates else None)
    assert (needle in " ".join(found)) if needle else not found, found


def test_report_parsers_on_an_old_report(tmp: Path) -> None:
    from crew.core.task.task_builder_report import capped, load_gates, unverified_claims

    many = report_text(unverified_claims=[{"claim": f"claim {i}", "verify": f"cmd {i}"} for i in range(8)])
    check("the claims are capped with a pointer to the rest", capped(many, 5)[-1] == "(+3 more in REPORT.md)")
    check("every reader returns empty for a report with no block", unverified_claims(OLD_REPORT) == [] and capped(OLD_REPORT, 5) == [])
    check("an unreadable gates file is not a crash", load_gates(tmp / "missing.json") is None)
    (tmp / "gates.json").write_text(json.dumps({"gates": [{"name": "build", "exit": 0}]}), encoding="utf-8")
    (tmp / "gates.fast.json").write_text(json.dumps({"gates": [{"name": "unit", "exit": 0}]}), encoding="utf-8")
    check("an explicit path is read as given, whatever sits beside it", load_gates(tmp / "gates.json") == {"build": 0}, load_gates(tmp / "gates.json"))


def tiered_repo(tmp: Path, unit: str = "echo unit") -> Path:
    root = fixture(tmp, workflow=False)
    block = f"# Repo\n\n```gates\nunit: {unit}\nlint: echo lint\ntier fast: Unit, ghost\nprojects: echo app\n```\n"
    write(root, "AGENTS.md", block)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "tiered gates")
    return root


def test_tier_lines_are_settings_not_gates() -> None:
    from crew.core.task.task_verify_sources import block_gates, projects_line, tier_lines

    text = "```gates\nenv: A=1\nunit: echo u\ntier fast: Unit, Type Check\nprojects: ls\n```\n"
    check("tier and projects lines are never gates", [g["name"] for g in block_gates(text)] == ["unit"], block_gates(text))
    check("tier names go through slug", tier_lines(text) == {"unit": "fast", "type-check": "fast"}, tier_lines(text))
    check("the projects command is read", projects_line(text) == "ls" and projects_line("```gates\nunit: x\n```") == "")


def test_tier_fast_and_build_runs(tmp: Path) -> None:
    root, home, task = tiered_repo(tmp / "tier"), tmp / "home-tier", tmp / "task"
    home.mkdir(parents=True)
    args = ("--repo", str(root), "--base", "main", "--task-dir", str(task))
    done = cli(*args, "--tier", "fast", home=home)
    out = done.stdout + done.stderr
    fast = json.loads((task / "gates.fast.json").read_text(encoding="utf-8"))
    check("a fast run that passes exits 5", done.returncode == 5, out)
    check("it writes gates.fast.json and no gates.json", not (task / "gates.json").exists())
    check("only the fast gates ran", [g["name"] for g in fast["gates"]] == ["unit"], fast["gates"])
    check("the result says it is fast, unverified and what was not run",
          fast["tier"] == "fast" and fast["verified"] is False and fast["not_run"] == [{"name": "lint", "tier": "build"}], fast)
    check("an unknown tier name is a warning and the gate stays build", any("ghost" in n for n in fast["notes"]), fast["notes"])
    check("the output names the tier and the gates not run, and never says pass",
          "tier: fast; not run: lint (build)" in out and "FAST ONLY" in out and "verify: pass" not in out, out)
    done = cli(*args, home=home)
    build = json.loads((task / "gates.json").read_text(encoding="utf-8"))
    check("a build run runs every gate and exits 0", done.returncode == 0 and [g["name"] for g in build["gates"]] == ["unit", "lint"], done.stdout)
    check("a gate that passed in the fast run is cached", build["gates"][0]["cached"] is True and build["tier"] == "build", build["gates"])
    check("the build run leaves the fast result alone", (task / "gates.fast.json").is_file())
    failing = tiered_repo(tmp / "tier-fail", unit="exit 3")
    done = cli("--repo", str(failing), "--base", "main", "--tier", "fast", "--out", str(tmp / "f.json"), home=home)
    check("a failed fast gate exits 1", done.returncode == 1, done.stdout)


def test_tier_fast_with_only_a_build_gate_is_not_verified(tmp: Path) -> None:
    root, home = tiered_repo(tmp / "tier-only"), tmp / "home-tier-only"
    home.mkdir(parents=True)
    code, out, _ = verify(root, home, "--tier", "fast", "--only", "lint")
    check("no gate of the tier matches --only: exit 3 and the message says so", code == 3 and "NOT VERIFIED: no gate in tier fast matches --only" in out, out)


def test_tier_fast_background_wait_gives_the_fast_answer(tmp: Path) -> None:
    root, home, task = tiered_repo(tmp / "tier-bg"), tmp / "home-tier-bg", tmp / "task"
    home.mkdir(parents=True)
    started = cli("--repo", str(root), "--base", "main", "--task-dir", str(task), "--tier", "fast", "--background", home=home)
    waited = cli("--wait", str(task / "gates.fast.json"), home=home)
    out = waited.stdout + waited.stderr
    check("the background fast run starts and writes the fast result", started.returncode == 0 and "gates.fast.json" in started.stdout, started)
    check("--wait exits 5 and prints the FAST ONLY summary", waited.returncode == 5 and "FAST ONLY" in out and "unit exit=0" in out, out)


def test_identical_placeholder_gates_are_all_scoped(tmp: Path) -> None:
    from crew.core.task.task_verify_scope import scope_gates

    gate = {"name": "unit", "command": "echo {changed}"}
    runnable, scoped, unresolvable = scope_gates([dict(gate), dict(gate), {"name": "lint", "command": "echo lint"}], "", tmp, "no-such-ref")
    check("both identical gates are split off; the plain gate stays", [g["name"] for g in runnable] == ["lint"] and len(unresolvable) == 2 and not scoped, (runnable, unresolvable))


@pytest.mark.parametrize("crash", ["unresolvable-repo", "mid-run"])
def test_crashed_run_overwrites_stale_results_in_the_task_dir(crash: str, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, home, task = tiered_repo(tmp / "crash"), tmp / "home-crash", tmp / "task"
    home.mkdir(parents=True)
    stale = json.dumps({"schema_version": 1, "state": "done", "verified": True, "gates": [{"name": "unit", "exit": 0}]})
    write(task, "gates.json", stale)
    write(task, "gates.fast.json", stale)
    if crash == "mid-run":
        from crew.core.task import task_verify

        def boom(*_args: object, **_kwargs: object) -> dict:
            raise RuntimeError("boom")

        monkeypatch.setattr(task_verify, "run_gate", boom)
    repo = root if crash == "mid-run" else tmp / "not-a-repo"
    cli("--repo", str(repo), "--base", "main", "--task-dir", str(task), "--tier", "fast", home=home)
    for name in ("gates.json", "gates.fast.json"):
        result = json.loads((task / name).read_text(encoding="utf-8"))
        check(f"{name} no longer holds the stale pass", result["state"] == "failed" and result["verified"] is False, result)


def test_tier_is_ignored_without_a_declaration(tmp: Path) -> None:
    root, home, task = fixture(tmp / "untiered", workflow=False), tmp / "home-untiered", tmp / "task"
    home.mkdir(parents=True)
    write(root, "AGENTS.md", "```gates\nunit: echo unit\nlint: echo lint\ntier fast: ghost\n```\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "gates")
    write(task, "gates.fast.json", "{}")
    done = cli("--repo", str(root), "--base", "main", "--task-dir", str(task), "--tier", "fast", home=home)
    result = json.loads((task / "gates.json").read_text(encoding="utf-8"))
    check("every gate runs and the run can pass", done.returncode == 0 and [g["name"] for g in result["gates"]] == ["unit", "lint"], done.stdout)
    check("no tier is recorded and the stale fast result is removed", "tier" not in result and not (task / "gates.fast.json").exists(), result)


def test_placeholder_expansion(tmp: Path) -> None:
    from crew.core.task.task_verify_scope import CAP, expand, run_projects
    from crew.lib.git import changed_paths

    one = expand("t {changed} -- {projects}", ["a b.ts", "c'd"], ["app", "lib x"])
    check("every value is shell-quoted and space-separated", one.outcome == "expanded" and one.command == "t 'a b.ts' 'c'\"'\"'d' -- app 'lib x'", one)
    check("a command with no placeholder is untouched", expand("make", [], None) == expand("make", ["x"], []))
    check("nothing changed is scoped out", expand("t {changed}", [], None).outcome == "scoped_out")
    check("no affected project is scoped out", expand("t {projects}", ["a"], []).outcome == "scoped_out")
    check("a missing or failed projects command is unresolvable", expand("t {projects}", ["a"], None).outcome == "unresolvable")
    over = expand("t {changed}", ["x" * 1000] * (CAP // 1000 + 1), None)
    check("past 64 KiB the gate is unresolvable", over.outcome == "unresolvable" and "KiB" in over.reason, over.reason)
    root = fixture(tmp / "scope", workflow=False)
    check("the projects command reads the paths on stdin", run_projects("sort -r", ["a", "b"], root) == ["b", "a"])
    check("a failing or empty command is None", run_projects("exit 3", ["a"], root) is None and run_projects("", ["a"], root) is None)
    write(root, "gone.txt", "x")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "gone")
    (root / "gone.txt").unlink()
    write(root, "check.sh", "changed\n")
    write(root, "new.txt", "x")
    check("changed paths: edited and untracked in, deleted out", changed_paths(root, "HEAD") == ["check.sh", "new.txt"], changed_paths(root, "HEAD"))


def scoped_repo(tmp: Path, gates: str, projects: str = "cat") -> Path:
    root = fixture(tmp, workflow=False)
    write(root, "AGENTS.md", f"```gates\n{gates}\nprojects: {projects}\n```\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "gates")
    return root


def test_placeholder_gates_run_scope_out_and_miss_the_cache(tmp: Path) -> None:
    home = tmp / "home-scope"
    home.mkdir(parents=True)
    root = scoped_repo(tmp / "scope", "unit: echo run {changed}\nlint: echo lint {projects}", projects="head -n 1")
    code, out, data = verify(root, home)
    check("nothing changed: both gates are scoped out and the run is not verified (exit 3)",
          code == 3 and data["verified"] is False and [g["name"] for g in data["scoped_out"]] == ["unit", "lint"] and not data["gates"], out)
    check("the output says nothing ran and names what was scoped out",
          "NOT VERIFIED: every gate was scoped out; nothing ran" in out and "scoped out: unit (no changed paths), lint (no affected projects)" in out, out)
    write(root, "gone.txt", "x")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "gone")
    (root / "gone.txt").unlink()
    code, out, data = verify(root, home)
    check("a deletion-only diff scopes every `{changed}` gate out: exit 3, not verified", code == 3 and data["verified"] is False and not data["gates"], out)
    write(root, "a b.txt", "x")
    code, out, data = verify(root, home)
    gates = {g["name"]: g for g in data["gates"]}
    check("changed paths are quoted into the command", gates["unit"]["command"] == "echo run 'a b.txt'" and gates["lint"]["command"] == "echo lint 'a b.txt'", gates)
    check("the run passes", code == 0 and data["verified"] is True and "scoped_out" not in data, out)
    write(root, "c.txt", "x")
    _, _, again = verify(root, home)
    check("another path set misses the cache", again["gates"][0]["cached"] is False, again["gates"])
    write(root, "AGENTS.md", "```gates\nunit: echo {projects}\nprojects: exit 3\n```\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "broken projects")
    code, out, data = verify(root, home)
    check("a failing projects command leaves the gate unresolvable and the run partial (exit 3)", code == 3 and data["partial"] is True and not data["gates"], out)


def test_unreadable_changed_paths_leave_the_gate_unresolvable(tmp: Path) -> None:
    home = tmp / "home-nobase"
    home.mkdir(parents=True)
    root = scoped_repo(tmp / "nobase", "unit: echo {changed}")
    git(root, "update-ref", "-d", "refs/heads/main")
    git(root, "checkout", "-q", "--orphan", "solo")
    git(root, "commit", "-q", "-m", "only")
    out = root.parent / "gates.json"
    done = cli("--repo", str(root), "--out", str(out), home=home)
    text = done.stdout + done.stderr
    check("no base to diff against: exit 3, no traceback, the git error is the reason", done.returncode == 3 and "Traceback" not in text and "unit: unresolvable" in text, text)


def test_sandbox_denial_adds_a_rerun_note(tmp: Path) -> None:
    home = tmp / "home-sandbox"
    home.mkdir(parents=True)
    root = scoped_repo(tmp / "sandbox", "unit: echo 'rm: Operation not permitted' >&2; exit 1\nlint: exit 1")
    code, out, data = verify(root, home)
    check("the failure is still a failure", code == 1, out)
    check("the note names the gate that hit the denial, not the other", "verify: unit failed with `Operation not permitted`" in out and "lint failed" not in out and "rerun with full permissions" in out, out)
    check("the result records the denial", data["sandbox_denied"] == ["unit"], data)


def test_cli_tier_fast_end_to_end_with_projects(tmp: Path) -> None:
    home, task = tmp / "home-cli", tmp / "task"
    home.mkdir(parents=True)
    root = scoped_repo(tmp / "cli", "unit: echo unit {projects}\nlint: echo lint\ntier fast: unit")
    write(root, "pkg/a.ts", "x")
    done = cli("--repo", str(root), "--base", "main", "--task-dir", str(task), "--tier", "fast", home=home)
    fast = json.loads((task / "gates.fast.json").read_text(encoding="utf-8"))
    check("the flag reaches the runner: fast exit, the expanded command, the unrun gate",
          done.returncode == 5 and fast["gates"][0]["command"] == "echo unit pkg/a.ts" and fast["not_run"] == [{"name": "lint", "tier": "build"}], done.stdout + done.stderr)
