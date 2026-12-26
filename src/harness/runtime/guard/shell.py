"""The `shell-guard-py` rule (`contract.json`): the shell guard's rules, which all run in `elcap hook`'s own process.
It parses the command (`parse`), denies one the parser cannot read (`too-complex`), then runs `owner-only`, `launchers`,
`destructive-git`, `pr-draft`, `commit-format` and `source-edit`, then the demoted `local-pr-ref` and `pr-repo` where the event's
`deny_rules` is false, each unless its off switch is set (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is skipped
with one stderr line, except `launchers`, which fails closed. `credentials` runs after it (`shell-credentials-py`)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from harness.runtime.guard.commit_format import commit_format
from harness.runtime.guard.denial import deny, switch
from harness.runtime.guard.git_rules import destructive_git, local_pr_ref, pr_draft, pr_repo
from harness.runtime.guard.parse import Parsed, parse
from harness.runtime.guard.rules import launchers, owner_only
from harness.runtime.guard.source_edit import source_edit

# A rule gets the command, its parse, the hook's environment, the rules' directory and the directory the hook runs in.
Rule = Callable[[str, Parsed, Mapping[str, str], Path, str], str]
RULES: list[tuple[str, Rule]] = [
    ("owner-only", lambda command, parsed, env, hooks, cwd: owner_only(command, parsed)),
    ("launchers", lambda command, parsed, env, hooks, cwd: launchers(command, parsed, env, hooks)),
    ("destructive-git", lambda command, parsed, env, hooks, cwd: destructive_git(parsed, env)),
    ("pr-draft", lambda command, parsed, env, hooks, cwd: pr_draft(parsed)),
    ("commit-format", lambda command, parsed, env, hooks, cwd: commit_format(command, parsed, env)),
    ("source-edit", lambda command, parsed, env, hooks, cwd: source_edit(command, parsed, env, hooks)),
]
# Run only where the harness's manifest declares no deny rule that holds in the mode: the event's `deny_rules` is false.
DEMOTED: list[tuple[str, Rule]] = [
    ("local-pr-ref", lambda command, parsed, env, hooks, cwd: local_pr_ref(parsed)),
    ("pr-repo", lambda command, parsed, env, hooks, cwd: pr_repo(parsed, cwd)),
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
    cwd = where if isinstance(where, str) and Path(where).is_dir() else str(Path.cwd())
    parsed = parse(command, cwd, env)
    if parsed.unparsed:
        return deny("too-complex", f"Blocked: the guard could not parse this command {parsed.unparsed}.", command, harness, env)
    for name, rule in RULES + ([] if event.get("deny_rules") is True else DEMOTED):
        if env.get(switch(name)) == "off":
            continue
        try:
            message = rule(command, parsed, env, hooks, cwd)
        except Exception as error:  # a rule that cannot judge is skipped, or denies when it fails closed
            if name in FAIL_CLOSED:
                return deny(name, FAIL_CLOSED[name].format(why=type(error).__name__), command, harness, env)
            errors.append(f"shell: rule {name} failed ({type(error).__name__}); skipped")
            continue
        if message:
            return deny(name, message, command, harness, env)
    return {}
