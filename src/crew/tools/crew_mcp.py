"""The agent tools over MCP: `crew-mcp.py crew` serves the read verbs, `crew-mcp.py crew-ops` the mutating ones.

Each tool is a `crew-tool.py` verb (schema from its signature, description from its docstring). A call runs the verb
in a `crew-tool.py --json` child on the installed code, so the server never serves old modules; the child refuses
only when the verb's signature no longer matches the schema advertised at start. A refusal is an MCP error.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import typing

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as McpError

from crew.lib.files import installed_venv
from crew.tools.crew_tool import OPS, READ, SIGNATURE_ENV, function, parameters, signature
from crew.tools.envelope import text

SERVERS = {"crew": READ, "crew-ops": OPS}


def code_version() -> str:
    """The checkout revision the last install recorded; "" when none is recorded."""
    return str(installed_venv().get("revision") or "")[:12]


def command(verb: str, arguments: dict[str, object]) -> list[str]:
    """The `crew-tool.py` command line for one call: each argument given away from its default as its named option."""
    defaults, found = parameters(function(verb)), [sys.executable, "-m", "crew.tools.crew_tool", verb, "--json"]
    for name, value in arguments.items():
        if value is None or value == defaults.get(name):
            continue
        option = f"--{name.replace('_', '-')}"
        if isinstance(value, bool):
            found.append(option)
        elif isinstance(value, list):
            found += [option, *(json.dumps(item) if isinstance(item, dict) else str(item) for item in value)]
        else:
            found += [option, json.dumps(value) if isinstance(value, dict) else str(value)]
    return found


def tool(verb: str) -> typing.Callable[..., str]:
    """The verb as an MCP tool: its signature and docstring; a call answers in the envelope's concise text."""
    core = function(verb)
    advertised = signature(core)

    @functools.wraps(core)
    def call(**arguments: object) -> str:
        done = subprocess.run(command(verb, arguments), capture_output=True, text=True, env={**os.environ, SIGNATURE_ENV: advertised}, check=False)
        try:  # the envelope is the last line: a verb's own print or a child's output may come before it
            envelope = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as error:
            raise McpError(f"error failed [{verb}]: {done.stderr.strip() or done.stdout.strip()}") from error
        if not envelope["ok"]:
            raise McpError(text(envelope))
        return text(envelope)

    call.__annotations__ = {**core.__annotations__, "return": "str"}
    return call


def server(name: str) -> MCPServer:
    role = "read" if name == "crew" else "mutating"
    built = MCPServer(name, version=code_version(), instructions=f"el-capitan's {role} agent tools; the same verbs as crew-tool.py")
    for verb in SERVERS[name]:
        core = function(verb)
        built.add_tool(tool(verb), name=f"crew_{verb.replace('-', '_')}", description=(core.__doc__ or "").strip(), structured_output=False)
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
