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
import typing
from enum import StrEnum
from pathlib import Path

import pytest
from cli_runner import run as cli

from crew.core.review.review_vocabulary import Label, Mode
from crew.lib.cli import Code
from crew.tools.crew_tool import READ, VERBS, function

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"

# One invocation per verb that the verb itself refuses (not argparse), run with HOME and the cwd a bare temp dir.
REFUSED = {
    "repo-facts": [],
    "pr-read": ["--kind", "issue"],
    "mem-recall": ["--root", "{tmp}"],
    "guidance": ["--paths", "x.md"],
    "review-prepare": ["--mode", "changes", "--root", "{tmp}"],
    "review-dispatch": ["--review-dir", "{tmp}/none", "--questions", "{{}}"],
    "review-finish": ["--review-dir", "{tmp}/none"],
    "review-record-outcome": ["--review-dir", "{tmp}/none", "--fingerprint", "f", "--persona", "p", "--label", "nit", "--outcome", "fixed", "--reason", "r"],
    "mem-write": ["--type", "bogus", "--scope", "s", "--title", "t", "--body", "b"],
    "review-outcomes": ["--review-dir", "{tmp}/none"],
    "review-rounds": ["--root", "{tmp}", "--repo", "o/r", "--pr", "1"],
    "review-metrics": ["--since", "last week"],
    "review-comments": ["--review-dir", "{tmp}/none"],
    "pr-thread": ["--action", "reply", "--repo", "nope", "--pr", "1", "--thread-id", "T"],
    "review-close": ["--root", "{tmp}", "--repo", "o/r", "--pr", "1", "--title", "t", "--review-dir", "{tmp}/none"],
    "resolve-prepare": ["--root", "{tmp}", "--repo", "nope", "--pr", "1"],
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
    writes = ("prepare", "dispatch", "finish", "record", "write")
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


def test_a_record_line_names_every_number(tmp: Path) -> None:
    """The text form of a record prints each count with its name: `review-outcomes`' tallies."""
    review = tmp / "reviews" / "r1"
    review.mkdir(parents=True)
    (review / "consolidation.json").write_text(json.dumps({"findings": []}))
    for fingerprint, outcome in (("f1", "fixed"), ("f2", "fixed"), ("f3", "rejected")):
        recorded = ["--fingerprint", fingerprint, "--persona", "adversarial", "--label", "nit", "--outcome", outcome, "--reason", "r"]
        assert tool(tmp, "review-record-outcome", "--review-dir", str(review), *recorded).returncode == 0
    outcomes = tool(tmp, "review-outcomes", "--review-dir", str(review)).stdout
    assert "fixed=2 rejected=1" in outcomes, outcomes
    bare = [line for line in outcomes.splitlines() if re.search(r"(^|\s)\d+(/\d+)?(\s|$)", line)]
    assert not bare, f"an unexplained numeric field: {bare}"


@pytest.mark.parametrize("verb", sorted(VERBS))
def test_every_verb_is_shaped_for_an_mcp_server(verb: str) -> None:
    """Typed parameters, a one-line description, a typed return, no `*args` or `**kwargs`: registrable unchanged."""
    found = function(verb)
    hints = typing.get_type_hints(found)
    parameters = inspect.signature(found).parameters.values()
    assert (found.__doc__ or "").strip().splitlines()[0] and "return" in hints, verb
    assert all(p.kind is p.POSITIONAL_OR_KEYWORD and p.name in hints for p in parameters), verb


def test_the_hook_path_loads_no_mcp_stack() -> None:
    """The hook entry point and the commands hooks run (crew-review-findings.py, crew-tool.py) import no
    `pydantic`, `mcp`, `githubkit`, `jinja2`, `markdown_it` or `frontmatter`: those load on the MCP, template or parse
    path only, so a hook's start-up never pays for them."""
    modules = ("crew.harness.crew_hook", "crew.tools.crew_review_findings", "crew.tools.crew_tool")
    heavy = {"pydantic", "mcp", "githubkit", "jinja2", "markdown_it", "frontmatter"}
    code = f"import sys\nfor m in {modules!r}: __import__(m)\nprint(sorted(({{n.split('.')[0] for n in sys.modules}} | set(sys.modules)) & {heavy!r}))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]", done.stdout


@pytest.mark.parametrize(("name", "call", "arguments", "expected"), [
    ("crew", "crew_repo_facts", {"field": "root", "root": str(ROOT)}, "root: "),
    ("crew-ops", "crew_review_finish", {"review_dir": "/nonexistent"}, None),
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
