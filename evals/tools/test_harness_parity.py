#!/usr/bin/env python3
"""Every adapter gives every harness-free hook rule the same verdicts, and renders what its manifest declares.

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

Render goldens: each contract rule is registered once per native event its manifest maps, with its fail mode and a
timeout that covers it; each always-on rule is delivered; each agent's access class is mapped; every capability has a
value or a declared fallback; the installed files equal `render()` after `harness_install apply`.
"""
from __future__ import annotations

import hashlib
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
from hook_cases import (
    AGENT_MESSAGES,
    ALLOW,
    BUILT_METRICS,
    DENY,
    ENV,
    FILES,
    MESSAGES,
    MISSING,
    NOTIFY,
    PAYLOADS,
    READS,
    SAYS,
    SECRET,
    SILENT,
    STATUS_SPEC,
    TESTS_SPEC,
)
from task_fixture import record_status, register_hooks, spec_doc

from crew.core.task.ls_report import RESUME_GUARD
from crew.core.task.task_progress import append_metric
from crew.harness import adapters, claude_code, codex, crew_hook, cursor, harness_install, install_blocks
from crew.lib.files import utc_stamp

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "hooks"
FIXTURES = ROOT / "evals" / "fixtures" / "harness"
FILE_HOOKS = [HOOKS / "check-task-spec-owner.sh", HOOKS / "check-worker-ownership.sh", HOOKS / "pr-review-reads.sh", HOOKS / "builder-resume.sh"]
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


def fixture_for(harness: str, event: str) -> tuple[str, dict]:
    """(native event, fixture payload) of the harness for a canonical event, from its manifest and fixture files."""
    mapped = adapters.manifest(harness)["events"][event]
    native = adapters.natives(mapped)[0]
    matcher = mapped.get("matcher", "")
    names = [f"{native}-{tool}.json" for tool in matcher.split("|") if tool] + [f"{native}.json"]
    path = next(FIXTURES / harness / name for name in names if (FIXTURES / harness / name).is_file())
    return native, json.loads(path.read_text(encoding="utf-8"))


def fill(payload: object, values: dict) -> object:
    """The payload with each `"{name}"` value replaced by `values[name]`, whatever its type, and `{name}` in a string."""
    if isinstance(payload, dict):
        return {key: fill(value, values) for key, value in payload.items()}
    if isinstance(payload, list):
        return [fill(value, values) for value in payload]
    if isinstance(payload, str) and payload.startswith("{") and payload.endswith("}") and payload[1:-1] in values:
        return values[payload[1:-1]]
    return payload


def shell_harnesses() -> list[str]:
    return [harness for harness in adapters.IDS if adapters.manifest(harness)["events"]["pre_shell"].get("native")]


def write_harnesses() -> list[str]:
    return [harness for harness in adapters.IDS if adapters.manifest(harness)["events"]["pre_write"].get("native")]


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


def fixture(home: Path) -> dict[str, Path]:
    names = ("clean", "locked", "stale", "detached", "large", "addable", "staged", "bigleak", "loose", "corrupt", "ctrlleak", "sidepush")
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
    trees["nested"] = repository(home / "nested", {"sub/a.txt": "a\n"})
    trees["nested-sub"] = trees["nested"] / "sub"
    (trees["nested"] / "notes.txt").write_text("plain notes\n", encoding="utf-8")
    (trees["nested"] / "leak.txt").write_text(SECRET + "\n", encoding="utf-8")
    for name, age in (("locked", 60), ("stale", 7 * 3600)):
        (trees[name] / ".crew-worker.lock").write_text(f"task=T-1\nstarted={int(time.time()) - age}\n")
    trees["nogit"] = home / "nogit"
    trees["nogit"].mkdir()
    task_records(home)
    (home / ".agent" / "hooks").symlink_to(HOOKS)
    trees["broken-home"] = home / "broken-home"
    (trees["broken-home"] / ".agent" / "tasks" / "GGG-broken" / "PROGRESS.md").mkdir(parents=True)
    (trees["broken-home"] / ".agent" / "hooks").symlink_to(HOOKS)
    trees["no-tasks-home"] = home / "no-tasks-home"
    (trees["no-tasks-home"] / ".agent").mkdir(parents=True)
    (trees["no-tasks-home"] / ".agent" / "hooks").symlink_to(HOOKS)
    return trees


def task_records(home: Path) -> None:
    """The fixture's `~/.agent/tasks`: the specs the file rows judge and the PROGRESS.md the message rows judge."""
    tasks = home / ".agent" / "tasks"
    for name, slug in (("AAA-other", "align-agent-tool-frontmatter"), ("CCC-fresh", "cut-duplicated-is-it-normal-work-in-discovery-and-")):
        (tasks / name).mkdir(parents=True)
        (tasks / name / ".task-id").write_text(json.dumps({"slug": slug}), encoding="utf-8")
    (tasks / "AAA-other" / "SPEC.md").write_text("# Spec: Align agent tool frontmatter\n", encoding="utf-8")
    (tasks / "BBB-new").mkdir()
    (tasks / "DDD-status").mkdir()
    (tasks / "DDD-status" / ".task-id").write_text(json.dumps({"slug": "status-guard"}), encoding="utf-8")
    (tasks / "DDD-status" / "SPEC.md").write_text(STATUS_SPEC, encoding="utf-8")
    (tasks / "EEE-tests").mkdir()
    (tasks / "EEE-tests" / ".task-id").write_text(json.dumps({"slug": "tests-guard"}), encoding="utf-8")
    (tasks / "EEE-tests" / "SPEC.md").write_text(TESTS_SPEC, encoding="utf-8")
    session = {"schema_version": 1, "task": "EEE-tests", "harness": "claude-code", "agent_id": "worker-allow", "session": "s", "started": int(time.time())}
    (tasks / "EEE-tests" / "worker-session.json").write_text(json.dumps(session) + "\n", encoding="utf-8")
    (tasks / "GGG-stale").mkdir()
    (tasks / "GGG-stale" / ".task-id").write_text(json.dumps({"slug": "stale"}), encoding="utf-8")
    (tasks / "GGG-stale" / "SPEC.md").write_text(TESTS_SPEC, encoding="utf-8")
    stale_session = {**session, "task": "GGG-stale", "agent_id": "stale-worker", "started": int(time.time()) - 21601}
    (tasks / "GGG-stale" / "worker-session.json").write_text(json.dumps(stale_session) + "\n", encoding="utf-8")
    (home / "linked-task").symlink_to(tasks / "DDD-status")
    (tasks / "FFF-built").mkdir()
    for payload in BUILT_METRICS:
        append_metric(tasks / "FFF-built", payload)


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
    return subprocess.run([sys.executable, "-m", "crew.harness.crew_hook", harness, native], input=json.dumps(payload), capture_output=True,
                          text=True, env=env, cwd=str(cwd), timeout=120)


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
    return json.dumps({**{key: value for key, value in event.items() if key not in ("harness", "native")}, "cwd": event["cwd"] or str(cwd)},
                      sort_keys=True)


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
            rows.append({"label": f"{kind} {command[:70]!r} in {tree}", "harness": harness, "native": native, "cwd": places[tree], "env": env,
                         "payload": fill(payload, {"command": filled, "cwd": str(places[tree]), "session": "s"}), "by": expected(by, harness),
                         "command": filled})
    return rows


def file_rows(places: dict[str, Path]) -> list[dict]:
    """Each file row in each harness's `pre_write` shape, for a tool its registration's matcher serves; the tool is the
    row's `tool_name`, else the one whose fields the row carries."""
    rows = []
    for fields, tree, by in FILES:
        filled = {key: expand(value, places) if isinstance(value, str) else value for key, value in fields.items()}
        agent_type, agent_id = filled.pop("agent_type", ""), filled.pop("agent_id", "")
        tool = filled.pop("tool_name", None) or ("MultiEdit" if "edits" in filled else "Edit" if "old_string" in filled else "Write")
        for harness in write_harnesses():
            native, payload = fixture_for(harness, "pre_write")
            if "pre_write" not in adapters.events_for(adapters.manifest(harness), native, tool):
                continue  # the harness never sends this tool to the file guard
            added = {"agent_type": agent_type, "agent_id": agent_id} if agent_type else {}
            rows.append({"label": f"file {fields}", "harness": harness, "native": native, "cwd": places[tree], "env": {},
                         "payload": {**fill(payload, {"tool": tool, "fields": filled, "cwd": str(places[tree]), "session": "s"}), **added},
                         "by": expected(by, harness)})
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
            rows.append({"label": label, "harness": harness, "native": native, "cwd": places[tree], "env": {},
                         "payload": payload, "by": by})
    return rows


def message_rows(places: dict[str, Path]) -> list[dict]:
    """Each message row in each harness's `pre_agent_message` shape, from the main session, with the row's HOME."""
    rows = []
    for to, home, by, warns in AGENT_MESSAGES:
        for harness in [h for h in adapters.IDS if adapters.manifest(h)["events"]["pre_agent_message"].get("native")]:
            native, payload = fixture_for(harness, "pre_agent_message")
            fields = {"to": to, "message": "Fix the review findings."}
            rows.append({"label": f"message to {to} with {home}", "harness": harness, "native": native, "cwd": places["nogit"],
                         "env": {"HOME": str(places[home])}, "payload": fill(payload, {"fields": fields, "cwd": str(places["nogit"]), "session": "s"}),
                         "by": by, "warns": warns, "loose": bool(warns)})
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
        rows += [{"label": f"allow payload {label}", "harness": "cursor" if payload["hook_event_name"][:1].islower() else "claude-code",
                  "native": payload["hook_event_name"], "payload": payload, "cwd": places["nogit"], "by": None, "env": {}} for payload in payloads]
    return rows + file_rows(places) + read_rows(places) + message_rows(places)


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
    lines = [{"at": now, "id": str(places["review"]), **pr, "checkout": str(places["clean"])},
             {"at": now, "id": "ended", **pr, "checkout": str(places["source"])},
             {"at": now, "id": "ended", "event": "end", "outcome": "PASS"},
             {"at": now, "id": "died", **pr, "checkout": str(places["staged"])},  # superseded by the self review below
             {"at": now, "id": "self", "event": "start", "kind": "review", "mode": "self", "target": str(places["staged"])},
             {"at": old, "id": "stale", **pr, "checkout": str(places["addable"])}]  # past OPEN_HOURS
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
    env = {**os.environ, **GIT_ID, "HOME": str(home), "SHELL": "/bin/zsh", "TMPDIR": str(tmp), "GIT_CEILING_DIRECTORIES": str(home.parent),
           "PATH": f"{home / 'gitleaks-bin'}{os.pathsep}{os.environ.get('PATH', '')}"}
    for key in [k for k in env if k.startswith(("CREW_", "EL_CAPITAN_", "CURSOR_"))]:
        env.pop(key)
    try:
        places: dict[str, Path] = {**fixture(home), "home": home, "tmp": tmp, "tasks": home / ".agent" / "tasks"}
        made = "from crew.core.review.review_workspace import review_dir; print(review_dir(None, 'boundary-probe'))"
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


def test_the_rules_read_the_harness_only_to_log_it() -> None:
    """What lets `jobs_for` share one rule run across adapters: a rule script reads the harness (`HOOK_HARNESS`, the
    event's `.harness`) or the native event name only to parse or log it, so a branch on either fails here. A
    per-harness verdict rides on `deny_rules`, which the grouping key keeps."""
    reads = [(path.relative_to(HOOKS), line) for path in sorted(HOOKS.rglob("*.sh")) if "fixtures" not in path.parts
             for line in path.read_text(encoding="utf-8").splitlines() if re.search(r"HOOK_HARNESS|HOOK_NATIVE|(?<!\w)\.(?:harness|native)\b", line)]
    branching = [f"{path}: {line.strip()}" for path, line in reads if not re.search(r"\bprintf\b|\bread -r\b|\bjq -er\b", line)]
    assert reads and not branching, "\n".join(branching)


def test_every_hook_is_in_the_contract() -> None:
    """Every rule script is a contract rule, and every contract rule's script exists; the rule `crew report` counts
    denials of (`ls_report.RESUME_GUARD`) is the resume guard's contract name and its script's HOOK_NAME."""
    rules = adapters.contract(HOOKS)["rules"]
    named = {rule["run"] for rule in rules}
    present = {str(path.relative_to(HOOKS)) for path in HOOKS.rglob("*.sh") if "fixtures" not in path.parts and "lib" not in path.parts}
    assert named == present, (sorted(named - present), sorted(present - named))
    assert {Path(name).name for name in named} - {"shell.sh", *(path.name for path in FILE_HOOKS)} == set(SILENT)
    resume = next(rule["run"] for rule in rules if rule["name"] == RESUME_GUARD)
    assert f"HOOK_NAME={RESUME_GUARD}\n" in (HOOKS / resume).read_text(encoding="utf-8"), resume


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
    "snippet, remedy",
    [("import os\nos.system(\"wc -l tracked.txt\")", True), ("import subprocess\nsubprocess.run(['cp','a','tracked.txt'])", False)],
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
    row = {"harness": "cursor", "native": native, "cwd": places["clean"], "by": "too-complex", "env": {},
           "payload": fill(payload, {"command": "git reset --hard", "cwd": str(places["clean"])})}
    assert run_row(row, {**env, "PATH": f"{stub}{os.pathsep}{path_without(places['home'], 'shfmt')}"}) == "deny too-complex"


def test_a_deep_pipeline_is_denied_quickly(world: tuple) -> None:
    """shfmt's JSON grows with nesting depth times size (1.6 GB for this one), so a command this deep is never parsed."""
    env, places, _ = world
    native, payload = fixture_for("cursor", "pre_shell")
    start = time.monotonic()
    done = hook("cursor", native, fill(payload, {"command": "true | " * 3900 + "git reset --hard", "cwd": str(places["clean"])}), env, places["clean"])
    elapsed = time.monotonic() - start
    assert '"deny"' in done.stdout and elapsed < 15, f"{done.stdout[:200]} after {elapsed:.1f}s: {done.stderr[:300]}"


@pytest.mark.parametrize("label, extra, ago, calls", NOTIFY, ids=[row[0] for row in NOTIFY])
def test_idle_notification_is_quiet(label: str, extra: dict, ago: int | None, calls: int, world: tuple) -> None:
    """A banner only, never an app activation; none in a background job, with the off switch, or twice per session in 10 minutes."""
    env, places, _ = world
    home = places["home"] / "notify" / label.replace(" ", "-")
    stub = home / "bin"
    stub.mkdir(parents=True)
    (home / ".agent").mkdir()
    (home / ".agent" / "hooks").symlink_to(HOOKS)
    log = home / "osascript.log"
    (stub / "osascript").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\n", encoding="utf-8")
    (stub / "osascript").chmod(0o755)
    stamp = home / ".agent" / "memory" / ".sessions" / (hashlib.sha256(b"s1").hexdigest()[:24] + ".notified")
    if ago is not None:
        stamp.parent.mkdir(parents=True)
        stamp.write_text(f"{int(time.time()) - ago}\n", encoding="utf-8")
    run_env = {k: v for k, v in env.items() if k not in ("CLAUDE_JOB_DIR", "CREW_MEMORY_DIR", "EL_CAPITAN_NOTIFY")}
    run_env.update(extra, HOME=str(home), PATH=f"{stub}{os.pathsep}{env['PATH']}")
    native, payload = fixture_for("claude-code", "idle")
    done = hook("claude-code", native, fill(payload, {"session": "s1", "cwd": str(places["clean"])}), run_env, places["clean"])
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    assert (done.returncode, done.stdout, done.stderr) == (0, "", ""), done
    assert len(lines) == calls and not any("activate" in line for line in lines), lines


@pytest.mark.parametrize("event", ["pre_shell", "pre_write", "post_shell", "subagent_stop", "stop", "session_start"])
def test_cursors_copy_of_a_claude_registration_does_nothing_beside_cursors_own(event: str, world: tuple) -> None:
    """Cursor also runs the Claude-format registrations: while ~/.cursor/hooks.json registers el-capitan's hooks, that
    copy (`cursor_version` in the payload) answers nothing and changes nothing; without them it is judged, even beside
    a retired plugin's hooks file, which Cursor may not load."""
    env, places, _ = world
    native, payload = fixture_for("claude-code", event)
    spec = str(places["tasks"] / "DDD-status" / "SPEC.md")
    values = {"command": "git reset --hard", "cwd": str(places["clean"]), "tool": "Write", "fields": {"file_path": spec}}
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
    for event, verdict in (("pre_shell", "deny"), ("stop", "allow")):
        native, _ = fixture_for(harness, event)
        done = subprocess.run([sys.executable, "-m", "crew.harness.crew_hook", harness, native], input="{not json", capture_output=True, text=True, env=env)
        assert decode(done.returncode, done.stdout.strip(), done.stderr.strip(), loose=True)[0] == verdict, (event, done)


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_hook_call_stamps_the_heartbeat_and_a_failed_stamp_changes_nothing(harness: str, world: tuple) -> None:
    """crew-hook stamps each canonical event a call serves in the heartbeat, before its rules; a heartbeat it cannot
    write leaves the answer and stderr as they were."""
    env, places, _ = world
    native, payload = fixture_for(harness, "stop")
    beat = places["home"] / crew_hook.HEARTBEAT
    beat.unlink(missing_ok=True)
    done = hook(harness, native, payload, env, places["home"])
    assert "stop" in crew_hook.hooks_seen(places["home"]).get(harness, {}), (beat.read_text() if beat.exists() else "no heartbeat", done)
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
    beat.write_text(json.dumps({"codex": {"stop": fresh, "pre_shell": stale}}))
    crew_hook.heartbeat(tmp, "codex", ["stop"])
    assert crew_hook.hooks_seen(tmp)["codex"] == {"stop": fresh, "pre_shell": stale}, "a fresh stamp: no write"
    for events in (["pre_shell"], ["stop", "subagent_stop"]):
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


@pytest.mark.parametrize("label, script, fail, timeout, version, verdict", [
    ("a missing closed rule", None, "closed", 5, 1, "deny"),
    ("a closed rule that crashes", "exit 3", "closed", 5, 1, "deny"),
    ("a closed rule that times out", "sleep 3", "closed", 0.3, 1, "deny"),
    ("an open rule that crashes", "exit 3", "open", 5, 1, "allow"),
    ("rules of another version than crew-hook", "exit 0", "closed", 5, 99, "deny"),
])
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


# Render goldens.
CAPABILITIES = ("always_on", "rules", "agents", "skills", "skills_preload", "max_turns", "mcp", "model", "progress")


@pytest.mark.parametrize("harness", adapters.IDS)
def test_every_capability_has_a_value_or_a_fallback(harness: str) -> None:
    spec = adapters.manifest(harness)  # raises unless `tested` records the last live run (or null)
    events = adapters.contract(HOOKS)["events"]
    missing = [event for event in events if not (spec["events"].get(event, {}).get("native") or spec["events"].get(event, {}).get("fallback"))]
    missing += [name for name in CAPABILITIES if not (spec.get(name, {}).get("value") or spec.get(name, {}).get("fallback"))]
    missing += [f"access.{kind}" for kind in adapters.ACCESS if not spec.get("access", {}).get(kind)]
    missing += [] if "*" in spec["deny"]["modes"] and spec["deny"].get("why") else ["deny"]
    assert not missing, missing


@pytest.mark.parametrize("tested", [None, {"version": None}, {"version": "1.0", "command": ["x"]}])
def test_a_manifest_without_a_well_formed_tested_does_not_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tested: dict | None) -> None:
    (tmp_path / "h.json").write_text(json.dumps({"id": "h"} if tested is None else {"id": "h", "tested": tested}))
    monkeypatch.setattr(adapters, "HERE", tmp_path)
    with pytest.raises(ValueError, match="tested"):
        adapters.manifest("h")


def registered(harness: str, home: Path) -> list[dict]:
    """The registrations each harness's rendered config holds: (event, matcher, command, fail closed, timeout)."""
    rendered = adapters.adapter(harness).render(ROOT, home)
    if harness == "claude-code":
        hooks = json.loads(rendered[".claude/settings.json"][1])["hooks"]
    elif harness == "codex":
        hooks = json.loads(rendered[".codex/hooks.json"][1])["hooks"]
    else:
        hooks = {event: [{"matcher": e.get("matcher"), "hooks": [e]} for e in entries]
                 for event, entries in json.loads(cursor.render(ROOT, home)[cursor.HOOKS][1])["hooks"].items()}
    return [{"event": event, "matcher": entry.get("matcher"), "command": hook["command"], "closed": hook.get("failClosed") is True, "timeout": hook["timeout"]}
            for event, entries in hooks.items() for entry in entries for hook in entry["hooks"]]


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_rule_is_registered_once_with_its_fail_mode_and_timeout(harness: str, tmp: Path) -> None:
    """Each contract rule's canonical event is served by one registration per native event its manifest maps, which
    runs `crew-hook.py <harness> <event>`, fails closed in Cursor exactly when a rule it serves does, and allows the
    rule's timeout; no other registration exists."""
    spec, rules = adapters.manifest(harness), adapters.contract(HOOKS)["rules"]
    found = registered(harness, tmp)
    own = "cursor" if harness == "cursor-cli" else harness  # the CLI reads the cursor adapter's hooks file
    natives = {native for event in spec["events"].values() for native in adapters.natives(event)}
    assert sorted(entry["event"] for entry in found) == sorted(natives), found
    for entry in found:
        assert entry["command"] == f'{adapters.ENTRY} {own} {entry["event"]}', entry
        served = [rule for rule in rules for event, mapped in spec["events"].items() if rule["event"] == event and entry["event"] in adapters.natives(mapped)]
        assert served and entry["timeout"] >= max(rule["timeout"] for rule in served), entry
        assert entry["closed"] == (own == "cursor" and any(rule["fail"] == "closed" for rule in served)), entry


@pytest.mark.parametrize("harness", adapters.IDS)
def test_each_rendered_path_is_one_its_manifest_declares(harness: str, tmp: Path) -> None:
    declared = adapters.manifest(harness)["paths"]
    stray = [rel for rel in adapters.adapter(harness).render(ROOT, tmp) if not rel.startswith(tuple(declared))]
    assert not stray, stray


def test_the_cursor_cli_shares_the_cursor_adapters_files(tmp: Path) -> None:
    """The CLI reads ~/.cursor/hooks.json: its manifest maps the same native events, and its own render is the deny
    tokens."""
    assert adapters.manifest("cursor-cli")["events"] == adapters.manifest("cursor")["events"]
    assert list(adapters.adapter("cursor-cli").render(ROOT, tmp)) == [".cursor/cli-config.json"]


def test_each_always_on_rule_is_delivered(tmp: Path) -> None:
    """Claude Code imports each always-on rule from a file its adapter renders; Cursor's session start carries the
    copy install writes (test_a_cursor_session_starts_with_the_always_on_rules); Codex declares its fallback."""
    on = adapters.always_on(ROOT)
    blocks = install_blocks.global_rule_imports(ROOT)
    rendered = claude_code.render(ROOT, tmp)
    assert on and all(f"@~/.claude/el-capitan/{stem}.md" in blocks and f".claude/el-capitan/{stem}.md" in rendered for stem in on), on
    assert adapters.manifest("codex")["always_on"].get("fallback")


@pytest.fixture(scope="module")
def active_task() -> Iterator[tuple[Path, Path, Path]]:
    """(home, checkout, task): a task with a saved handoff for the checkout's repo and branch, and the installed
    commands the session-start rules call. Each case writes the task's status; its branch is never asked GitHub for a PR."""
    home = fixture_home()
    (home / ".agent" / "bin").mkdir(parents=True)
    for name in ("crew-task.py", "crew-tool.py", "crew-ls.py"):
        (home / ".agent" / "bin" / name).symlink_to(Path(sys.executable).with_name(name))
    (home / ".agent" / "hooks").symlink_to(HOOKS)
    task = home / ".agent" / "tasks" / "EEE-active"
    task.mkdir(parents=True)
    (task / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")
    remote = "https://github.com/acme/widgets.git"
    (task / ".task-id").write_text(json.dumps({"slug": "active-work", "branch": "feat/x", "repo_remote_url": remote}), encoding="utf-8")
    (home / ".agent" / ".pr-lookup.json").write_text(json.dumps({"tasks": {task.name: time.time()}}), encoding="utf-8")
    checkout = repository(home / "checkout", {})
    git(checkout, "remote", "add", "origin", remote)
    git(checkout, "switch", "-q", "-c", "feat/x")
    try:
        yield home, checkout, task
    finally:
        shutil.rmtree(home, ignore_errors=True)


def session_line(state: str, step: str) -> str:
    return f"Active task: **active-work** ({state}).{f' Next: {step}.' if step else ''}"


# (status, task box, review verdict, setup: "" | "detached" | "pr" | "reconcile fails", a line the answer holds, a text
# it never holds)
SESSION_CASES = {
    "drafting": ("DRAFTING", " ", "", "", session_line("DRAFTING", "approve the spec (Gate 1), or `crew review spec`"), "unknown"),
    "approved": ("APPROVED", " ", "", "", session_line("APPROVED", "`crew implement`"), "unknown"),
    "implementing": ("IMPLEMENTING", " ", "", "", session_line("IMPLEMENTING", "`crew implement`"), "unknown"),
    "unreviewed": ("IMPLEMENTING", "x", "", "", session_line("IMPLEMENTING", "`crew review`"), "unknown"),
    "blocked": ("IMPLEMENTING", " ", "BLOCK", "", session_line("IMPLEMENTING", "`crew review address`"), "unknown"),
    "ready": ("IMPLEMENTING", "x", "PASS", "", session_line("IMPLEMENTING", "`crew open pr`"), "unknown"),
    "pr open": ("IMPLEMENTING", "x", "PASS", "pr", session_line("IMPLEMENTING", "none: the build is done; the draft PR is open"), "unknown"),
    "done": ("DONE", "x", "PASS", "pr", session_line("DONE", "none: the build is done; the draft PR is open"), "unknown"),
    "on-hold": ("ON-HOLD (auto-hold: no activity 20d; was APPROVED)", " ", "", "",
                session_line("ON-HOLD (was APPROVED)", "set `status:` back to its `was` value"), "unknown"),
    "reconcile fails": ("APPROVED", " ", "", "reconcile fails", session_line("APPROVED", "") + "\n", "Next:"),
    "no status": ("", " ", "", "", "", "Active task:"),
    "task-context error": ("APPROVED", " ", "", "detached", "spec-status: active task unknown (unresolved [resolve]: ", "Active task:"),
}


@pytest.mark.parametrize("case", SESSION_CASES)
def test_session_start_names_the_active_task(case: str, active_task: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    """Every adapter's session-start answer carries the active task, its state and next step from `next-steps.json`,
    and the saved handoff; an empty status prints no task line, a failed reconcile prints no next step, and a failed
    task resolution is named with its remedy, not silent. The rules run in process, once per distinct harness-free
    event the adapters normalise the case's payload to, and each adapter encodes the answer to its own event."""
    home, checkout, task = active_task
    status, box, verdict, setup, holds, never = SESSION_CASES[case]
    (task / "SPEC.md").write_text(spec_doc("Spec: Active", status or None, f"## Tasks\n- [{box}] T1: a\n"), encoding="utf-8")
    (task / "PROGRESS.md").unlink(missing_ok=True)
    record_status(task, status)
    if setup == "pr":
        with (task / "PROGRESS.md").open("a", encoding="utf-8") as progress:
            progress.write("PR: https://github.com/acme/widgets/pull/7\n")
    (task / "REVIEW.md").unlink(missing_ok=True)
    if verdict:
        (task / "REVIEW.md").write_text(f"Verdict: {verdict}\n", encoding="utf-8")
    git(checkout, "checkout", "-q", "--detach" if setup == "detached" else "feat/x")
    tool = home / ".agent" / "bin" / "crew-task.py"
    real = Path(sys.executable).with_name("crew-task.py")
    if setup == "reconcile fails":
        tool.unlink()
        tool.write_text(f'#!/bin/sh\n[ "$1" = reconcile ] && {{ echo "error: boom" >&2; exit 1; }}\nexec "{real}" "$@"\n', encoding="utf-8")
        tool.chmod(0o755)
    env = {**os.environ, **GIT_ID, "HOME": str(home)}
    for key in [k for k in env if k.startswith(("CREW_", "EL_CAPITAN_", "CURSOR_"))]:
        env.pop(key)
    for key in os.environ.keys() - env.keys():
        monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))  # the adapters read the always-on rules they deliver from HOME
    monkeypatch.chdir(checkout)
    answers: dict[str, tuple[dict, list[str]]] = {}
    events = {}
    try:
        for harness in adapters.IDS:
            native, payload = fixture_for(harness, "session_start")
            event = adapters.adapter(harness).normalize(native, fill(payload, {"session": "s1", "cwd": str(checkout)}))
            key = harness_free(event, checkout)
            if key not in answers:
                answers[key] = dispatched(event, env, checkout)
            events[harness] = (native, key)
    finally:
        if setup == "reconcile fails":
            tool.unlink()
            tool.symlink_to(real)
    for harness, (native, key) in events.items():
        done = encoded(harness, native, answers[key])
        context = json.loads(done.stdout).get("additional_context", "") if harness.startswith("cursor") else done.stdout
        assert holds in context and never not in context, done
        if holds.startswith("Active task:"):
            assert "Handoff saved — run `crew handoff resume`." in context, done
        if "active task unknown" in holds:
            assert "; run `crew doctor` from a terminal" in context, done


def test_access_classes_are_mapped(tmp: Path) -> None:
    """Every agent has an access class and is an agent in every harness (Codex with its class's sandbox); the
    orchestrators are skills, so no Task offers them."""
    kinds = {agent.stem: adapters.access(agent) for agent in adapters.agents(ROOT)}
    assert set(kinds.values()) == set(adapters.ACCESS), kinds
    rendered, claude, cursors = codex.render(ROOT, tmp), claude_code.render(ROOT, tmp), cursor.render(ROOT, tmp)
    sandbox = adapters.manifest("codex")["sandbox"]
    for name, kind in kinds.items():
        toml = rendered.get(f".codex/agents/{name}.toml")
        assert f".claude/agents/{name}.md" in claude and f"{cursor.AGENTS}/{name}.md" in cursors and toml, (name, kind)
        assert f'sandbox_mode = "{sandbox[kind]}"' in toml[1], (name, kind)
    # The skills and references install once, to the neutral home; each harness links its folders from there.
    shared = adapters.shared(ROOT)
    assert shared[f"{adapters.SKILLS}/crew-review"][1] == str(ROOT / "skills" / "crew-review")
    assert shared[adapters.REFERENCES][1] == str(ROOT / "agents" / "references")
    neutral = str(tmp / adapters.SKILLS / "crew-review")
    assert claude[".claude/skills/crew-review"][1] == neutral and rendered[".agents/skills/crew-review"][1] == neutral
    assert cursors[f"{cursor.SKILLS}/crew-review/SKILL.md"][1] == f"{neutral}/SKILL.md"
    assert claude[".claude/agents/references"][1] == cursors[f"{cursor.AGENTS}/references"][1] == str(tmp / adapters.REFERENCES)
    assert 'prefix_rule(pattern = ["git", "reset", "--hard"], decision = "forbidden")' in rendered[".codex/rules/el-capitan.rules"][1]


def test_reviewers_critics_and_the_probe_run_on_the_session_model() -> None:
    """`model: inherit` on each persona, critic and the probe (Cursor's and Claude Code's frontmatter take it);
    explorers and the layer map keep the harness default."""
    from crew.lib.markdown import frontmatter

    for agent in adapters.agents(ROOT):
        judges = agent.stem.startswith(("reviewer-", "specwriter-")) and not agent.stem.endswith(("explorer", "layers"))
        assert ((frontmatter(agent.read_text(encoding="utf-8"))[0] or {}).get("model") == "inherit") == judges, agent.stem


@pytest.mark.parametrize("harness", adapters.IDS)
def test_every_mapped_event_has_a_fixture_that_normalises(harness: str) -> None:
    """Each native event the manifest maps has a fixture, and the adapter normalises it into the events it serves."""
    spec = adapters.manifest(harness)
    for event, mapped in spec["events"].items():
        if not mapped.get("native"):
            continue
        native, payload = fixture_for(harness, event)
        values = {"command": "ls", "cwd": "/", "tool": "Write", "fields": {}, "session": "s"}
        normal = adapters.adapter(harness).normalize(native, fill(payload, values))
        assert normal and event in normal["events"] and normal["harness"] == harness, (event, normal)


def test_doctor_compares_the_installed_files_with_render(tmp: Path) -> None:
    """After `apply`, `diff` finds nothing; one rendered file edited by hand is named."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    harness_install.apply(ROOT, home)
    assert harness_install.diff(ROOT, home) == ([], [])
    (home / cursor.HOOKS).write_text("{}", encoding="utf-8")
    assert harness_install.diff(ROOT, home) == ([f"~/{cursor.HOOKS} does not register el-capitan's hooks as rendered"], [])


def test_a_second_install_leaves_the_codex_hooks_file_unwritten(tmp: Path) -> None:
    """A second `apply` with nothing changed leaves ~/.codex/hooks.json byte for byte, unwritten: a rewrite would ask the
    owner to review Codex's hooks in `/hooks` again."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    harness_install.apply(ROOT, home)
    codex_hooks = home / ".codex" / "hooks.json"
    before, earlier = codex_hooks.read_bytes(), codex_hooks.stat().st_mtime_ns - 10**9
    os.utime(codex_hooks, ns=(earlier, earlier))  # an unchanged mtime then means no write at all
    harness_install.apply(ROOT, home)
    assert (codex_hooks.read_bytes(), codex_hooks.stat().st_mtime_ns) == (before, earlier)


@pytest.mark.parametrize("harness", [claude_code.ID, cursor.ID, codex.ID])
def test_each_harness_registers_the_crew_servers_with_its_id(harness: str, tmp: Path) -> None:
    """Each adapter's rendered crew servers carry its harness id (`HARNESS_ENV`), which a dispatch records on `.expect`."""
    value = next(value for kind, value in adapters.adapter(harness).render(ROOT, tmp).values() if kind == "servers")
    servers = json.loads(value)
    assert {servers[name]["env"][adapters.HARNESS_ENV] for name in adapters.CREW_SERVERS} == {harness}, servers


@pytest.mark.parametrize(
    ("mine", "linked"),
    [({"version": 1, "hooks": {"stop": [{"command": "bash mine.sh"}]}}, False), ({"version": 1, "hooks": {}}, True), ({"version": 1, "hooks": {}}, False)],
)
def test_cursor_hooks_merge_beside_the_users_and_retire_the_plugin(mine: dict, linked: bool, tmp: Path) -> None:
    """Install adds el-capitan's hooks to the user's ~/.cursor/hooks.json (a dotfiles link written through), keeping
    their own entries, removes the plugin an earlier install recorded and the agent links into it; a second install
    changes nothing; uninstall leaves the user's file as it was, even with no entries, and a link stays a link."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks, agent = home / cursor.HOOKS, home / cursor.AGENTS / "reviewer-adversarial.md"
    hooks.parent.mkdir(parents=True)
    source = tmp / "dotfiles" / "hooks.json" if linked else hooks
    source.parent.mkdir(exist_ok=True)
    source.write_text(json.dumps(mine, indent=2) + "\n", encoding="utf-8")
    if linked:
        hooks.symlink_to(source)
    old = home / cursor.RETIRED_PLUGIN / "agents" / agent.name
    old.parent.mkdir(parents=True)
    old.write_text("old", encoding="utf-8")
    agent.parent.mkdir(parents=True)
    agent.symlink_to(old)
    (home / ".agent" / "install-manifest.json").write_text(json.dumps({"version": 1, "rendered": [f"{cursor.RETIRED_PLUGIN}/agents/{agent.name}"]}))
    harness_install.apply(ROOT, home)
    data = json.loads(hooks.read_text(encoding="utf-8"))
    assert all(hook in data["hooks"]["stop"] for hook in mine["hooks"].get("stop", [])) and cursor.our_hooks(hooks) == cursor.hooks(ROOT)["hooks"]
    assert not (home / cursor.RETIRED_PLUGIN).parent.exists() and agent.is_file() and not agent.is_symlink()
    before = hooks.read_text(encoding="utf-8")
    harness_install.apply(ROOT, home)
    assert hooks.read_text(encoding="utf-8") == before and harness_install.diff(ROOT, home) == ([], [])
    created = json.loads((home / ".agent" / "install-manifest.json").read_text())["cursor_hooks"]["created"]
    assert cursor.merge_hooks(hooks, cursor.hooks(ROOT), remove=True, created=created)
    assert json.loads(hooks.read_text(encoding="utf-8")) == mine and hooks.is_symlink() == linked


@pytest.mark.parametrize("earlier", [False, True], ids=["no file", "an earlier install's, unrecorded"])
def test_a_cursor_hooks_file_install_created_goes_at_uninstall(earlier: bool, tmp: Path) -> None:
    """A ~/.cursor/hooks.json install created, or one holding only el-capitan's hooks with no record (an upgrade), is
    recorded as created and removed by uninstall."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks = home / cursor.HOOKS
    if earlier:
        hooks.parent.mkdir(parents=True)
        hooks.write_text(json.dumps(cursor.hooks(ROOT)), encoding="utf-8")
    harness_install.apply(ROOT, home)
    created = json.loads((home / ".agent" / "install-manifest.json").read_text())["cursor_hooks"]["created"]
    assert created and cursor.merge_hooks(hooks, cursor.hooks(ROOT), remove=True, created=created) and not hooks.exists()


@pytest.mark.parametrize("text", ["not json", "[]", '{"hooks": []}', '{"version": 1, "hooks": {"stop": "mine"}}'])
def test_an_unusable_cursor_hooks_file_is_left_with_a_warning(text: str, tmp: Path) -> None:
    """A ~/.cursor/hooks.json install cannot merge into is left byte for byte, with one warning naming what still
    guards Cursor, and the retired plugin goes all the same; the rest installs and is recorded."""
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    hooks, plugin = home / cursor.HOOKS, home / cursor.RETIRED_PLUGIN / ".cursor-plugin" / "plugin.json"
    plugin.parent.mkdir(parents=True)
    plugin.write_text('{"name": "el-capitan"}', encoding="utf-8")
    hooks.write_text(text, encoding="utf-8")
    lines = harness_install.apply(ROOT, home)
    warnings = [line for line in lines if "WARNING: ~/.cursor/hooks.json" in line]
    assert hooks.read_text(encoding="utf-8") == text and len(warnings) == 1 and "no el-capitan hook runs in Cursor" in warnings[0], lines
    assert not plugin.exists()
    assert f"{cursor.AGENTS}/reviewer-adversarial.md" in json.loads((home / ".agent" / "install-manifest.json").read_text())["rendered"]


@pytest.mark.parametrize(("settings", "guarded"), [
    ({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f"{adapters.ENTRY} stop"}]}]}}, True),
    ({"permissions": {"allow": [f"Bash(~/.agent/bin/{adapters.LAUNCHER}:*)"]}, "hooks": {}}, False),
], ids=["registered", "mentioned"])
def test_cursor_is_still_guarded_only_by_a_registered_claude_hook(settings: dict, guarded: bool, tmp: Path) -> None:
    (tmp / ".claude").mkdir()
    (tmp / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    assert ("Cursor runs only its copy" in harness_install.still_guarding(tmp)) is guarded


@pytest.mark.parametrize(
    ("command", "harness", "expected"),
    [
        ('"$HOME/.agent/bin/crew-hook.py" cursor stop', "", True),
        ("${HOME}/.agent/bin/crew-hook.py cursor stop", "", True),
        ("/Users/me/.agent/bin/crew-hook.py cursor stop", "cursor", True),
        ("'/Users/my home/.agent/bin/crew-hook.py' codex Stop", "codex", True),
        ('"$HOME/.agent/bin/crew-hook.py" cursor stop', "codex", False),
        ("bash ~/myhooks/crew-hook.py.sh", "", False),
        ("bash mine.sh", "", False),
    ],
)
def test_an_entry_is_el_capitans_by_its_launcher_however_spelled(command: str, harness: str, expected: bool) -> None:
    """An entry is el-capitan's (for the harness named) when its first word is the launcher, however quoted or spelled;
    another script is not."""
    assert adapters.ours(command, harness) == expected


def test_a_cursor_session_starts_with_the_always_on_rules(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cursor reads no user-level rules file: install copies the always-on rules' bodies to ALWAYS_ON, and the
    sessionStart answer carries them ahead of the rules' context; no other event carries them."""
    monkeypatch.setenv("HOME", str(tmp))
    (tmp / adapters.ALWAYS_ON).parent.mkdir(parents=True)
    (tmp / adapters.ALWAYS_ON).write_text(adapters.shared(ROOT)[adapters.ALWAYS_ON][1], encoding="utf-8")
    context = json.loads(cursor.encode("sessionStart", {"context": "memory"})[0])["additional_context"]
    for stem in adapters.always_on(ROOT):
        heading = next(line for line in (ROOT / "rules" / f"{stem}.mdc").read_text(encoding="utf-8").splitlines() if line.startswith("# "))
        assert f"<!-- {stem}.mdc -->\n{heading}" in context, stem
    assert context.endswith("memory")
    assert json.loads(cursor.encode("stop", {"context": "memory"})[0]) == {}


# The fixture add-on: one always-on rule, one skill of its own, and a `voice` that replaces the core one.
ADDONS = ROOT / "evals" / "tools" / "fixtures" / "addons"
DEMO = ADDONS / "demo"
DEMO_ENTRIES = {
    ".claude/el-capitan/demo.md",
    *(f"{directory}/demo-skill" for directory in (adapters.SKILLS, ".claude/skills", ".agents/skills")),
    f"{cursor.SKILLS}/demo-skill/SKILL.md",
}


def addon_home(tmp: Path) -> Path:
    home = tmp / "home"
    (home / ".agent").mkdir(parents=True)
    return home


def test_an_addon_renders_only_when_enabled_and_replaces_a_same_named_core_entry(tmp: Path) -> None:
    """With no add-on enabled nothing of the fixture renders; with `demo` its rule and skill render once each, its rule
    is always on, and its `voice` replaces the core one wherever a skill is linked or preloaded."""
    home = addon_home(tmp)
    plain = harness_install.entries(ROOT, home, addons_root=ADDONS)
    assert not DEMO_ENTRIES & set(plain) and plain[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "skills" / "voice")
    found = harness_install.entries(ROOT, home, extra=["demo"], addons_root=ADDONS)
    assert set(found) - set(plain) == DEMO_ENTRIES
    assert found[f"{adapters.SKILLS}/voice"][1] == str(DEMO / "skills" / "voice")
    assert found[".claude/el-capitan/demo.md"][1] == str(DEMO / "rules" / "demo.mdc")
    assert "<!-- demo.mdc -->\n# Demo add-on rule" in found[adapters.ALWAYS_ON][1]
    assert "@~/.claude/el-capitan/demo.md" in install_blocks.global_rule_imports(ROOT, [DEMO])
    assert "The demo add-on voice body." in found[f"{cursor.AGENTS}/crew-pr-resolver.md"][1]


def test_an_enabled_addon_stays_through_install_refresh_and_doctor_and_goes_at_uninstall(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`--addon demo` in a dry run lists its entries and writes nothing; installed, the manifest records it, so a later
    plain install, the refresh and doctor keep and check it like core; uninstall removes its entries."""
    from crew.harness import uninstall
    from crew.lib.files import Writes

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, Writes(dry=True), extra=["demo"], addons_root=ADDONS)
    assert f"link {home / adapters.SKILLS / 'demo-skill'} -> {DEMO / 'skills' / 'demo-skill'}" in capsys.readouterr().out
    assert not (home / adapters.SKILLS).exists()
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=ADDONS)
    harness_install.apply(ROOT, home, addons_root=ADDONS)  # a later install without the flag
    manifest = harness_install.load(home)
    assert manifest["addons"] == ["demo"] and set(manifest["rendered"]) >= DEMO_ENTRIES
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    assert harness_install.refresh(home, addons_root=ADDONS) == (0, [])
    assert harness_install.diff(ROOT, home, addons_root=ADDONS) == ([], [])
    uninstall.remove_rendered(ROOT, home, manifest, {str(ROOT)}, [], "removed", dry_run=False)
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)


def test_install_refuses_a_nameless_addon_flag_and_an_addon_replacing_the_hard_constraints(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A trailing `--addon` is a usage error (exit 2) that records nothing; an add-on holding `rules/personal.mdc` is
    refused by name, since it would replace core's precedence and hard constraints; not enabled, it is a warning."""
    home = addon_home(tmp)
    assert harness_install.main(["apply", str(home), str(ROOT), "--addon"]) == 2
    assert install_blocks.main(["upsert", str(home), str(ROOT), "--addon", ""]) == 2
    assert "usage:" in capsys.readouterr().err and not (home / harness_install.MANIFEST).exists()
    evil = tmp / "addons" / "evil" / "rules"
    evil.mkdir(parents=True)
    (evil / "personal.mdc").write_text("---\ndescription: \"Mine\"\nalwaysApply: true\n---\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rules/personal.mdc"):
        harness_install.entries(ROOT, home, ["evil"], tmp / "addons")
    harness_install.save(home, {"version": 1, "rendered": [".claude/skills/stale"]})
    warnings = harness_install.diff(ROOT, home, tmp / "addons")[1]
    assert len(warnings) == 1 and "`evil` add-on" in warnings[0] and "rules/personal.mdc" in warnings[0], warnings


OWNER_WORDS = re.compile(r"Elastic|Kibana|nightshift|Carlos|crew evals|crew e2e|crew idp")
# What a render with the owner add-on adds to the baseline recorded on `main` before the move: the role paragraph's
# own rule and the Kibana section of the typescript skill as its own skill.
OWNER_ADDED = {
    ".claude/el-capitan/owner.md",
    *(f"{directory}/kibana" for directory in (adapters.SKILLS, ".claude/skills", ".agents/skills")),
    f"{cursor.SKILLS}/kibana/SKILL.md",
}
OWNER_ROUTES = {"`crew evals`", "`crew e2e` [PR\\|status\\|setup]", "`crew idp`"}  # routed by description now


def rendered_prose(found: dict[str, tuple[str, str]]) -> dict[str, str]:
    """The text of every rendered rule, skill, agent and review contract, by its file: a file entry's own text, a link
    into the checkout read at its target (each file of a linked folder)."""
    prose = re.compile(r"^(\.agent/(skills|references|always-on\.md)|\.claude/(el-capitan|agents)|\.cursor/agents|\.codex/agents)")
    texts: dict[str, str] = {}
    for rel, (kind, value) in found.items():
        if not prose.match(rel):
            continue
        if kind == "file":
            texts[rel] = value
        elif kind == "link" and value.startswith(str(ROOT)):
            target = Path(value)
            for path in sorted(target.rglob("*")) if target.is_dir() else [target]:
                if path.is_file():
                    texts[str(path.relative_to(ROOT))] = path.read_text(encoding="utf-8")
    return texts


def test_a_default_render_names_no_owner_and_an_owner_addon_render_matches_the_baseline(tmp: Path) -> None:
    """With no add-on, no rendered rule, skill, agent or routing row names the owner, his employer or his commands, and
    `voice` is core's neutral one. With `--addon owner`, the rendered entries are the baseline recorded on `main`
    before the move plus OWNER_ADDED, `voice` is the add-on's, and the routing table lost only OWNER_ROUTES."""
    from crew.scripts.maintenance.lint_capabilities import command_rows

    home = addon_home(tmp)
    plain = harness_install.entries(ROOT, home)
    hits = {name: found.group(0) for name, text in rendered_prose(plain).items() if (found := OWNER_WORDS.search(text))}
    rows = [row for standalone in (False, True) for row in command_rows(ROOT, standalone)[0]]
    assert not hits and not [row for row in rows if OWNER_WORDS.search(" ".join(row))], (hits, rows)
    assert plain[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "skills" / "voice")
    baseline = json.loads((ROOT / "evals" / "tools" / "fixtures" / "owner-addon-baseline.json").read_text(encoding="utf-8"))
    owner = harness_install.entries(ROOT, home, extra=["owner"])
    assert set(owner) == set(baseline["entries"]) | OWNER_ADDED, set(owner) ^ set(baseline["entries"])
    assert owner[f"{adapters.SKILLS}/voice"][1] == str(ROOT / "addons" / "owner" / "skills" / "voice")
    assert adapters.always_on(ROOT, adapters.addon_dirs(ROOT, ["owner"])) == [*baseline["always_on"], "owner"]
    assert [row[0] for row in rows] == [row for row in baseline["help"] if row not in OWNER_ROUTES]


def test_personal_rule_keeps_every_heading_other_files_cite() -> None:
    """Each `personal.mdc "<section>"` a rule, skill, agent or tool quotes, and each part other files cite by
    description (the precedence, the hard constraints, the edit-tool and GitHub-read rules), is a bold label or heading
    in it."""
    cited = {"Precedence:", "Hard constraints", "Edit with the edit tool", "GitHub reads"}
    for folder in ("rules", "skills", "agents", "src"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in (".md", ".mdc", ".py", ".json"):
                quoted = re.findall(r'personal\.mdc`? "([^"]+)"', path.read_text(encoding="utf-8", errors="replace"))
                cited |= {" ".join(name.split()) for name in quoted}
    text = (ROOT / "rules" / "personal.mdc").read_text(encoding="utf-8")
    assert cited and not [name for name in cited if f"**{name}**" not in text and f"# {name}" not in text], cited


def test_a_manifest_recording_a_disabled_addons_entries_warns_and_only_install_removes_them(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An install from before add-ons recorded entries that now come only from an add-on it does not enable: doctor and
    refresh print one warning naming the add-on and the install flag, in place of a line per entry, and remove nothing;
    install, dry or not, prints the warning first, then names the add-on on each entry it removes."""
    from crew.lib.files import Writes

    home = addon_home(tmp)
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=ADDONS)
    manifest = harness_install.load(home)
    del manifest["addons"]
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    problems, warnings = harness_install.diff(ROOT, home, addons_root=ADDONS)
    assert len(warnings) == 1 and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert "`demo` add-on" in warnings[0] and "a plain ./install.sh removes these entries" in warnings[0]
    assert "run ./install.sh --addon demo only if you use that add-on" in warnings[0]
    assert harness_install.refresh(home, addons_root=ADDONS)[1] == warnings
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)
    because = "the demo add-on is not enabled (./install.sh --addon demo keeps it)"
    for fs, verb in ((Writes(dry=True), "would remove"), (Writes(), "removed")):
        lines = harness_install.apply(ROOT, home, fs, addons_root=ADDONS)
        named = [line for line in lines if line.endswith(because)]
        assert lines[0] == f"  WARNING: {warnings[0]}" and len(named) == len(DEMO_ENTRIES), lines
        assert all(line.startswith(f"  {verb} ~/") for line in named) and not [line for line in lines if "no adapter renders it" in line], lines
    capsys.readouterr()
    assert not any(os.path.lexists(home / rel) for rel in DEMO_ENTRIES)


def test_an_enabled_addon_whose_directory_is_missing_warns_and_keeps_its_entries(tmp: Path) -> None:
    """The manifest enables an add-on the checkout no longer holds: install, refresh and doctor each give one warning
    naming its directory, in place of a line per entry, and install removes none of its entries."""
    addons = tmp / "addons"
    shutil.copytree(DEMO, addons / "demo")
    home = addon_home(tmp)
    harness_install.apply(ROOT, home, extra=["demo"], addons_root=addons)
    manifest = harness_install.load(home)
    manifest["venv"] = {"checkout": str(ROOT)}
    harness_install.save(home, manifest)
    shutil.rmtree(addons / "demo")
    said = f"add-on demo is enabled but {addons / 'demo'} is missing"
    problems, warnings = harness_install.diff(ROOT, home, addons_root=addons)
    assert warnings == [said] and not [line for line in problems if "no adapter renders it" in line], (problems, warnings)
    assert harness_install.refresh(home, addons_root=addons)[1] == [said]
    lines = harness_install.apply(ROOT, home, addons_root=addons)
    assert f"  WARNING: {said}" in lines and not [line for line in lines if "removed" in line], lines
    assert all(os.path.lexists(home / rel) for rel in DEMO_ENTRIES) and set(harness_install.load(home)["rendered"]) >= DEMO_ENTRIES


def test_doctor_and_the_diff_command_warn_on_a_pre_addon_install_without_failing(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A manifest from before add-ons, recording the owner add-on's entries: doctor gives one WARN naming the add-on as
    the maintainer's and no FAIL, and `diff` prints the warning and exits 0."""
    from crew.scripts.maintenance.doctor_checks import check_harness_files

    home = addon_home(tmp)
    harness_install.apply(ROOT, home)
    manifest = harness_install.load(home)
    owner_only = set(harness_install.entries(ROOT, home, ["owner"])) - set(harness_install.entries(ROOT, home))
    manifest["rendered"] = sorted({*manifest["rendered"], *owner_only})  # what an install before the move recorded
    harness_install.save(home, manifest)
    lines = check_harness_files(home, ROOT)
    assert [line.level for line in lines] == ["ok", "WARN"], lines
    assert "`owner` add-on (the maintainer's own)" in lines[1].text, lines
    capsys.readouterr()
    assert harness_install.main(["diff", str(home), str(ROOT)]) == 0
    assert capsys.readouterr().out.startswith("warning: the install manifest records entries of the `owner` add-on")
