"""The agent tools over MCP: `crew-mcp.py crew` serves the read verbs, `crew-mcp.py crew-ops` the mutating ones.

Each tool is a `crew-tool.py` verb (schema from its signature, description from its docstring) answering in the
envelope's concise text; a refusal is an MCP error. A call after a later install recorded another revision is refused
with "restart". The SDK's stdio transport writes from a private copy of stdout and points fd 1 at stderr.
"""

from __future__ import annotations

import functools
import sys
import typing

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as McpError

from crew.lib.errors import ToolError
from crew.lib.files import installed_venv
from crew.tools.crew_tool import OPS, READ, function
from crew.tools.envelope import failed, ok, text

SERVERS = {"crew": READ, "crew-ops": OPS}
RESTART = "restart the MCP server, or run ~/.agent/bin/crew-tool.py"


def code_version() -> str:
    """The checkout revision the last install recorded; "" when none is recorded."""
    return str(installed_venv().get("revision") or "")[:12]


def tool(verb: str, version: str) -> typing.Callable[..., str]:
    """The verb as an MCP tool: its signature and docstring, its result as the envelope's concise text."""
    core = function(verb)

    @functools.wraps(core)
    def call(**arguments: object) -> str:
        if code_version() != version:
            stale = ToolError("stale", f"the crew code changed since this server started ({version})", "version", RESTART)
            raise McpError(text(failed(stale, [])))
        try:
            return text(ok(core(**arguments), []))
        except ToolError as error:
            raise McpError(text(failed(error, []))) from error

    call.__annotations__ = {**core.__annotations__, "return": "str"}
    return call


def server(name: str) -> MCPServer:
    version = code_version()
    role = "read" if name == "crew" else "mutating"
    built = MCPServer(name, version=version, instructions=f"el-capitan's {role} agent tools; the same verbs as crew-tool.py")
    for verb in SERVERS[name]:
        core = function(verb)
        built.add_tool(tool(verb, version), name=f"crew_{verb.replace('-', '_')}", description=(core.__doc__ or "").strip(), structured_output=False)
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
