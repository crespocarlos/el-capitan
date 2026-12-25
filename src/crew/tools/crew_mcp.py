"""The agent tools over MCP: `crew-mcp.py crew` serves the read verbs, `crew-mcp.py crew-ops` the mutating ones.

Each tool is a `crew-tool.py` verb (schema from its signature, description from its docstring). A call runs the verb
in a fresh `crew-tool.py --call` child on the installed code, so the server never serves old modules: the arguments
go as JSON on stdin and one envelope comes back on stdout; the child refuses a schema older than the verb's signature.
A refusal is an MCP error.
"""

from __future__ import annotations

import functools
import json
import os
import signal
import subprocess
import sys
import typing
from subprocess import PIPE

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as McpError
from mcp.types import ToolAnnotations

from crew.lib.cli import text
from crew.lib.files import installed_venv, stale_install
from crew.lib.markdown import fill
from crew.tools.crew_tool import CALL, OPS, READ, VERBS, Access, function, parameters, signature

SERVERS = {"crew": READ, "crew-ops": OPS}
POSTS = frozenset({"pr-thread", "review-close"})  # the verbs that write to GitHub as the owner
CALL_TIMEOUT = 3600  # seconds: above the slowest verb, a verify run of the repository's CI
RESTART = "restart the crew servers"


def code_version() -> str:
    """The checkout revision the last install recorded; "" when none is recorded."""
    return str(installed_venv().get("revision") or "")[:12]


def stale_warning() -> str:
    """`stale: run <install command>` when the installed checkout's HEAD moved past the served code; "" otherwise."""
    return stale_install(installed_venv())


def tool(verb: str) -> typing.Callable[..., str]:
    """The verb as an MCP tool: its signature and docstring; a call answers in the envelope's concise text."""
    core = function(verb)
    advertised = signature(core)

    @functools.wraps(core)
    def call(**arguments: object) -> str:
        request = json.dumps({"verb": verb, "arguments": arguments, "signature": advertised}, default=str)
        try:  # its own process group, so a timeout stops the verb's children too
            child = subprocess.Popen(
                [sys.executable, "-m", "crew.tools.crew_tool", CALL], stdin=PIPE, stdout=PIPE, stderr=PIPE, text=True, start_new_session=True
            )
        except FileNotFoundError as error:
            raise McpError(f"error unavailable [{verb}]: the interpreter is gone ({RESTART})") from error
        try:
            out, err = child.communicate(request, timeout=CALL_TIMEOUT)
        except subprocess.TimeoutExpired as error:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            raise McpError(f"error failed [{verb}]: no answer in {CALL_TIMEOUT} s") from error
        try:
            envelope = json.loads(out)
        except ValueError:
            envelope = None
        if not isinstance(envelope, dict) or "ok" not in envelope:
            raise McpError(f"error failed [{verb}]: {err.strip()[-600:] or 'no envelope'}")
        warning = stale_warning()
        if not envelope["ok"]:
            raise McpError(f"{text(envelope)}\n{warning}" if warning else text(envelope))
        return f"{text(envelope)}\n{warning}" if warning else text(envelope)

    call.__annotations__ = {**core.__annotations__, "return": "str"}
    return call


class Strict(MCPServer):
    """Refuses an argument its verb does not take: the library drops it, so a misspelled filter would answer unfiltered."""

    async def call_tool(self, name: str, arguments: dict, context: object = None) -> object:  # pyright: ignore[reportIncompatibleMethodOverride]
        verb = name.removeprefix("crew_").replace("_", "-")
        if verb in VERBS and (unknown := sorted(set(arguments) - set(takes := parameters(function(verb))))):
            raise McpError(f"error usage [{verb}]: unknown argument {', '.join(unknown)} (it takes {', '.join(takes) or 'none'})")
        return await super().call_tool(name, arguments, context)  # pyright: ignore[reportArgumentType, reportUnknownVariableType]


def hints(verb: str) -> ToolAnnotations:
    """What a client may assume before calling: a read changes nothing; a gated move (the harness asks the owner) changes
    stored memory or posts as the owner; only the posting ones write outside this machine."""
    access = VERBS[verb][1]
    return ToolAnnotations(read_only_hint=access == Access.READ, destructive_hint=access == Access.GATED, open_world_hint=verb in POSTS)


def instructions(name: str) -> str:
    """What a client reads before it lists the server's tools (Codex shows nothing else): which tool to call when."""
    module = "crew.tools.crew_mcp"  # not `__name__`: the server also runs as a script, where that is `__main__`
    return fill(module, "crew-instructions.md") if name == "crew" else fill(module, "crew-ops-instructions.md")


def server(name: str) -> MCPServer:
    built = Strict(name, version=code_version(), instructions=instructions(name))
    for verb in SERVERS[name]:
        core = function(verb)
        built.add_tool(
            tool(verb), name=f"crew_{verb.replace('-', '_')}", description=(core.__doc__ or "").strip(), annotations=hints(verb), structured_output=False
        )
    return built


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1 or arguments[0] not in SERVERS:
        usage = f"usage: crew-mcp.py {'|'.join(SERVERS)}: serve the read or the mutating agent tools over stdio"
        print(usage, file=sys.stdout if arguments == ["--help"] else sys.stderr)
        return 0 if arguments == ["--help"] else 2
    server(arguments[0]).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
