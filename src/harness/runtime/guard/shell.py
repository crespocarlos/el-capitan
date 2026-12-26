"""The `shell-guard-py` rule (`contract.json`): the shell guard's rules that run in `elcap hook`'s own process, before
`guard/shell.sh`. It parses the command (`parse`), denies one the parser cannot read (`too-complex`), then runs
`owner-only` and `launchers`, each unless its off switch is set (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is
skipped with one stderr line, except `launchers`, which fails closed."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from harness.runtime.guard.commit_format import commit_format
from harness.runtime.guard.denial import deny, switch
from harness.runtime.guard.parse import Parsed, parse
from harness.runtime.guard.rules import launchers, owner_only

Rule = Callable[[str, Parsed, Mapping[str, str], Path], str]
RULES: list[tuple[str, Rule]] = [
    ("owner-only", lambda command, parsed, env, hooks: owner_only(command, parsed)),
    ("launchers", lambda command, parsed, env, hooks: launchers(command, parsed, env, hooks)),
    ("commit-format", lambda command, parsed, env, hooks: commit_format(command, parsed, env)),
]
FAIL_CLOSED = {"launchers": "Blocked: the launchers check failed ({why}), so this command was not checked."}


def command_of(event: dict) -> str:
    value = (event.get("input") or {}).get("command")
    return value if isinstance(value, str) else ""


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    """The event's denial, else {}: `event` is the normalised event, `env` the hook's environment, `hooks` the rules'
    directory, `errors` where a skipped rule's stderr line goes."""
    command = command_of(event)
    if not command:
        return {}
    harness = str(event.get("harness") or "")
    where = event.get("cwd")
    parsed = parse(command, where if isinstance(where, str) and Path(where).is_dir() else str(Path.cwd()), env)
    if parsed.unparsed:
        return deny("too-complex", f"Blocked: the guard could not parse this command {parsed.unparsed}.", command, harness, env)
    for name, rule in RULES:
        if env.get(switch(name)) == "off":
            continue
        try:
            message = rule(command, parsed, env, hooks)
        except Exception as error:  # a rule that cannot judge is skipped, or denies when it fails closed
            if name in FAIL_CLOSED:
                return deny(name, FAIL_CLOSED[name].format(why=type(error).__name__), command, harness, env)
            errors.append(f"shell: rule {name} failed ({type(error).__name__}); skipped")
            continue
        if message:
            return deny(name, message, command, harness, env)
    return {}
