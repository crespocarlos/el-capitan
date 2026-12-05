#!/usr/bin/env python3
"""Every adapter gives every harness-free hook rule the same verdicts. Render goldens: `test_harness_render.py`;
add-ons: `test_harness_addons.py`.

Hook cases: each shell row of `hook_cases.py` is sent as each adapter's `pre_shell` fixture
(`evals/fixtures/harness/<id>/`), each file row as its `pre_write` fixture, through crew-hook's normalize, dispatch and
encode in this process, each rule script a real `bash` run in the row's environment and cwd. The rules read no harness
but in their log line, so the adapters whose events agree on everything else share one run, each encoding its answer;
the launcher itself (stdin, internal errors) runs as `crew-hook.py <id> <event>` in the tests below the cases. A
deny names its off switches and the row's rule; a demoted rule (`DEMOTED`) denies only where the adapter's manifest
declares no deny rule that holds (the cursor fallback), so its row expects an allow elsewhere. An allow fails on any
output beyond the harness's empty answer. `gitleaks` is a stub on PATH that finds the AKIA key. The claude-code rows
also run under `/bin/bash` (bash 3.2 on macOS). Every rule script survives unreadable input and a missing
`jq` with exit 0 and at most one stderr line, and every hook file is in `contract.json`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from harness_fixtures import fill, fixture_for
from hook_cases import ALLOW, DENY, ENV, MESSAGES, MISSING, PAYLOADS, READS, SAYS, SECRET, SILENT
from review_fixture import register_hooks

from crew.harness import adapters, crew_hook, cursor
from crew.lib.files import utc_stamp

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "hooks"
FILE_HOOKS = [HOOKS / "pr-review-reads.sh", HOOKS / "skill-gate.sh"]
GUARDS = [HOOKS / "guard" / "shell.sh"]
# The rules a harness with a deny capability holds with its own deny and ask rules (docs/hooks.md).
DEMOTED = {"local-pr-ref", "pr-repo"}
DENIER = re.compile(r"EL_CAPITAN_GUARD_([A-Z_]+)=off for this guard")
# Exit 3 (gitleaks' --exit-code) when the scanned text, or the commits its `--log-opts` name, hold the fixture's AKIA key.
GITLEAKS = """#!/bin/sh
if [ "$1" = stdin ]; then grep -q AKIA && exit 3; exit 0; fi
for arg; do case "$arg" in --log-opts=*) opts=${arg#--log-opts=} ;; esac; repo=$arg; done
case "$opts" in " "* | *" " | *"  "*) exit 0 ;; esac  # gitleaks splits on each space; git fails on the empty word, gitleaks exits 0
log=$(git -C "$repo" log -p ${opts:-HEAD}) || exit 1
case "$log" in *AKIA*) exit 3 ;; esac
exit 0
"""
pytestmark = pytest.mark.timeout(300)
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def shell_harnesses() -> list[str]:
    return [harness for harness in adapters.IDS if adapters.manifest(harness)["events"]["pre_shell"].get("native")]


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env={**os.environ, **GIT_ID})


def repository(path: Path, files: dict[str, str]) -> Path:
    """A repository on `main` with `files` committed and git auto-maintenance off."""
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    # no detached gc or maintenance writes `.git` while `fixture()` copies the base repository
    git(path, "config", "gc.auto", "0")
    git(path, "config", "maintenance.auto", "false")
    for name, text in {"base.txt": "base\n", **files}.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text, encoding="utf-8")
        git(path, "add", name)
    git(path, "commit", "-qm", "base")
    return path


def stage(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)


def merge(repo: Path, branch: str, code: int) -> None:
    result = subprocess.run(["git", "-C", str(repo), "merge", "--no-commit", branch], capture_output=True, env={**os.environ, **GIT_ID})
    assert result.returncode == code, result.stderr.decode()


def merge_fixtures(trees: dict[str, Path], big: str) -> None:
    git(trees["mergeclean"], "checkout", "-q", "-b", "incoming")
    stage(trees["mergeclean"], "big.txt", big)
    git(trees["mergeclean"], "commit", "-qm", "incoming")
    git(trees["mergeclean"], "checkout", "-q", "main")
    stage(trees["mergeclean"], "main.txt", "main\n")
    git(trees["mergeclean"], "commit", "-qm", "main")
    merge(trees["mergeclean"], "incoming", 0)
    git(trees["mergeleak"], "checkout", "-q", "-b", "incoming")
    stage(trees["mergeleak"], "conflict.txt", "incoming\n")
    git(trees["mergeleak"], "commit", "-qm", "incoming")
    git(trees["mergeleak"], "checkout", "-q", "main")
    stage(trees["mergeleak"], "conflict.txt", "main\n")
    git(trees["mergeleak"], "commit", "-qm", "main")
    merge(trees["mergeleak"], "incoming", 1)
    stage(trees["mergeleak"], "conflict.txt", f"resolved\n{SECRET}\n")


def fixture(home: Path) -> dict[str, Path]:
    names = ("clean", "detached", "large", "addable", "staged", "bigleak", "loose", "corrupt", "ctrlleak", "sidepush", "mergeclean", "mergeleak")
    base = repository(home / "base-repo", {})  # every tree with only the base commit is a copy of one repository
    trees = {name: Path(shutil.copytree(base, home / name, symlinks=True)) for name in names}
    trees["source"] = repository(home / "source", {"tracked.txt": "one\n", "src/pull/handler.ts": "x\n"})
    trees["source-sub"] = trees["source"] / "src" / "pull"
    big = "".join(f"{n}\n" for n in range(40000))
    stage(trees["large"], "big.txt", big)
    (trees["addable"] / "notes.txt").write_text("plain notes\n", encoding="utf-8")
    (trees["ctrlleak"] / "\x1f").mkdir()
    stage(trees["ctrlleak"], "\x1f/leak.txt", SECRET + "\n")
    trees["pushleak"] = repository(home / "pushleak", {"leak.txt": SECRET + "\n"})
    trees["leaky"] = repository(home / "leaky", {"config.txt": "a=1\n"})
    (trees["leaky"] / "leak.txt").write_text(SECRET + "\n", encoding="utf-8")
    (trees["leaky"] / "config.txt").write_text(SECRET + "\n", encoding="utf-8")
    stage(trees["staged"], "leak.txt", SECRET + "\n")
    stage(trees["bigleak"], "c.txt", SECRET + "\n" + big)
    (trees["loose"] / ".env.local").write_text(SECRET + "\n", encoding="utf-8")
    (trees["loose"] / "base.txt").write_text("changed\n", encoding="utf-8")
    (trees["corrupt"] / ".git" / "index").write_bytes(b"not an index")
    git(trees["detached"], "checkout", "-q", "--detach", "HEAD")
    git(trees["clean"], "remote", "add", "upstream", "https://example.invalid/upstream.git")
    git(trees["clean"], "branch", "feature")  # the destructive-git ALLOW rows push `feature`; credentials denies an unresolvable ref
    git(trees["sidepush"], "checkout", "-q", "-b", "dirty")  # a secret on a local branch on no remote
    stage(trees["sidepush"], "leak.txt", SECRET + "\n")
    git(trees["sidepush"], "commit", "-qm", "leak")
    git(trees["sidepush"], "checkout", "-q", "main")
    trees["sidematch"] = Path(shutil.copytree(trees["sidepush"], home / "sidematch", symlinks=True))
    git(trees["sidematch"], "config", "push.default", "matching")  # a bare push publishes more than the current branch
    merge_fixtures(trees, big)
    trees["conventional"] = repository(home / "conventional", {})  # a history of Conventional Commits turns commit-format on
    for n in range(12):
        git(trees["conventional"], "commit", "-q", "--allow-empty", "-m", f"fix: step {n}")
    stage(trees["conventional"], "notes.txt", "notes\n")
    (trees["conventional"] / "msg.txt").write_text("# comment\nupdate the notes\n", encoding="utf-8")
    trees["nested"] = repository(home / "nested", {"sub/a.txt": "a\n"})
    trees["nested-sub"] = trees["nested"] / "sub"
    (trees["nested"] / "notes.txt").write_text("plain notes\n", encoding="utf-8")
    (trees["nested"] / "leak.txt").write_text(SECRET + "\n", encoding="utf-8")
    trees["nogit"] = home / "nogit"
    trees["nogit"].mkdir()
    (home / ".agent").mkdir(exist_ok=True)
    (home / ".agent" / "hooks").symlink_to(HOOKS)
    return trees


def decode(code: int, out: str, err: str, loose: bool = False) -> tuple[str, str]:
    """(`allow`, `deny` or `unknown`, the message): an exit-2 denial with one stderr line (Claude-shaped), or one JSON
    object with `permission: deny`; an allow is exit 0 with nothing but the harness's empty answer."""
    if code == 2 and len(err.splitlines()) == 1 and not out:
        return "deny", err
    if code != 0 or (err and not loose) or len(err.splitlines()) > 1:
        return "unknown", out + err
    if out in ("", "{}"):
        return "allow", ""
    try:
        answer = json.loads(out)
    except ValueError:
        return "unknown", out
    return ("deny", str(answer.get("user_message"))) if answer.get("permission") == "deny" else ("unknown", out)


def hook(harness: str, native: str, payload: dict, env: dict, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "crew.harness.crew_hook", harness, native],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        cwd=str(cwd),
        timeout=120,
    )


def rule_runner(env: dict, cwd: Path) -> crew_hook.Runner:
    """crew-hook's rule runner for one row in process: each rule script runs in the row's environment and, when the
    event names no directory, in the row's cwd, as under the launcher started there."""

    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        kwargs["cwd"] = kwargs.get("cwd") or str(cwd)
        return subprocess.run(*args, env=env, **kwargs)  # pyright: ignore[reportCallIssue, reportArgumentType]

    return run


def harness_free(event: dict | None, cwd: Path) -> str:
    """The event as the rules read it: everything but the harness and its native event name, which they only log, and
    with no cwd the directory crew-hook runs in."""
    if event is None:
        return "null"
    return json.dumps({**{key: value for key, value in event.items() if key not in ("harness", "native")}, "cwd": event["cwd"] or str(cwd)}, sort_keys=True)


def dispatched(event: dict | None, env: dict, cwd: Path) -> tuple[dict, list[str]]:
    """crew-hook's dispatch of the contract's rules for a normalised event, in process, and its stderr lines; each rule
    script is a real `bash` run in `env` and, when the event names no directory, in `cwd`."""
    errors: list[str] = []
    hooks = Path(env["HOME"]) / ".agent" / "hooks"
    return (crew_hook.dispatch(event, hooks, errors, rule_runner(env, cwd)) if event is not None else {}), errors


def encoded(harness: str, native: str, answer: tuple[dict, list[str]]) -> subprocess.CompletedProcess:
    """What crew-hook's launcher writes for the dispatched answer, in the harness's shape (`crew_hook.answer`)."""
    result, errors = answer
    stdout, stderr, code = crew_hook.answer(harness, native, result, errors)
    return subprocess.CompletedProcess([harness, native], code, stdout, stderr)


def run_row(row: dict, env: dict, call: Callable[..., subprocess.CompletedProcess] = hook) -> str:
    """`deny <rule>`, `allow`, or `error: ...` for one row through crew-hook; a deny names its off switches."""
    done = call(row["harness"], row["native"], row["payload"], env, row["cwd"])
    if row.get("warns") and len(done.stderr.strip().splitlines()) != row["warns"]:
        return f"error: expected {row['warns']} warn line(s) on stderr, got {done.stderr[:300]!r}"
    verdict, said = decode(done.returncode, done.stdout.strip(), done.stderr.strip(), row.get("loose", False))
    if verdict == "unknown":
        return f"error: exit {done.returncode} stdout={done.stdout[:200]!r} stderr={done.stderr[:300]!r}"
    if verdict == "allow":
        return verdict
    found = DENIER.search(said)
    if not found or "EL_CAPITAN_GUARDS=off" not in said:
        return f"error: a denial without its rule's switch and EL_CAPITAN_GUARDS=off: {said[:300]!r}"
    rule = found.group(1).lower().replace("_", "-")
    says, never = MESSAGES.get(rule, ((), ()))
    if rule == row["by"] and (any(text not in said for text in says) or any(text in said for text in never)):
        return f"error: {rule} denial must say {says} and never {never}: {said[:300]!r}"
    return f"deny {rule}"


def expected(by: str | None, harness: str) -> str | None:
    """The rule a row expects from this harness: a demoted rule is silent where the manifest's deny rules hold."""
    return None if by in DEMOTED and adapters.deny_rules(adapters.manifest(harness), "default") else by


def expand(text: str, places: dict[str, Path]) -> str:
    for name, path in places.items():
        text = text.replace("{" + name + "}", str(path))
    return text


def shell_rows(kind: str, table: list, places: dict[str, Path], env: dict, harnesses: list[str]) -> list[dict]:
    rows = []
    for command, tree, by in table:
        filled = expand(command, places)
        for harness in harnesses:
            native, payload = fixture_for(harness, "pre_shell")
            rows.append(
                {
                    "label": f"{kind} {command[:70]!r} in {tree}",
                    "harness": harness,
                    "native": native,
                    "cwd": places[tree],
                    "env": env,
                    "payload": fill(payload, {"command": filled, "cwd": str(places[tree]), "session": "s"}),
                    "by": expected(by, harness),
                    "command": filled,
                }
            )
    return rows


def read_rows(places: dict[str, Path]) -> list[dict]:
    """Each read row in each harness's `pre_read` shape, as the row's subagent; a row naming a review gets a subagent
    transcript beside the session's whose dispatch prompt carries that review's marker."""
    rows = []
    session = places["home"] / "session" / "s.jsonl"
    for index, (fields, agent, tree, by, *review) in enumerate(READS):
        filled = {key: expand(value, places) for key, value in fields.items()}
        tool = filled.pop("tool_name")
        agent_id = f"read{index}" if review else ""
        if review:
            prompt = f"crew-review-out: {expand(review[0], places)} adversarial {'0' * 32}\nReview this."
            line = {"role": "user", "content": prompt} if review[1:] == ["role"] else {"type": "user", "message": {"role": "user", "content": prompt}}
            transcript = session.parent / "s" / "subagents" / f"agent-{agent_id}.jsonl"
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text(json.dumps(line) + "\n", encoding="utf-8")
        for harness in [h for h in adapters.IDS if adapters.manifest(h)["events"]["pre_read"].get("native")]:
            native, payload = fixture_for(harness, "pre_read")
            values = {"fields": filled, "cwd": str(places[tree]), "session": "s", "agent_type": agent, "agent_id": agent_id, "transcript": str(session)}
            payload = {**fill(payload, values), "tool_name": tool}
            label = f"read {fields} as {agent or 'the session'}" + (f" of {review[0]}" if review else "")
            rows.append({"label": label, "harness": harness, "native": native, "cwd": places[tree], "env": {}, "payload": payload, "by": by})
    return rows


def cases(places: dict[str, Path]) -> list[dict]:
    """One row per table entry and harness: what to send, where, and what must come back."""
    every = shell_harnesses()
    rows = shell_rows("deny", DENY, places, {}, every) + shell_rows("allow", [(c, t, None) for c, t in ALLOW], places, {}, every)
    for command, tree, tool, env, by in MISSING:
        rows += [{**row, "loose": True, "missing": (tool,)} for row in shell_rows(f"no-{tool} {env}", [(command, tree, by)], places, env, every)]
    for command, tree, env, by in ENV:
        rows += shell_rows(f"env {env}", [(command, tree, by)], places, env, every)
    for label, *payloads in PAYLOADS:
        rows += [
            {
                "label": f"allow payload {label}",
                "harness": "cursor" if payload["hook_event_name"][:1].islower() else "claude-code",
                "native": payload["hook_event_name"],
                "payload": payload,
                "cwd": places["nogit"],
                "by": None,
                "env": {},
            }
            for payload in payloads
        ]
    return rows + read_rows(places)


def path_without(home: Path, *tools: str) -> str:
    """PATH with `tools` removed: a directory that holds one of them is replaced by a copy of its links without it, and
    every other directory stays as it is (built once, before any thread runs)."""
    entries = []
    for directory in filter(os.path.isdir, [str(home / "gitleaks-bin"), *os.environ.get("PATH", "").split(os.pathsep), "/usr/bin", "/bin"]):
        if not any(os.path.exists(os.path.join(directory, tool)) for tool in tools):
            entries.append(directory)
            continue
        shim = home / "shims" / (directory.strip("/").replace("/", "-") + "-no-" + "-".join(sorted(tools)))
        if not shim.is_dir():
            shim.mkdir(parents=True)
            for entry in os.listdir(directory):
                if entry not in tools:
                    (shim / entry).symlink_to(os.path.join(directory, entry))
        entries.append(str(shim))
    return os.pathsep.join(entries)


def bashes(home: Path) -> list[str]:
    """PATH prefixes: none (the bash on PATH), and one whose `bash` is /bin/bash when that is another bash."""
    found = shutil.which("bash") or "/bin/bash"
    if os.path.realpath(found) == os.path.realpath("/bin/bash") or not os.path.exists("/bin/bash"):
        return [""]
    shim = home / "bash32"
    if not shim.is_dir():
        shim.mkdir()
        (shim / "bash").symlink_to("/bin/bash")
    return ["", str(shim)]


def row_env(row: dict, env: dict, home: Path, bash: str) -> dict:
    """The row's environment: its missing tools removed from PATH, a bash prefix first."""
    hidden = row.get("missing", ())
    path = path_without(home, *hidden) if hidden else env["PATH"]
    return {**env, **row["env"], "PATH": os.pathsep.join(filter(None, [bash, path]))}


def failure(row: dict, verdict: str, bash: str) -> str:
    where = f"{row['label']} [{row['harness']} {row['native']}{', /bin/bash' if bash else ''}]"
    by = row["by"]
    if verdict.startswith("error"):
        return f"{where}: {verdict}"
    if by is None and verdict != "allow":
        return f"{where}: denied by {verdict}"
    if by is not None and verdict != f"deny {by}":
        return f"{where}: expected a deny from {by}, got {verdict}"
    return ""


def normalized(row: dict) -> dict | None:
    return adapters.adapter(row["harness"]).normalize(row["native"], row["payload"])


def judge(group: list[tuple[dict, str]], env: dict, home: Path) -> str:
    """The failures of a group of jobs whose rules read the same input: the rules run once, each job's adapter encodes."""
    row, bash = group[0]
    run_env = row_env(row, env, home, bash)
    answer = dispatched(normalized(row), run_env, row["cwd"])
    lines = (failure(row, run_row(row, run_env, lambda harness, native, *_: encoded(harness, native, answer)), bash) for row, bash in group)
    return "\n".join(line for line in lines if line)


def jobs_for(rows: list[dict], home: Path) -> list[list[tuple]]:
    """Every row in every harness, the claude-code rows also under /bin/bash, grouped by what the rules read: the
    harness-free event, the row's environment and its cwd (the adapters that agree share one run of the rules)."""
    jobs = [(row, "") for row in rows] + [(row, bash) for row in rows if row["harness"] == "claude-code" for bash in bashes(home)[1:]]
    groups: dict[str, list[tuple]] = {}
    for row, bash in jobs:
        key = json.dumps([harness_free(normalized(row), row["cwd"]), row["env"], row.get("missing"), bash, str(row["cwd"])], sort_keys=True)
        groups.setdefault(key, []).append((row, bash))
    return list(groups.values())


def pr_reviews(home: Path, places: dict[str, Path]) -> None:
    """The runs ledger `READS` judges against: an open PR review of `clean` (its directory `review`, with a head file) and
    an ended one of `source`; `spec-review`, a spec review of `clean` running beside it."""
    (places["review"] / "head" / "files").mkdir(parents=True)
    (places["review"] / "head" / "files" / "base.txt").write_text("base\n", encoding="utf-8")
    places["spec-review"] = places["review"].parent / "spec-review"
    places["spec-review"].mkdir()
    for review, mode in ((places["review"], "pr"), (places["spec-review"], "spec")):
        (review / "run.json").write_text(json.dumps({"mode": mode}) + "\n", encoding="utf-8")
    now, old = (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age)) for age in (0, 7 * 3600))
    pr = {"event": "start", "kind": "review", "mode": "pr"}
    lines = [
        {"at": now, "id": str(places["review"]), **pr, "checkout": str(places["clean"])},
        {"at": now, "id": "ended", **pr, "checkout": str(places["source"])},
        {"at": now, "id": "ended", "event": "end", "outcome": "PASS"},
        {"at": now, "id": "died", **pr, "checkout": str(places["staged"])},  # superseded by the self review below
        {"at": now, "id": "self", "event": "start", "kind": "review", "mode": "self", "target": str(places["staged"])},
        {"at": old, "id": "stale", **pr, "checkout": str(places["addable"])},
    ]  # past OPEN_HOURS
    (home / ".agent" / "state").mkdir(parents=True, exist_ok=True)
    (home / ".agent" / "state" / "runs.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")


def fixture_home() -> Path:
    """A home outside /tmp (a bare `mkdtemp` lands there on Linux), as the guards' fixtures expect."""
    base, temp, slash_tmp = None, Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()
    if temp == slash_tmp or slash_tmp in temp.parents:
        base = Path.home() / ".cache" / "el-capitan-fixtures"
        base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="hook-cases-", dir=base)).resolve()


@pytest.fixture(scope="module")
def world() -> Iterator[tuple[dict, dict[str, Path], list[dict]]]:
    """The environment, the named places and every case row, built once per worker."""
    home = fixture_home()
    tmp = home / "tmp"
    tmp.mkdir()
    (home / "gitleaks-bin").mkdir()
    (home / "gitleaks-bin" / "gitleaks").write_text(GITLEAKS, encoding="utf-8")
    (home / "gitleaks-bin" / "gitleaks").chmod(0o755)
    env = {
        **os.environ,
        **GIT_ID,
        "HOME": str(home),
        "SHELL": "/bin/zsh",
        "TMPDIR": str(tmp),
        "GIT_CEILING_DIRECTORIES": str(home.parent),
        "PATH": f"{home / 'gitleaks-bin'}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    for key in [k for k in env if k.startswith(("CREW_", "EL_CAPITAN_", "CURSOR_"))]:
        env.pop(key)
    try:
        places: dict[str, Path] = {**fixture(home), "home": home, "tmp": tmp, "tasks": home / ".agent" / "tasks"}
        made = "from crew.core.review.review_workspace import review_dir; print(review_dir('boundary-probe'))"
        review = subprocess.run([sys.executable, "-c", made], capture_output=True, text=True, env=env)
        places["review"] = Path(review.stdout.strip())
        assert review.returncode == 0 and places["review"].is_absolute(), review
        pr_reviews(home, places)
        rows = cases(places)
        for missing in {row.get("missing", ()) for row in rows if row.get("missing")}:
            path_without(home, *missing)
        bashes(home)
        places["no-jq"], places["no-shfmt"] = Path(path_without(home, "jq")), Path(path_without(home, "shfmt"))
        yield env, places, rows
    finally:
        shutil.rmtree(home, ignore_errors=True)


# A worker's rule runs wait on process spawn, not CPU: 8 threads per xdist worker measured fastest on 2026-11-30 (4 left
# the slow slice serial), and 16 slices let worksteal even the hook cases out across the workers.
XDIST_THREADS = 8
SLICES = 16


def in_parallel(check, jobs: list) -> list[str]:
    """Hook runs are subprocess-bound: threads overlap them, `XDIST_THREADS` per xdist worker, else twice the cores."""
    workers = XDIST_THREADS if os.environ.get("PYTEST_XDIST_WORKER") else max(4, (os.cpu_count() or 2) * 2)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [line for line in pool.map(check, jobs) if line]


@pytest.mark.parametrize("part", range(SLICES))
def test_hook_cases(part: int, world: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every row, in every adapter's shape: deny rows name their rule, allow rows stay silent. The rows are dealt into
    slices so xdist can spread them."""
    env, places, rows = world
    for key in os.environ.keys() - env.keys():  # normalize reads the process env (CURSOR_TRANSCRIPT_PATH): the launcher's
        monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", env["HOME"])  # what the adapters read from HOME is the fixture's, as under the launcher
    failed = in_parallel(lambda group: judge(group, env, places["home"]), jobs_for(rows, places["home"])[part::SLICES])
    assert not failed, "\n".join(failed)


GATED = {"voice", "engineering", "typescript", "kibana", "prompt-authoring", "crew-testing"}


def gate_payload(harness: str, event: str, call: object, places: dict[str, Path], session: str) -> tuple[str, dict, Path]:
    """(native, payload, cwd) for one skill-gate step in this harness's shape."""
    spec = call if isinstance(call, dict) else {}
    cwd = places[spec.get("cwd", "cwd")]
    native, payload = fixture_for(harness, event)
    if isinstance(call, str):
        return native, fill(payload, {"command": call, "cwd": str(cwd), "session": session, "output": ""}), cwd
    fields = {key: expand(value, places) if isinstance(value, str) else value for key, value in spec["fields"].items()}
    payload = {**fill(payload, {"tool": spec["tool"], "fields": fields, "cwd": str(cwd), "session": session, "command": "", "output": ""})}
    payload.update({"tool_name": spec["tool"], "tool_input": fields})
    if spec.get("agent"):
        payload.update({"agent_id": spec["agent"], "agent_type": "general-purpose"})
    return native, payload, cwd


@pytest.mark.parametrize("table", ["shell", "tools"])
def test_skill_gate_cases(table: str, world: tuple, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each sequence in a fresh session, in every harness that maps its events: the first gated call without its skill
    is denied naming exactly the skills it needs, the retry passes, and a skill loaded first is never asked for."""
    from hook_cases import SKILL_GATE, SKILL_GATE_TOOLS

    env, _, _ = world
    home = tmp / "home"
    shutil.copytree(Path(env["HOME"]) / ".agent" / "hooks", home / ".agent" / "hooks", symlinks=True)
    for name in GATED:
        (home / ".agent" / "skills" / name).mkdir(parents=True)
        (home / ".agent" / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    places = {"cwd": tmp / "repo", "kibana": tmp / "work" / "kibana"}
    for place in places.values():
        place.mkdir(parents=True)
    env = {**env, "HOME": str(home)}
    for key in os.environ.keys() - env.keys():
        monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    rows = SKILL_GATE if table == "shell" else SKILL_GATE_TOOLS
    events = {event for _, steps in rows for event, *_ in steps}
    harnesses = [h for h in adapters.IDS if all(adapters.manifest(h)["events"][event].get("native") for event in events)]
    assert harnesses, f"no harness maps {sorted(events)}"
    failed = []
    for harness in harnesses:
        for index, (label, steps) in enumerate(rows):
            session = f"{harness}-{table}-{index}"
            for step, (event, call, by, names) in enumerate(steps):
                if event == "post_tool" and isinstance(call, dict) and harness != "claude-code":
                    continue  # the Skill tool is Claude Code's
                native, payload, cwd = gate_payload(harness, event, call, places, session)
                result, errors = dispatched(adapters.adapter(harness).normalize(native, payload), env, cwd)
                said = result.get("deny", "")
                where = f"{label} step {step} [{harness}]"
                if bool(said) != bool(by) or (said and "EL_CAPITAN_GUARD_SKILL_GATE=off" not in said):
                    failed.append(f"{where}: expected {by or 'allow'}, got {said or 'allow'} {errors}")
                elif said and {name for name in GATED if f"`{name}`" in said} != names:
                    failed.append(f"{where}: the deny must name exactly {sorted(names)}: {said}")
    assert not failed, "\n".join(failed)


def test_the_rules_read_the_harness_only_to_log_it() -> None:
    """What lets `jobs_for` share one rule run across adapters: a rule script reads the harness (`HOOK_HARNESS`, the
    event's `.harness`) or the native event name only to parse or log it, so a branch on either fails here. A
    per-harness verdict rides on `deny_rules`, which the grouping key keeps."""
    reads = [
        (path.relative_to(HOOKS), line)
        for path in sorted(HOOKS.rglob("*.sh"))
        if "fixtures" not in path.parts
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.search(r"HOOK_HARNESS|HOOK_NATIVE|(?<!\w)\.(?:harness|native)\b", line)
    ]
    branching = [f"{path}: {line.strip()}" for path, line in reads if not re.search(r"\bprintf\b|\bread -r\b|\bjq -er\b", line)]
    assert reads and not branching, "\n".join(branching)


def test_every_hook_is_in_the_contract() -> None:
    """Every rule script is a contract rule, and every contract rule's script exists."""
    rules = adapters.contract(HOOKS)["rules"]
    named = {rule["run"] for rule in rules}
    present = {str(path.relative_to(HOOKS)) for path in HOOKS.rglob("*.sh") if "fixtures" not in path.parts and "lib" not in path.parts}
    assert named == present, (sorted(named - present), sorted(present - named))
    assert {Path(name).name for name in named} - {"shell.sh", *(path.name for path in FILE_HOOKS)} == set(SILENT)


def test_an_unreadable_index_skips_the_commit_scan(world: tuple) -> None:
    """A commit in a repository whose index git cannot read is not scanned: one stderr line, no denial."""
    env, places, _ = world
    native, payload = fixture_for("claude-code", "pre_shell")
    done = hook("claude-code", native, fill(payload, {"command": "git commit -m x", "cwd": str(places["corrupt"])}), env, places["corrupt"])
    assert done.returncode == 0 and "cannot read the git index" in done.stderr, done


@pytest.mark.parametrize("command, tree, words", SAYS, ids=[row[0][:40] for row in SAYS])
def test_a_scan_that_cannot_read_git_says_why(command: str, tree: str, words: tuple, world: tuple) -> None:
    """Fail closed with the cause: a git read that fails denies with git's message, a push of no local ref names it."""
    env, places, _ = world
    native, payload = fixture_for("claude-code", "pre_shell")
    done = hook("claude-code", native, fill(payload, {"command": expand(command, places), "cwd": str(places[tree])}), env, places[tree])
    assert done.returncode == 2 and "EL_CAPITAN_GUARD_CREDENTIALS" in done.stderr and all(w in done.stderr for w in words), done


@pytest.mark.parametrize(
    "snippet, remedy", [('import os\nos.system("wc -l tracked.txt")', True), ("import subprocess\nsubprocess.run(['cp','a','tracked.txt'])", False)]
)
def test_a_tracked_path_inside_a_command_string_names_the_argv_remedy(snippet: str, remedy: bool, world: tuple) -> None:
    """A tracked path found as a word of a string denies with the list-argv remedy; a whole literal keeps its message."""
    env, places, _ = world
    native, payload = fixture_for("claude-code", "pre_shell")
    command = f"python3 - <<'PY'\n{snippet}\nPY"
    done = hook("claude-code", native, fill(payload, {"command": command, "cwd": str(places["source"])}), env, places["source"])
    assert done.returncode == 2 and "EL_CAPITAN_GUARD_SOURCE_EDIT" in done.stderr and ("list argv" in done.stderr) is remedy, done


def test_a_broken_shfmt_is_too_complex(world: tuple) -> None:
    """A shfmt that prints invalid JSON makes jq fail: the command is too complex to judge, never allowed."""
    env, places, _ = world
    stub = places["home"] / "broken-shfmt"
    stub.mkdir(exist_ok=True)
    (stub / "shfmt").write_text("#!/bin/sh\ncat >/dev/null\necho '{'\n", encoding="utf-8")
    (stub / "shfmt").chmod(0o755)
    native, payload = fixture_for("cursor", "pre_shell")
    row = {
        "harness": "cursor",
        "native": native,
        "cwd": places["clean"],
        "by": "too-complex",
        "env": {},
        "payload": fill(payload, {"command": "git reset --hard", "cwd": str(places["clean"])}),
    }
    assert run_row(row, {**env, "PATH": f"{stub}{os.pathsep}{path_without(places['home'], 'shfmt')}"}) == "deny too-complex"


def test_a_deep_pipeline_is_denied_quickly(world: tuple) -> None:
    """shfmt's JSON grows with nesting depth times size (1.6 GB for this one), so a command this deep is denied unparsed."""
    env, places, _ = world
    native, payload = fixture_for("cursor", "pre_shell")
    start = time.monotonic()
    done = hook("cursor", native, fill(payload, {"command": "true | " * 3900 + "git reset --hard", "cwd": str(places["clean"])}), env, places["clean"])
    elapsed = time.monotonic() - start
    assert '"deny"' in done.stdout and elapsed < 15, f"{done.stdout[:200]} after {elapsed:.1f}s: {done.stderr[:300]}"


@pytest.mark.parametrize("event", ["pre_shell", "subagent_stop", "session_start"])
def test_cursors_copy_of_a_claude_registration_does_nothing_beside_cursors_own(event: str, world: tuple) -> None:
    """Cursor also runs the Claude-format registrations: while ~/.cursor/hooks.json registers el-capitan's hooks, that
    copy (`cursor_version` in the payload) answers nothing and changes nothing; without them it is judged, even beside
    a retired plugin's hooks file, which Cursor may not load."""
    env, places, _ = world
    native, payload = fixture_for("claude-code", event)
    values = {"command": "git reset --hard", "cwd": str(places["clean"]), "tool": "Write", "fields": {"file_path": str(places["clean"] / "x.txt")}}
    copy = {**fill(payload, values), "cursor_version": "2.1.0"}
    hooks = places["home"] / cursor.HOOKS
    hooks.parent.mkdir(parents=True, exist_ok=True)
    hooks.write_text(json.dumps(cursor.hooks(ROOT)), encoding="utf-8")
    try:
        done = hook("claude-code", native, copy, env, places["clean"])
    finally:
        hooks.unlink()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", ""), done
    if event == "pre_shell":
        plugin = places["home"] / cursor.RETIRED_PLUGIN / "hooks" / "hooks.json"
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(json.dumps(cursor.hooks(ROOT)), encoding="utf-8")
        try:
            judged = hook("claude-code", native, copy, env, places["clean"])
        finally:
            plugin.unlink()
        assert judged.returncode == 2 and "EL_CAPITAN_GUARD_DESTRUCTIVE_GIT" in judged.stderr, judged


@pytest.mark.parametrize("harness", adapters.IDS)
def test_an_unreadable_payload_is_denied_where_a_closed_rule_judges(harness: str, world: tuple) -> None:
    """An internal error (here a payload that is not JSON) answers deny for an event a closed rule serves, and allow for
    one only open rules serve, with one stderr line either way."""
    env, places, _ = world
    for event, verdict in (("pre_shell", "deny"), ("subagent_stop", "allow")):
        native, _ = fixture_for(harness, event)
        done = subprocess.run([sys.executable, "-m", "crew.harness.crew_hook", harness, native], input="{not json", capture_output=True, text=True, env=env)
        assert decode(done.returncode, done.stdout.strip(), done.stderr.strip(), loose=True)[0] == verdict, (event, done)


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_hook_call_stamps_the_heartbeat_and_a_failed_stamp_changes_nothing(harness: str, world: tuple) -> None:
    """crew-hook stamps each canonical event a call serves in the heartbeat, before its rules; a heartbeat it cannot
    write leaves the answer and stderr as they were."""
    env, places, _ = world
    native, payload = fixture_for(harness, "session_start")
    beat = places["home"] / crew_hook.HEARTBEAT
    beat.unlink(missing_ok=True)
    done = hook(harness, native, payload, env, places["home"])
    assert "session_start" in crew_hook.hooks_seen(places["home"]).get(harness, {}), (beat.read_text() if beat.exists() else "no heartbeat", done)
    beat.unlink()
    beat.mkdir()
    try:
        unwritable = hook(harness, native, payload, env, places["home"])
    finally:
        beat.rmdir()
    assert (unwritable.returncode, unwritable.stdout, unwritable.stderr) == (done.returncode, done.stdout, done.stderr), (done, unwritable)


def test_a_fresh_heartbeat_stamp_is_not_rewritten(tmp: Path) -> None:
    """A call whose events were all stamped under FRESH seconds ago leaves the heartbeat as it is; an older stamp, or an
    event not stamped yet, is rewritten."""
    beat, now = tmp / crew_hook.HEARTBEAT, time.time()
    beat.parent.mkdir(parents=True)
    fresh, stale = utc_stamp(now - crew_hook.FRESH / 2), utc_stamp(now - 2 * crew_hook.FRESH)
    beat.write_text(json.dumps({"codex": {"session_start": fresh, "pre_shell": stale}}))
    crew_hook.heartbeat(tmp, "codex", ["session_start"])
    assert crew_hook.hooks_seen(tmp)["codex"] == {"session_start": fresh, "pre_shell": stale}, "a fresh stamp: no write"
    for events in (["pre_shell"], ["session_start", "subagent_stop"]):
        crew_hook.heartbeat(tmp, "codex", events)
        seen = crew_hook.hooks_seen(tmp)["codex"]
        assert all(seen[event] not in (fresh, stale) for event in events), (events, seen)


def test_cursors_claude_format_copy_stamps_cursor(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cursor's copy of a Claude-format registration (`cursor_version` in the payload), judged while ~/.cursor/hooks.json
    registers no el-capitan hook, stamps Cursor's heartbeat, so a Cursor dispatch's capture reads as running."""
    home, since = tmp / "home", time.time() - 60
    home.mkdir()
    payload = {"hook_event_name": "SubagentStop", "cursor_version": "2.1.0", "agent_id": "s1", "agent_type": "reviewer-adversarial"}
    done = hook("claude-code", "SubagentStop", payload, {**os.environ, "HOME": str(home)}, tmp)
    assert done.returncode == 0 and set(crew_hook.hooks_seen(home)) == {"cursor"}, (done, crew_hook.hooks_seen(home))
    monkeypatch.setenv("HOME", str(home))
    assert crew_hook.capture_stalled(since, "cursor") == ""


def test_capture_stalled_names_every_registered_harness(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Capture is stalled only with no subagent_stop stamped since the time asked; its note then names the subagent_stop
    status of every registered harness, verified ones too. For a known dispatching harness only its own stamps count,
    and the note says why it is silent, never that it is verified: no hooks registered, never ran (with what makes it
    run them), or not since the dispatch."""
    home, stamped = tmp / "home", 1_800_000_000
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    register_hooks(home, {"claude-code": ".claude/settings.json", "codex": ".codex/hooks.json"})
    (home / crew_hook.HEARTBEAT).parent.mkdir(parents=True)
    (home / crew_hook.HEARTBEAT).write_text(json.dumps({"claude-code": {"subagent_stop": utc_stamp(stamped)}}))
    specs = {harness: adapters.manifest(harness) for harness in adapters.IDS}
    specs["claude-code"]["tested"], specs["codex"]["tested"] = {"version": "1.0", "on": "2026-01-01"}, {"version": None}
    monkeypatch.setattr(adapters, "manifest", specs.__getitem__)
    monkeypatch.setenv("HOME", str(home))
    assert crew_hook.capture_stalled(stamped - 300) == "", "a subagent_stop 300 s after the time asked: capture runs"
    note = crew_hook.capture_stalled(stamped + 300)  # the only subagent_stop is 300 s before the time asked
    assert "codex: subagent_stop is unverified" in note and "claude-code: subagent_stop verified live" in note, note
    assert crew_hook.capture_stalled(stamped - 300, "claude-code") == ""
    silent = {harness: crew_hook.capture_stalled(stamped - 300, harness) for harness in ("codex", "cursor")}
    assert silent["codex"] == f"codex: its subagent_stop has never run; {specs['codex']['hooks_silent_until']}", silent
    assert silent["cursor"].startswith("cursor: no el-capitan hooks are registered") and "re-run install.sh" in silent["cursor"], silent
    late = crew_hook.capture_stalled(stamped + 300, "claude-code")
    assert late == "claude-code: its subagent_stop has not run since the dispatch" and "verified" not in late, late


@pytest.mark.parametrize(
    "label, script, fail, timeout, version, verdict",
    [
        ("a missing closed rule", None, "closed", 5, 1, "deny"),
        ("a closed rule that crashes", "exit 3", "closed", 5, 1, "deny"),
        ("a closed rule that times out", "sleep 3", "closed", 0.3, 1, "deny"),
        ("an open rule that crashes", "exit 3", "open", 5, 1, "allow"),
        ("rules of another version than crew-hook", "exit 0", "closed", 5, 99, "deny"),
    ],
)
def test_a_closed_rule_that_cannot_judge_denies(label: str, script: str | None, fail: str, timeout: float, version: int, verdict: str, tmp: Path) -> None:
    """A `fail: closed` rule that is missing, fails or times out denies the call, and so do rules stamped with another
    version (re-run install.sh); an open rule that fails is skipped."""
    home = tmp / "home"
    (home / ".agent" / "hooks").mkdir(parents=True)
    rule = {"name": "probe-rule", "event": "pre_shell", "run": "probe-rule.sh", "fail": fail, "timeout": timeout}
    (home / ".agent" / "hooks" / "contract.json").write_text(json.dumps({"version": version, "rules": [rule]}), encoding="utf-8")
    if script:
        (home / ".agent" / "hooks" / "probe-rule.sh").write_text(script + "\n", encoding="utf-8")
    native, payload = fixture_for("cursor", "pre_shell")
    done = hook("cursor", native, fill(payload, {"command": "ls", "cwd": str(tmp)}), {**os.environ, "HOME": str(home)}, tmp)
    said = decode(done.returncode, done.stdout.strip(), done.stderr.strip(), loose=True)
    assert said[0] == verdict and (verdict == "allow" or "crew doctor" in said[1] or "re-run install.sh" in said[1]), (label, done)


def unreadable(job: tuple[Path, str, str], env: dict, places: dict[str, str]) -> str:
    """A rule that cannot read its event or lacks `jq` reports one line and gets out of the way."""
    script, label, stdin = job
    blocking = script in GUARDS + FILE_HOOKS
    run_env = {**env, "PATH": places[label.replace(" ", "-")]} if label in ("no jq", "no shfmt") else env
    done = subprocess.run(["bash", str(script)], input=stdin, capture_output=True, text=True, env=run_env, cwd=places["nogit"], timeout=120)
    lines = len(done.stderr.strip().splitlines())
    expected = 0 if label == "empty input" else 1  # no input is an empty event: nothing to judge, nothing to say
    ok = done.returncode == 0 and (lines == expected and done.stdout.strip() == "" if blocking else lines <= 1)
    if label == "no shfmt":  # a rule that needs shfmt says so in one line; one that does not judges as usual
        ok = done.returncode == 0 and lines <= 1 and "not found" not in done.stderr
    return "" if ok else f"{script.name} {label}: exit {done.returncode} stdout={done.stdout[:200]!r} stderr={done.stderr[:300]!r}"


def test_every_rule_survives_bad_input(world: tuple) -> None:
    env, places, _ = world
    probe = json.dumps({"event": "pre_shell", "harness": "cursor", "input": {"command": "git reset --hard", "file_path": "/outside/file"}})
    scripts = [HOOKS / rule["run"] for rule in adapters.contract(HOOKS)["rules"]]
    inputs = (("malformed JSON", "{not json"), ("empty input", ""), ("no jq", probe), ("no shfmt", probe))
    failed = in_parallel(lambda job: unreadable(job, env, {k: str(v) for k, v in places.items()}), [(s, label, i) for s in scripts for label, i in inputs])
    assert not failed, "\n".join(failed)
