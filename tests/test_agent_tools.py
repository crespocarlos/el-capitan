"""`elcap tool` and the elcap MCP servers: verb errors answer in the one envelope, no read verb writes, and the servers
list, call, time out and refuse a stale signature."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import typing
from enum import StrEnum
from pathlib import Path

import pytest
from cli_runner import run as cli

from lib.cli import Code
from tools.elcap_tool import READ, function

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "src" / "tools" / "elcap_tool.py"

# One invocation the verb itself refuses (not argparse), run with HOME and the cwd a bare temp dir: a read verb, an ops
# verb and an owner-gated one.
REFUSED = {
    "repo-facts": [],
    "review-finish": ["--review-dir", "{tmp}/none"],
    "pr-thread": ["--action", "reply", "--repo", "nope", "--pr", "1", "--thread-id", "T"],
}


def tool(tmp: Path, *args: str, cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    return cli(TOOL, *args, env={"HOME": str(tmp), "ELCAP_TASK_DIR": None, "ELCAP_WORKER_TASK": None, **(env or {})}, cwd=cwd or tmp)


def test_no_read_verb_writes() -> None:
    """The read server is allowlisted whole, so a writing verb classed as a read one would run unprompted."""
    writes = ("prepare", "dispatch", "finish", "record", "write")
    assert not [verb for verb in READ if any(word in verb.split("-") for word in writes)]


@pytest.mark.parametrize("verb", sorted(REFUSED))
def test_error_paths(verb: str, tmp: Path) -> None:
    usage = tool(tmp, verb, "--bogus")
    assert usage.returncode == 2 and len(usage.stderr.strip().splitlines()) == 1 and usage.stderr.startswith("error usage"), usage.stderr
    refused = tool(tmp, verb, "--json", *[arg.format(tmp=tmp) for arg in REFUSED[verb]])
    envelope = json.loads(refused.stdout)
    assert refused.returncode in (1, 2, 3) and envelope["v"] == 1 and envelope["ok"] is False, refused
    assert set(envelope["error"]) == {"code", "step", "message", "hint"} and envelope["error"]["message"], envelope
    assert envelope["error"]["code"] in typing.get_args(Code), envelope


def test_the_old_guidance_kind_builder_answers_as_editor_with_a_note() -> None:
    """The tool's input is public: an installed agent that still passes `builder` gets the editor's files and the rename."""
    from core.repo.api import guidance

    old, new = guidance(str(ROOT), ["src/core"], kind="builder"), guidance(str(ROOT), ["src/core"])
    assert old.files == new.files and old.note.startswith("kind `builder` is now `editor`") and "builder" not in new.note


def test_every_tool_error_names_the_way_out() -> None:
    """A model reads a refusal, not a person tailing a log: each `ToolError` raised in src passes a hint, the next
    move, so a new refusal cannot ship as a bare message."""
    bare = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "ToolError"):
                continue
            hint = node.args[3] if len(node.args) > 3 else next((word.value for word in node.keywords if word.arg == "hint"), None)
            if hint is None or (isinstance(hint, ast.Constant) and not hint.value):
                bare.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not bare, "a ToolError without a hint:\n" + "\n".join(bare)


def test_a_verb_reads_the_root_it_is_given_not_the_cwd(tmp: Path) -> None:
    """The MCP server's cwd is not the agent's checkout: each read verb called from checkout one with `root` two
    answers for two (its repository and guidance)."""
    two = tmp / "two"
    for name in ("one", "two"):
        subprocess.run(["git", "init", "-q", "-b", f"b-{name}", str(tmp / name)], check=True)
        subprocess.run(["git", "-C", str(tmp / name), "remote", "add", "origin", f"https://example.invalid/o/{name}.git"], check=True)
        (tmp / name / "AGENTS.md").write_text(f"# {name} rules\n")

    def read(verb: str, *args: str) -> dict:
        return json.loads(tool(tmp, verb, "--json", "--root", str(two), *args, cwd=tmp / "one").stdout)["data"]

    assert Path(read("repo-facts", "--field", "root")["root"]) == two.resolve()
    assert list(read("guidance", "--paths", "AGENTS.md")["files"].values()) == ["# two rules"]


def test_the_hook_path_loads_no_mcp_stack() -> None:
    """The hook entry point and the commands hooks run (`elcap review-findings`, `elcap tool`) import no
    `pydantic`, `mcp`, `githubkit`, `jinja2`, `markdown_it` or `frontmatter`: those load on the MCP, template or parse
    path only, so a hook's start-up never pays for them."""
    modules = ("harness.runtime.elcap_hook", "tools.elcap_review_findings", "tools.elcap_tool")
    heavy = {"pydantic", "mcp", "githubkit", "jinja2", "markdown_it", "frontmatter"}
    code = f"import sys\nfor m in {modules!r}: __import__(m)\nprint(sorted(({{n.split('.')[0] for n in sys.modules}} | set(sys.modules)) & {heavy!r}))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]", done.stdout


@pytest.mark.parametrize(("name", "call", "arguments", "expected"), [
    ("elcap", "repo_facts", {"field": "root", "root": str(ROOT)}, "root: "),
    ("elcap-ops", "review_finish", {"review_dir": "/nonexistent"}, None),
])
def test_each_mcp_server_conforms(name: str, call: str, arguments: dict, expected: str | None) -> None:
    """Over stdio (initialize, list, call): the server names itself with its code version, lists exactly its verbs
    with their schemas, and answers in the envelope's text (a refusal as an MCP error carrying the same text)."""
    import anyio
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    from tools import elcap_mcp

    async def session() -> tuple:
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "tools.elcap_mcp", name])
        async with Client(parameters, mode="legacy") as client:
            listed = await client.list_tools()
            return client.server_info, listed.tools, await client.call_tool(call, arguments)

    info, tools, result = anyio.run(session)
    assert info.name == name and info.version == elcap_mcp.code_version()
    assert sorted(tool.name for tool in tools) == sorted(verb.replace("-", "_") for verb in elcap_mcp.SERVERS[name])
    assert all(tool.description and tool.input_schema["type"] == "object" for tool in tools)
    text = result.content[0].text
    assert (not result.is_error and text.startswith(expected)) if expected else (result.is_error and "error " in text), text


def test_the_mcp_child_takes_its_arguments_as_json(tmp: Path) -> None:
    """A value that starts with `-` and a list of records reach the typed function unchanged: no command line between."""
    from tools.elcap_tool import CALL, signature

    def child(verb: str, arguments: dict) -> dict:
        request = json.dumps({"verb": verb, "arguments": arguments, "signature": signature(function(verb))})
        done = subprocess.run([sys.executable, "-m", "tools.elcap_tool", CALL], input=request, capture_output=True, text=True, check=True,
                              env={**os.environ, "HOME": str(tmp)})
        return json.loads(done.stdout)

    records = child("review-dispatch", {"review_dir": str(tmp / "none"), "questions": {}, "excerpts": [{"path": "a.py", "start": 1, "end": 2, "reason": "-x"}]})
    assert records["error"]["code"] == "review", records
    stale = json.loads(subprocess.run([sys.executable, "-m", "tools.elcap_tool", CALL], capture_output=True, text=True, check=True,
                                      input=json.dumps({"verb": "repo-facts", "arguments": {}, "signature": "old"})).stdout)
    assert stale["error"]["code"] == "stale", stale
    noisy = ("import os, sys; from tools import elcap_tool as t; "
             "t.call = lambda r: (os.system('echo noise'), print('more'), {'v': 1, 'ok': True})[2]; sys.exit(t.main([t.CALL]))")
    done = subprocess.run([sys.executable, "-c", noisy], input="{}", capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == {"v": 1, "ok": True} and "noise" in done.stderr and "more" in done.stderr, done


@pytest.mark.timeout(10)  # a grandchild the timeout missed keeps the pipe open: this read would block
def test_a_timed_out_call_stops_the_verbs_children(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The child runs in its own process group: a timeout kills what it started, then the call fails. The grandchild
    holds a pipe the test reads, so its death is the pipe's end of file, not a pid probe after a sleep."""
    from tools import elcap_mcp

    pipe, fake = tmp / "grandchild", tmp / "python"
    os.mkfifo(pipe)
    reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)  # open first, so the grandchild's write end never blocks
    fake.write_text(f"#!/bin/sh\nsh -c 'echo up; exec sleep 30' > '{pipe}' &\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setattr(elcap_mcp, "CALL_TIMEOUT", 1)
    monkeypatch.setattr(sys, "executable", str(fake))
    with pytest.raises(elcap_mcp.McpError, match="no answer in 1 s"):
        elcap_mcp.tool("repo-facts")()
    os.set_blocking(reader, True)
    with os.fdopen(reader, "rb") as grandchild:
        assert grandchild.read() == b"up\n"


def test_a_changed_signature_says_to_restart_and_a_changed_body_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each call runs the installed code; only a verb whose signature changed since the server started is refused."""
    import anyio
    from mcp import Client

    from tools import elcap_mcp
    from tools.elcap_tool import signature

    fresh = elcap_mcp.server("elcap")
    monkeypatch.setattr(elcap_mcp, "signature", lambda verb: "changed")
    stale = elcap_mcp.server("elcap")

    async def session(server: object) -> object:
        async with Client(server) as client:
            return await client.call_tool("repo_facts", {"field": "root", "root": str(ROOT)})

    assert not anyio.run(session, fresh).is_error
    result = anyio.run(session, stale)
    text = result.content[0].text
    assert result.is_error and "error stale" in text and "repo-facts's arguments changed" in text and "restart the elcap servers" in text

    def verb_over(*values: str) -> typing.Callable[..., object]:
        def verb(size: str) -> None: ...
        verb.__annotations__ = {"size": StrEnum("Size", {value.upper(): value for value in values}), "return": None}
        return verb

    # a member added to a closed-set parameter changes the signature too
    assert signature(verb_over("s")) != signature(verb_over("s", "m"))
