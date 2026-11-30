"""`crew-tool.py`: every agent verb answers in the one envelope, its errors included; the guard rules the core
functions run (worker tree, credentials), driven both directly and through the CLI; no verb offers an owner-only
move."""
from __future__ import annotations

import ast
import inspect
import json
import os
import re
import subprocess
import sys
import time
import typing
from enum import StrEnum
from pathlib import Path

import pytest
from cli_runner import run as cli

from crew.core.review.review_vocabulary import Label, Mode
from crew.lib.cli import Code, ToolError
from crew.tools.crew_tool import READ, VERBS, function

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"

# One invocation per verb that the verb itself refuses (not argparse), run with HOME and the cwd a bare temp dir.
REFUSED = {
    "task-context": ["--task-dir", "{tmp}/none"],
    "task-list": [],
    "repo-facts": [],
    "pr-read": ["--kind", "issue"],
    "mem-recall": ["--root", "{tmp}"],
    "guidance": ["--paths", "x.md"],
    "review-prepare": ["--mode", "changes", "--root", "{tmp}"],
    "task-transition": ["--move", "approve", "--task-dir", "{tmp}/none"],
    "task-log": ["--task-dir", "{tmp}/none", "--step", "a → b"],
    "task-prepare": ["--stage", "implement", "--task-dir", "{tmp}/none", "--root", "{tmp}"],
    "task-lock": ["--action", "write", "--tree", "{tmp}/none", "--task", "t"],
    "task-ship": ["--title", "t", "--body-file", "{tmp}/body", "--base", "main", "--repo", "o/r", "--task-dir", "{tmp}/none"],
    "review-dispatch": ["--review-dir", "{tmp}/none", "--questions", "{{}}"],
    "review-finish": ["--review-dir", "{tmp}/none"],
    "review-record-outcome": ["--review-dir", "{tmp}/none", "--fingerprint", "f", "--persona", "p", "--label", "nit", "--outcome", "fixed", "--reason", "r"],
    "mem-write": ["--type", "bogus", "--scope", "s", "--title", "t", "--body", "b"],
    "task-stats": ["--root", "{tmp}"],
    "review-outcomes": ["--review-dir", "{tmp}/none"],
    "review-rounds": ["--root", "{tmp}", "--repo", "o/r", "--pr", "1"],
    "next-step": ["--root", "{tmp}", "--task-dir", "{tmp}/none"],
    "task-verify": ["--repo", "{tmp}/none"],
    "task-report": ["--task-dir", "{tmp}/none", "--action", "check"],
    "task-worktree": ["--branch", "b", "--root", "{tmp}"],
    "spec-agents": ["--task-dir", "{tmp}/none", "--action", "dispatch"],
    "review-comments": ["--review-dir", "{tmp}/none"],
    "pr-thread": ["--action", "reply", "--repo", "nope", "--pr", "1", "--thread-id", "T"],
    "review-close": ["--root", "{tmp}", "--repo", "o/r", "--pr", "1", "--title", "t", "--review-dir", "{tmp}/none"],
    "mem-journal": ["--title", "t", "--body", "b"],
    "mem-inbox": ["--action", "import", "--root", "{tmp}"],
    "mem-cite": ["--root", "{tmp}", "--ids", "x", "--outcome", "used"],
    "mem-consolidate": ["--root", "{tmp}"],
    "mem-rescope": ["--id", "x", "--scope", "repo"],
}


def tool(tmp: Path, *args: str, cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    return cli(TOOL, *args, env={"HOME": str(tmp), "CREW_TASK_DIR": None, "CREW_WORKER_TASK": None, **(env or {})}, cwd=cwd or tmp)


def test_every_verb_has_an_error_case_and_no_read_verb_writes() -> None:
    assert set(REFUSED) == set(VERBS)
    writes = ("prepare", "transition", "log", "lock", "ship", "dispatch", "finish", "record", "write")
    assert not [verb for verb in READ if any(word in verb.split("-") for word in writes)]


@pytest.mark.parametrize("verb", sorted(VERBS))
def test_error_paths(verb: str, tmp: Path) -> None:
    usage = tool(tmp, verb, "--bogus")
    assert usage.returncode == 2 and len(usage.stderr.strip().splitlines()) == 1 and usage.stderr.startswith("error usage"), usage.stderr
    refused = tool(tmp, verb, "--json", *[arg.format(tmp=tmp) for arg in REFUSED[verb]])
    envelope = json.loads(refused.stdout)
    assert refused.returncode in (1, 2, 3) and envelope["v"] == 1 and envelope["ok"] is False, refused
    assert set(envelope["error"]) == {"code", "step", "message", "hint"} and envelope["error"]["message"], envelope
    assert envelope["error"]["code"] in typing.get_args(Code), envelope


@pytest.mark.parametrize(("verb", "flag", "closed"), [("review-record-outcome", "--label", Label), ("review-prepare", "--mode", Mode)])
def test_a_closed_set_parameter_offers_its_choices(verb: str, flag: str, closed: type[StrEnum], tmp: Path) -> None:
    """A StrEnum parameter is a CLI choice: `--help` lists its values and a bad value names them."""
    assert all(value in tool(tmp, verb, "--help").stdout for value in closed), verb
    bad = tool(tmp, verb, flag, "bogus")
    offered = re.search(r"choose from ([^)]*)\)", bad.stderr)  # argparse quotes each choice on newer Pythons, not on 3.12
    assert bad.returncode == 2 and offered, bad.stderr
    assert {choice.strip("'") for choice in offered[1].split(", ")} == {str(value) for value in closed}, bad.stderr


def enum_get_args(sources: list[str]) -> list[str]:
    """Each `get_args(X)` or `get_args(module.X)` whose `X` is an Enum class defined in `sources`: it answers `()`, so
    the set reads empty. A parameter's runtime type is not static: `described` is pinned by its signature test instead."""
    trees = [ast.parse(source) for source in sources]
    enums = {node.name for tree in trees for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
             and any(getattr(base, "id", getattr(base, "attr", "")).endswith("Enum") for base in node.bases)}
    return [ast.unparse(node) for tree in trees for node in ast.walk(tree) if isinstance(node, ast.Call)
            and getattr(node.func, "id", getattr(node.func, "attr", "")) == "get_args"
            and node.args and getattr(node.args[0], "id", getattr(node.args[0], "attr", "")) in enums]


def test_no_get_args_reads_an_enum() -> None:
    seeded = ("from enum import StrEnum\nfrom typing import get_args\n\nclass Size(StrEnum):\n    S = 's'\n\n"
              "SIZES = set(get_args(Size))\nALSO = get_args(sizes.Size)\n")
    assert sorted(enum_get_args([seeded])) == ["get_args(Size)", "get_args(sizes.Size)"]
    tree = ROOT / "src" / "crew"
    assert enum_get_args([path.read_text(encoding="utf-8") for path in tree.rglob("*.py")]) == []


def test_an_enum_parameter_signs_its_members() -> None:
    """Adding a member to a closed-set parameter changes the verb's signature, so a stale MCP server is refused."""
    from crew.tools.crew_tool import signature

    def verb_over(*values: str) -> typing.Callable[..., object]:
        def verb(size: str) -> None: ...
        verb.__annotations__ = {"size": StrEnum("Size", {value.upper(): value for value in values}), "return": None}
        return verb

    assert signature(verb_over("s")) != signature(verb_over("s", "m"))


def test_only_print_based_commands_answer_in_captured_lines() -> None:
    """`Ran` wraps a command function that prints; every other verb returns its own record, so this set only shrinks."""
    captured = {verb for verb in VERBS if typing.get_type_hints(function(verb))["return"].__name__ == "Ran"}
    assert captured <= {"mem-journal", "mem-cite"}, captured


def test_a_verb_reads_the_root_it_is_given_not_the_cwd(tmp: Path) -> None:
    """The MCP server's cwd is not the agent's checkout: each read verb called from checkout one with `root` two
    answers for two (its repository, branch, guidance and tasks)."""
    two = tmp / "two"
    for name in ("one", "two"):
        subprocess.run(["git", "init", "-q", "-b", f"b-{name}", str(tmp / name)], check=True)
        subprocess.run(["git", "-C", str(tmp / name), "remote", "add", "origin", f"https://example.invalid/o/{name}.git"], check=True)
        (tmp / name / "AGENTS.md").write_text(f"# {name} rules\n")
        task = tmp / ".agent" / "tasks" / name
        task.mkdir(parents=True)
        (task / "SPEC.md").write_text(f"---\nstatus: APPROVED\n---\n\n# Spec: {name}\n")
        (task / ".task-id").write_text(json.dumps({"repo_remote_url": f"https://example.invalid/o/{name}.git", "branch": f"b-{name}", "slug": name}))

    def read(verb: str, *args: str) -> dict:
        return json.loads(tool(tmp, verb, "--json", "--root", str(two), *args, cwd=tmp / "one").stdout)["data"]

    assert read("task-stats", "--repo", "here")["scope"] == "repo o/two"
    assert [item["slug"] for item in read("task-list", "--repo", "here")["items"]] == ["two"]
    assert Path(read("repo-facts", "--field", "root")["root"]) == two.resolve()
    assert list(read("guidance", "--paths", "AGENTS.md")["files"].values()) == ["# two rules"]
    found = read("task-context")
    assert (found["slug"], found["branch"]) == ("two", "b-two"), found


def test_a_record_line_names_every_number(tmp: Path) -> None:
    """The text form of a record prints each count with its name: `task-list`'s idle days, `review-outcomes`' tallies."""
    repo = tmp / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://example.invalid/o/repo.git"], check=True)
    task = tmp / ".agent" / "tasks" / "T"
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Spec: t\n\n## Tasks\n- [ ] T1: a\n")
    (task / ".task-id").write_text(json.dumps({"repo_remote_url": "https://example.invalid/o/repo.git", "branch": "main", "slug": "t"}))
    listed = tool(tmp, "task-list", "--root", str(repo), "--repo", "here").stdout
    review = tmp / "reviews" / "r1"
    review.mkdir(parents=True)
    (review / "consolidation.json").write_text(json.dumps({"findings": []}))
    for fingerprint, outcome in (("f1", "fixed"), ("f2", "fixed"), ("f3", "rejected")):
        recorded = ["--fingerprint", fingerprint, "--persona", "adversarial", "--label", "nit", "--outcome", outcome, "--reason", "r"]
        assert tool(tmp, "review-record-outcome", "--review-dir", str(review), *recorded).returncode == 0
    outcomes = tool(tmp, "review-outcomes", "--review-dir", str(review)).stdout
    assert "fixed=2 rejected=1" in outcomes and "idle_days=" in listed and "criteria=0/1" in listed, (outcomes, listed)
    bare = [line for line in (listed + outcomes).splitlines() if re.search(r"(^|\s)\d+(/\d+)?(\s|$)", line)]
    assert not bare, f"an unexplained numeric field: {bare}"


@pytest.mark.parametrize("verb", sorted(VERBS))
def test_every_verb_is_shaped_for_an_mcp_server(verb: str) -> None:
    """Typed parameters, a one-line description, a typed return, no `*args` or `**kwargs`: registrable unchanged."""
    found = function(verb)
    hints = typing.get_type_hints(found)
    parameters = inspect.signature(found).parameters.values()
    assert (found.__doc__ or "").strip().splitlines()[0] and "return" in hints, verb
    assert all(p.kind is p.POSITIONAL_OR_KEYWORD and p.name in hints for p in parameters), verb


def test_task_context_subsets_and_cuts_each_artifact_at_its_identity_edge(tmp: Path) -> None:
    """The cached task and its artifacts; a review keeps its tail (the footer persist appends), a spec its head; a
    branch override resolves fresh, and no matching task is `state: none` with an empty `task_dir`."""
    task = tmp / "task"
    task.mkdir()
    (task / ".task-id").write_text(json.dumps({"repo_remote_url": "git@example.invalid:o/demo.git", "branch": "demo", "slug": "demo"}))
    (task / "SPEC.md").write_text("---\nstatus: APPROVED\n---\n\n# Spec: demo\n\n" + "body line\n" * 40)
    (task / "REVIEW.md").write_text("# Review\n\n" + "finding text here\n" * 60 + "Verdict: WARN\nReviewed at: abcdef1\n")
    cached = {"CREW_TASK_DIR": str(task)}
    data = json.loads(tool(tmp, "task-context", "--json", "--artifacts", "spec,review", "--max-chars", "200", env=cached).stdout)["data"]
    assert (data["state"], data["task_dir"], data["status"], sorted(data["artifacts"])) == ("ok", str(task), "APPROVED", ["review", "spec"]), data
    assert data["artifacts"]["review"].startswith("(TRUNCATED: last 200") and "Reviewed at: abcdef1" in data["artifacts"]["review"]
    assert data["artifacts"]["spec"].startswith("(TRUNCATED: first 200") and "# Spec: demo" in data["artifacts"]["spec"]
    shown = tool(tmp, "task-context", "--artifacts", "review", "--max-chars", "200", env=cached).stdout
    assert "## review" in shown and "TRUNCATED" in shown and "## spec" not in shown, shown
    nowhere = ["--remote", "https://example.invalid/none.git", "--branch", "none"]
    assert json.loads(tool(tmp, "task-context", "--json", *nowhere, env=cached).stdout)["data"]["state"] == "none"
    empty = tool(tmp, "task-context", "--field", "task_dir", *nowhere)
    assert (empty.returncode, empty.stdout) == (0, "\n"), empty


def test_task_context_report_is_the_newest_report_named_by_its_file(tmp: Path) -> None:
    """A batch gate reads the report just saved: the newer of `REPORT.md` and a part report, under the file it read."""
    task = tmp / "task"
    task.mkdir()
    (task / ".task-id").write_text(json.dumps({"branch": "demo", "slug": "demo"}))
    (task / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Spec: demo\n")
    (task / "REPORT.md").write_text("merged\n")
    (task / "REPORT.part-T1-T6.md").write_text("batch T1-T6\n")
    for older, newer, text in (("REPORT.md", "REPORT.part-T1-T6.md", "batch T1-T6"), ("REPORT.part-T1-T6.md", "REPORT.md", "merged")):
        os.utime(task / older, (1, 1))
        os.utime(task / newer, (2, 2))
        read = json.loads(tool(tmp, "task-context", "--json", "--artifacts", "report", env={"CREW_TASK_DIR": str(task)}).stdout)["data"]["artifacts"]
        assert read["report"] == f"(from {newer})\n{text}\n", read


def test_task_context_criteria_are_the_leftovers_crew_open_pr_walks(tmp: Path) -> None:
    """Unchecked criteria citing no open task id (none, a finished one, or one that is not a task), read outside code
    fences; only those of a phase naming the task's branch (each of its branches, in its heading or its `**Phase**`
    task group), else only those under no phase heading, said so; cut under the marker."""
    task = tmp / "task"
    task.mkdir()
    (task / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Spec: demo\n\n## Acceptance criteria\n- [ ] the follow-ups hold\n"
                                  "### Phase 1: core (`feat/core`)\n- [ ] T1 cites a finished task\n- [ ] T2 cites an open task\n"
                                  "- [ ] T9 cites no task\n- [ ] a fenced heading:\n```\n## Tasks\n```\n- [ ] after the fence\n  continued\n- [x] done\n"
                                  "### Phase 2: views (`feat/views`)\n- [ ] the views render\n"
                                  "### Phase 3b: live checks (owner note)\n- [ ] everything works live\n\n"
                                  "## Tasks\n- [x] T1: one.\n- [ ] T2: two.\n\n**Phase 3b** (PRs `fix/live`, then `feat/everywhere`)\n")
    under_core = ["- [ ] T1 cites a finished task", "- [ ] T9 cites no task", "- [ ] a fenced heading:", "- [ ] after the fence\n  continued"]
    unnamed = ["(no `### Phase` heading names fix/followups: only the criteria under no phase heading)", "- [ ] the follow-ups hold"]
    live = ["- [ ] everything works live"]
    for branch, expected in (("fix/live", live), ("feat/everywhere", live), ("feat/core", under_core), ("fix/followups", unnamed)):
        (task / ".task-id").write_text(json.dumps({"branch": branch, "slug": "demo"}))
        read = json.loads(tool(tmp, "task-context", "--json", "--artifacts", "criteria", env={"CREW_TASK_DIR": str(task)}).stdout)["data"]["artifacts"]
        assert read["criteria"] == "\n".join(expected), read
    cut = json.loads(tool(tmp, "task-context", "--json", "--artifacts", "criteria", "--max-chars", "30", env={"CREW_TASK_DIR": str(task)}).stdout)
    assert cut["data"]["artifacts"]["criteria"].startswith("(TRUNCATED: first 30 of "), cut
    ticked = json.loads(tool(tmp, "task-context", "--json", "--artifacts", "ticked", env={"CREW_TASK_DIR": str(task)}).stdout)["data"]["artifacts"]
    assert ticked == {"ticked": "T1"}, ticked


def repo(tmp: Path) -> Path:
    tree = tmp / "repo"
    tree.mkdir()
    for argv in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(["git", "-C", str(tree), *argv], check=True)
    return tree


def test_task_context_in_a_checkout_with_no_remote_answers_no_task(tmp: Path) -> None:
    """With no origin the checkout's root path stands in for the remote: no task, never an error."""
    done = tool(tmp, "task-context", "--json", cwd=repo(tmp))
    data = json.loads(done.stdout)["data"]
    assert done.returncode == 0 and (data["state"], data["task_dir"]) == ("none", "") and data["remote"].endswith("repo"), done


def test_a_held_worker_lock_refuses_lock_and_its_removal(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rule lives in the core (`task_lock.worker_tree`): the function refuses, and so does the CLI over it."""
    from crew.core.task.task_lock import remove_lock, write_lock

    tree = repo(tmp)
    (tree / ".crew-worker.lock").write_text(f"task=other\nstarted={int(time.time())}\n", encoding="utf-8")
    monkeypatch.delenv("CREW_WORKER_TASK", raising=False)
    for call in (lambda: write_lock(tree, "mine"), lambda: remove_lock(tree, "mine")):
        with pytest.raises(ToolError) as refused:
            call()
        assert refused.value.code == "worker_tree"
    for action in ("write", "remove"):
        assert json.loads(tool(tmp, "task-lock", "--action", action, "--tree", str(tree), "--task", "mine", "--json").stdout)["error"]["code"] == "worker_tree"
    assert tool(tmp, "task-lock", "--action", "remove", "--tree", str(tree), "--task", "mine", env={"CREW_WORKER_TASK": "other"}).returncode == 0


@pytest.mark.parametrize(("written", "removed"), [("/tasks/ABC", "ABC"), ("ABC", "/tasks/ABC/")], ids=["dir then id", "id then dir"])
def test_a_lock_is_removed_by_its_task_as_id_or_directory(tmp: Path, monkeypatch: pytest.MonkeyPatch, written: str, removed: str) -> None:
    """A task directory and its last segment name one task: the lock written with either is removed with the other."""
    from crew.core.task.task_lock import remove_lock, write_lock

    tree = repo(tmp)
    monkeypatch.delenv("CREW_WORKER_TASK", raising=False)
    write_lock(tree, written)
    assert (tree / ".crew-worker.lock").read_text().startswith("task=ABC\n") and remove_lock(tree, removed)


def test_a_secret_in_the_diff_refuses_ship(tmp: Path) -> None:
    """The credential scan runs inside the core `ship_task`: the function refuses, and so does the verb."""
    from test_ship import TOKEN, world

    from crew.core.task.task_ship import ship_task

    task, tree, env = world(tmp, "true")
    (tree / "a.txt").write_text(f"token = {TOKEN}\n", encoding="utf-8")
    (tmp / "body.md").write_text("body\n", encoding="utf-8")
    args = ["task-ship", "--title", "t", "--body-file", str(tmp / "body.md"), "--base", "main", "--repo", "acme/widgets", "--task-dir", str(task), "--json"]
    envelope = json.loads(cli(TOOL, *args, env=env, cwd=tree).stdout)
    assert not envelope["ok"] and "credential-like token" in envelope["error"]["message"], envelope
    assert callable(ship_task)


def test_the_hook_path_loads_no_mcp_stack() -> None:
    """The hook entry point and the commands hooks run (crew-task.py, crew-review-findings.py, crew-tool.py) import no
    `pydantic`, `mcp`, `githubkit`, `jinja2`, `markdown_it` or `frontmatter`: those load on the MCP, template or parse
    path only, so a hook's start-up never pays for them; nor `task_prepare`, whose graph (guidance, memory, worktrees)
    the capture hook does not need."""
    modules = ("crew.harness.crew_hook", "crew.scripts.crew_task", "crew.tools.crew_review_findings", "crew.tools.crew_tool")
    heavy = {"pydantic", "mcp", "githubkit", "jinja2", "markdown_it", "frontmatter", "crew.core.task.task_prepare"}
    code = f"import sys\nfor m in {modules!r}: __import__(m)\nprint(sorted(({{n.split('.')[0] for n in sys.modules}} | set(sys.modules)) & {heavy!r}))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]", done.stdout


def test_a_hook_run_parses_no_markdown_but_the_reply_capture(tmp: Path) -> None:
    """Run, not just start-up: the session-start reconcile, the stop's usage and record-pr, over a task whose SPEC.md has
    fences and headings, end with `markdown_it` not in `sys.modules`. The one exception (docs/dependencies.md) is the
    subagent-stop capture, which validates the reply's `crew-reply` block while the run can still be asked for it."""
    from cli_runner import launcher
    from harness_hook import run as hook
    from test_capture_all_agents import REPORT, claude_transcript

    tracer, log, home = tmp / "tracer", tmp / "loaded.log", tmp / "home"
    tracer.mkdir()
    (tracer / "sitecustomize.py").write_text(
        "import atexit, os, sys\n"
        "atexit.register(lambda: 'markdown_it' in sys.modules and open(os.environ['MDIT_LOG'], 'a').write(sys.argv[1] + '\\n'))\n")
    (home / ".agent" / "bin").mkdir(parents=True)
    for name in ("crew-review-findings.py", "crew-task.py"):
        (home / ".agent" / "bin" / name).symlink_to(launcher(name))
    task = home / ".agent" / "tasks" / "T"
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text("---\nissue: '#1'\nstatus: IMPLEMENTING\n---\n\n# Spec: t\n\n## Tasks\n\n- [ ] a\n  ```bash\n  ls\n  ```\n\n"
                                  "```\n## not a heading\n```\n\n## Hints\n\n- [ ] b\n", encoding="utf-8")
    (task / "gates.json").write_text(json.dumps({"schema_version": 1, "gates": [{"name": "test", "exit": 0}]}), encoding="utf-8")
    transcript = claude_transcript(tmp / "agent.jsonl", f"crew-task: {task}\n\nImplement.", REPORT)
    payloads = [
        {"hook_event_name": "SessionStart", "session_id": "s"},
        {"hook_event_name": "Stop", "session_id": "s", "transcript_path": str(transcript)},
        {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "gh pr create --fill"},
         "tool_response": {"stdout": "https://github.com/o/r/pull/9", "stderr": ""}},
        {"hook_event_name": "SubagentStop", "agent_id": "a1", "agent_type": "crew-builder", "agent_transcript_path": str(transcript)},
    ]
    for payload in payloads:
        assert hook(home, payload, env={"PYTHONPATH": str(tracer), "MDIT_LOG": str(log)}, cwd=tmp).returncode == 0
    assert (task / "REPORT.md").is_file()
    assert log.read_text(encoding="utf-8").split() == ["capture"]


def test_no_verb_offers_an_owner_only_move() -> None:
    from crew.core.task.api import task_transition

    moves = typing.get_args(typing.get_type_hints(task_transition)["move"])
    assert set(moves) == {"approve", "implement", "done", "block"}
    assert not {"force", "accept"} & set(inspect.signature(task_transition).parameters)
    assert not {"gc", "restore-status"} & {name.removeprefix("task-") for name in VERBS}


@pytest.mark.parametrize(("name", "call", "arguments", "expected"), [
    ("crew", "crew_repo_facts", {"field": "root", "root": str(ROOT)}, "root: "),
    ("crew-ops", "crew_task_lock", {"action": "remove", "tree": "/nonexistent", "task": "T"}, None),
])
def test_each_mcp_server_conforms(name: str, call: str, arguments: dict, expected: str | None) -> None:
    """Over stdio (initialize, list, call): the server names itself with its code version, lists exactly its verbs
    with their schemas, and answers in the envelope's text (a refusal as an MCP error carrying the same text)."""
    import anyio
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    from crew.tools import crew_mcp

    async def session() -> tuple:
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "crew.tools.crew_mcp", name])
        async with Client(parameters, mode="legacy") as client:
            listed = await client.list_tools()
            return client.server_info, listed.tools, await client.call_tool(call, arguments)

    info, tools, result = anyio.run(session)
    assert info.name == name and info.version == crew_mcp.code_version()
    assert sorted(tool.name for tool in tools) == sorted(f"crew_{verb.replace('-', '_')}" for verb in crew_mcp.SERVERS[name])
    assert all(tool.description and tool.input_schema["type"] == "object" for tool in tools)
    text = result.content[0].text
    assert (not result.is_error and text.startswith(expected)) if expected else (result.is_error and "error " in text), text


def test_the_mcp_child_takes_its_arguments_as_json(tmp: Path) -> None:
    """A value that starts with `-` and a list of records reach the typed function unchanged: no command line between."""
    from crew.tools.crew_tool import CALL, signature

    def child(verb: str, arguments: dict) -> dict:
        request = json.dumps({"verb": verb, "arguments": arguments, "signature": signature(function(verb))})
        done = subprocess.run([sys.executable, "-m", "crew.tools.crew_tool", CALL], input=request, capture_output=True, text=True, check=True,
                              env={**os.environ, "HOME": str(tmp)})
        return json.loads(done.stdout)

    bulleted = child("task-report", {"task_dir": str(tmp), "action": "check", "reply": "- a draft that opens with a dash"})
    assert bulleted["error"]["code"] == "not_a_task", bulleted
    records = child("review-dispatch", {"review_dir": str(tmp / "none"), "questions": {}, "excerpts": [{"path": "a.py", "start": 1, "end": 2, "reason": "-x"}]})
    assert records["error"]["code"] == "review", records
    stale = json.loads(subprocess.run([sys.executable, "-m", "crew.tools.crew_tool", CALL], capture_output=True, text=True, check=True,
                                      input=json.dumps({"verb": "repo-facts", "arguments": {}, "signature": "old"})).stdout)
    assert stale["error"]["code"] == "stale", stale
    noisy = ("import os, sys; from crew.tools import crew_tool as t; "
             "t.call = lambda r: (os.system('echo noise'), print('more'), {'v': 1, 'ok': True})[2]; sys.exit(t.main([t.CALL]))")
    done = subprocess.run([sys.executable, "-c", noisy], input="{}", capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == {"v": 1, "ok": True} and "noise" in done.stderr and "more" in done.stderr, done


@pytest.mark.timeout(10)  # a grandchild the timeout missed keeps the pipe open: this read would block
def test_a_timed_out_call_stops_the_verbs_children(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The child runs in its own process group: a timeout kills what it started, then the call fails. The grandchild
    holds a pipe the test reads, so its death is the pipe's end of file, not a pid probe after a sleep."""
    from crew.tools import crew_mcp

    pipe, fake = tmp / "grandchild", tmp / "python"
    os.mkfifo(pipe)
    reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)  # open first, so the grandchild's write end never blocks
    fake.write_text(f"#!/bin/sh\nsh -c 'echo up; exec sleep 30' > '{pipe}' &\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setattr(crew_mcp, "CALL_TIMEOUT", 1)
    monkeypatch.setattr(sys, "executable", str(fake))
    with pytest.raises(crew_mcp.McpError, match="no answer in 1 s"):
        crew_mcp.tool("repo-facts")()
    os.set_blocking(reader, True)
    with os.fdopen(reader, "rb") as grandchild:
        assert grandchild.read() == b"up\n"


def test_a_changed_signature_says_to_restart_and_a_changed_body_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each call runs the installed code; only a verb whose signature changed since the server started is refused."""
    import anyio
    from mcp import Client

    from crew.tools import crew_mcp

    fresh = crew_mcp.server("crew")
    monkeypatch.setattr(crew_mcp, "signature", lambda verb: "changed")
    stale = crew_mcp.server("crew")

    async def session(server: object) -> object:
        async with Client(server) as client:
            return await client.call_tool("crew_repo_facts", {"field": "root", "root": str(ROOT)})

    assert not anyio.run(session, fresh).is_error
    result = anyio.run(session, stale)
    text = result.content[0].text
    assert result.is_error and "error stale" in text and "repo-facts's arguments changed" in text and "restart the crew servers" in text
