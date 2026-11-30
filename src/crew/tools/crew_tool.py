"""The agent tools, one verb each: `crew-tool.py <verb> [--json] [--field NAME]`.

Each verb is a typed core function (`VERBS`) whose signature builds its options, named as over MCP (no default:
required; `bool` a switch, `list` several values, `dict` one JSON object, `Literal` its choices; `Args:` is the help).
One envelope (`envelope.py`); `--field` prints one data field bare (exit 1 when unavailable). Exits: 0, 1 a refusal or
failure, 2 a bad invocation or missing infrastructure, 3 a duplicate memory unit. `--call` serves the MCP servers.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import sys
import types
import typing
from enum import Enum, StrEnum
from pathlib import Path

from crew.core.replies import DISPATCHER
from crew.lib.cli import HARNESS_ENV, HARNESS_ID, Parser, ToolError, failed, ok, text


class Access(StrEnum):
    """The MCP split (`crew-mcp.py`): a read-only agent is granted `crew`, never `crew-ops`, which serves the other two.
    A routine move is in the Claude Code allowlist; a gated one (`harness.adapters.OWNER_ONLY`) asks the owner each call.
    """

    READ = "read"
    ROUTINE = "routine"
    GATED = "gated"


VERBS: dict[str, tuple[str, Access]] = {
    "task-context": ("crew.core.task.api:task_context", Access.READ),
    "task-list": ("crew.core.task.api:task_list", Access.READ),
    "repo-facts": ("crew.core.task.api:repo_facts", Access.READ),
    "guidance": ("crew.core.task.api:guidance", Access.READ),
    "pr-read": ("crew.core.review.review_pr_reads:pr_read", Access.READ),
    "mem-recall": ("crew.core.memory.memory_search:mem_recall", Access.READ),
    "task-stats": ("crew.core.task.ls_report:task_stats", Access.READ),
    "review-outcomes": ("crew.core.review.review_report:review_outcomes", Access.READ),
    "review-rounds": ("crew.core.review.review_close:review_rounds", Access.READ),
    "next-step": ("crew.core.task.task_next:next_step", Access.READ),
    "review-prepare": ("crew.core.review.review_prepare:review_prepare", Access.ROUTINE),
    "task-transition": ("crew.core.task.api:task_transition", Access.ROUTINE),
    "task-log": ("crew.core.task.api:task_log", Access.ROUTINE),
    "task-prepare": ("crew.core.task.api:task_prepare", Access.ROUTINE),
    "task-lock": ("crew.core.task.api:task_lock", Access.ROUTINE),
    "task-ship": ("crew.core.task.api:task_ship", Access.GATED),
    "task-verify": ("crew.core.task.task_verify:task_verify", Access.ROUTINE),
    "task-report": ("crew.core.task.task_builder_report:task_report", Access.ROUTINE),
    "task-worktree": ("crew.core.task.task_worktree_cli:task_worktree", Access.ROUTINE),
    "spec-agents": ("crew.core.task.task_prepare_spec:spec_agents", Access.ROUTINE),
    "review-dispatch": ("crew.core.review.review_flow:review_dispatch", Access.ROUTINE),
    "review-finish": ("crew.core.review.review_flow:review_finish", Access.ROUTINE),
    "review-record-outcome": ("crew.core.review.review_report:review_record_outcome", Access.ROUTINE),
    "review-comments": ("crew.core.review.review_pr_plan:review_comments", Access.ROUTINE),
    "pr-thread": ("crew.core.review.review_pr_plan:pr_thread", Access.GATED),
    "review-close": ("crew.core.review.review_close:review_close", Access.GATED),
    "mem-write": ("crew.core.memory.memory_add:mem_write", Access.ROUTINE),
    "mem-journal": ("crew.core.memory.memory_journal:mem_journal", Access.ROUTINE),
    "mem-inbox": ("crew.core.memory.memory_inbox:mem_inbox", Access.ROUTINE),
    "mem-cite": ("crew.core.memory.memory_add:mem_cite", Access.ROUTINE),
    "mem-consolidate": ("crew.core.memory.memory_maintenance:mem_consolidate", Access.GATED),
    "mem-rescope": ("crew.core.memory.memory_add:mem_rescope", Access.GATED),
}
READ = tuple(verb for verb, (_, access) in VERBS.items() if access == Access.READ)
OPS = tuple(verb for verb, (_, access) in VERBS.items() if access != Access.READ)
ARG = re.compile(r"^\s+(\w+): (.+)$", re.M)
REQUIRED = object()  # a parameter with no default: a required option
CALL = "--call"  # the MCP server's child: one JSON request on stdin, one envelope on stdout
SIGNATURE_LENGTH = 16


def function(verb: str) -> typing.Callable[..., object]:
    module, name = VERBS[verb][0].split(":")
    return getattr(importlib.import_module(module), name)


def parameters(verb: typing.Callable[..., object]) -> dict[str, object]:
    """Each parameter's default, `REQUIRED` for none (read from the code object: `inspect` costs 5 ms a call)."""
    code, defaults = verb.__code__, verb.__defaults__ or ()
    names = code.co_varnames[: code.co_argcount]
    return {name: (defaults[i - len(names) + len(defaults)] if i >= len(names) - len(defaults) else REQUIRED) for i, name in enumerate(names)}


def add_arguments(parser: Parser, verb: typing.Callable[..., object]) -> None:
    """One argument per parameter, from its annotation and default; `field` is the common `--field`."""
    hints, doc = typing.get_type_hints(verb), verb.__doc__ or ""
    helps = dict(ARG.findall(doc.partition("Args:")[2]))
    for name, default in parameters(verb).items():
        if name == "field":
            continue
        kind = hints[name]
        if typing.get_origin(kind) in (typing.Union, types.UnionType):  # `X | None`: X
            kind = next(part for part in typing.get_args(kind) if part is not type(None))
        options: dict = {"help": helps.get(name)}
        if typing.get_origin(kind) is typing.Literal:
            options["choices"] = [choice for choice in typing.get_args(kind) if choice]
        elif isinstance(kind, type) and issubclass(kind, StrEnum):  # a closed set: its values, so a bad one names them
            options["choices"] = [member.value for member in kind]
        elif kind is bool:  # a default of True is turned off with `--no-<name>`
            options["action"] = argparse.BooleanOptionalAction if default is True else "store_true"
        elif typing.get_origin(kind) is list:
            options["nargs"] = "*" if default is not REQUIRED else "+"
            options.update({} if typing.get_args(kind)[0] is str else {"type": json.loads})  # a record: one JSON object each
        elif typing.get_origin(kind) is dict:  # the CLI only: MCP takes the typed object
            options["type"] = json.loads
        else:
            options["type"] = kind
        if name == "root" and default is REQUIRED:  # required over MCP; a person's or a hook's CLI call is in its checkout
            default = "."
        given = {"required": True} if default is REQUIRED else {"default": default}
        parser.add_argument(f"--{name.replace('_', '-')}", dest=name, **given, **options)


def make_parser(only: str = "") -> Parser:
    common = Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="the envelope as compact JSON")
    common.add_argument("--field", default="", help="print this one data field bare, for a shell assignment")
    parser = Parser(prog="crew-tool.py", description=f"The agent tools, one verb each, in one envelope. VERB is one of: {', '.join(VERBS)}.")
    verbs = parser.add_subparsers(dest="verb", required=True, parser_class=Parser, metavar="VERB", help="`crew-tool.py VERB --help` describes it")
    for name in [only] if only else VERBS:
        verb = function(name)
        summary = (verb.__doc__ or "").strip().splitlines()[0]
        add_arguments(verbs.add_parser(name, description=summary, parents=[common]), verb)
    return parser


def field_text(value: object) -> str:
    return "\n".join(map(str, value)) if isinstance(value, list) else value if isinstance(value, str) else json.dumps(value)


def described(kind: object) -> str:
    """A type's text with each TypedDict's fields and each Enum's member values spelled out, recursively."""
    if isinstance(kind, type) and issubclass(kind, Enum):
        return f"{kind.__name__}{[member.value for member in kind]}"
    if typing.is_typeddict(kind):
        return f"{getattr(kind, '__name__', '')}{{{', '.join(f'{name}: {described(part)}' for name, part in typing.get_type_hints(kind).items())}}}"
    parts = typing.get_args(kind)
    return f"{typing.get_origin(kind)}[{', '.join(map(described, parts))}]" if parts else repr(kind)


def signature(verb: typing.Callable[..., object]) -> str:
    """A hash of the verb's parameter names, defaults and types: what an MCP server built its schema from."""
    hints = typing.get_type_hints(verb)
    shape = [(name, "required" if default is REQUIRED else repr(default), described(hints[name])) for name, default in parameters(verb).items()]
    return hashlib.sha256(repr(shape).encode()).hexdigest()[:SIGNATURE_LENGTH]


def typed(verb: typing.Callable[..., object], arguments: dict) -> dict:
    """The JSON arguments with each `Path` parameter's text as a `Path`."""
    hints = typing.get_type_hints(verb)
    return {name: Path(value) if hints.get(name) in (Path, Path | None) and isinstance(value, str) else value for name, value in arguments.items()}


def call(request: dict) -> dict:
    """One MCP call (`{verb, arguments, signature}`): the verb run on its typed arguments, its envelope; a schema the
    server advertised before the verb's signature changed is refused as stale."""
    name = request["verb"]
    verb = function(name)
    if request.get("signature") != signature(verb):
        return failed(ToolError("stale", f"{name}'s arguments changed since this MCP server started", "version", "restart the crew servers"), [])
    try:
        return ok(verb(**typed(verb, request["arguments"])), [])
    except ToolError as error:
        return failed(error, [])


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    harness = os.environ.get(HARNESS_ENV, "")  # the crew server's registration names the harness a dispatch runs in
    DISPATCHER.set(harness if HARNESS_ID.fullmatch(harness) else "")
    if arguments == [CALL]:  # fd 1 carries only the envelope: whatever the verb or its children print goes to stderr
        with os.fdopen(os.dup(1), "w", encoding="utf-8") as envelope:
            os.dup2(2, 1)
            envelope.write(json.dumps(call(json.loads(sys.stdin.read())), separators=(",", ":")) + "\n")
        return 0
    args = make_parser(arguments[0] if arguments and arguments[0] in VERBS else "").parse_args(arguments)
    verb, given = function(args.verb), vars(args)
    wanted = {name: given[name] for name in parameters(verb)}
    code = 0
    try:
        envelope = ok(verb(**wanted), [])
        data = envelope["data"]
        if args.field and (not isinstance(data, dict) or data.get(args.field) is None):
            raise ToolError("unavailable", f"{args.field} is unavailable here", args.verb)
    except ToolError as error:
        envelope, code = failed(error, []), error.exit
    if args.json:
        print(json.dumps(envelope, separators=(",", ":")))
    elif not envelope["ok"]:
        print(text(envelope), file=sys.stderr)
    elif args.field:
        print(field_text(envelope["data"][args.field]))
    else:
        print(text(envelope))
    return code


if __name__ == "__main__":
    sys.exit(main())
