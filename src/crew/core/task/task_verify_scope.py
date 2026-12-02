"""Scoping a gate to what changed: `{changed}` and `{projects}` in a gate command.

`{changed}` is the paths changed from the base to the working tree, `{projects}` the lines the base
`gates` block's `projects: <command>` prints when it reads those paths on stdin. Every value is
shell-quoted. A gate with nothing in scope is `scoped_out`, never run and never a failure; one that
cannot be expanded is `unresolvable` and makes the run partial.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.lib.git import GitError, changed_paths, merge_base

CAP = 64 * 1024  # bytes of an expanded command; past it the argument list may not fit the OS limit
PROJECTS_TIMEOUT = 120  # seconds the `projects:` command may run
Outcome = Literal["expanded", "scoped_out", "unresolvable"]


@dataclass
class Expansion:
    """A gate command after expansion: `command` is the one to run when `outcome` is `expanded`."""

    outcome: Outcome
    command: str
    reason: str = ""


def quoted(values: list[str]) -> str:
    return " ".join(shlex.quote(value) for value in values)


def run_projects(command: str, changed: list[str], root: Path) -> list[str] | None:
    """The lines `command` prints for the changed paths on stdin, or None when it is missing, fails or times out."""
    if not command:
        return None
    try:
        done = subprocess.run(["bash", "-c", command], cwd=root, input="\n".join(changed), capture_output=True, text=True, timeout=PROJECTS_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return [line.strip() for line in done.stdout.splitlines() if line.strip()] if done.returncode == 0 else None


def needs_scope(command: str) -> bool:
    return "{changed}" in command or "{projects}" in command


def changed_set(root: Path, base: str) -> list[str]:
    """The paths changed from the merge base with `base`, else from `base` itself; raises GitError when neither can be read."""
    try:
        return changed_paths(root, merge_base(root, base))
    except GitError:
        return changed_paths(root, base)


def scope_gates(gates: list[dict], projects_command: str, root: Path, base: str) -> tuple[list[dict], list[dict], list[dict]]:
    """`(runnable, scoped_out, unresolvable)`: each gate's command expanded; the other two hold `{name, reason}`."""
    wants = " ".join(g["command"] for g in gates)
    changed: list[str] = []
    if needs_scope(wants):
        try:
            changed = changed_set(root, base)
        except GitError as error:
            reason = f"the changed paths cannot be read: {error}"
            return [g for g in gates if not needs_scope(g["command"])], [], [{"name": g["name"], "reason": reason} for g in gates if needs_scope(g["command"])]
    projects = run_projects(projects_command, changed, root) if "{projects}" in wants else None
    runnable: list[dict] = []
    scoped_out: list[dict] = []
    unresolvable: list[dict] = []
    for gate in gates:
        found = expand(gate["command"], changed, projects)
        if found.outcome == "expanded":
            runnable.append({**gate, "command": found.command})
        else:
            (scoped_out if found.outcome == "scoped_out" else unresolvable).append({"name": gate["name"], "reason": found.reason})
    return runnable, scoped_out, unresolvable


def expand(command: str, changed: list[str], projects: list[str] | None) -> Expansion:
    """`command` with `{changed}` and `{projects}` replaced; `projects` is None when the `projects:` command is unusable."""
    wants_changed, wants_projects = "{changed}" in command, "{projects}" in command
    if not (wants_changed or wants_projects):
        return Expansion("expanded", command)
    if wants_projects and projects is None:
        return Expansion("unresolvable", command, "{projects} needs a `projects:` command in the gates block, and it is missing or failed")
    if (wants_changed and not changed) or (wants_projects and not projects):
        return Expansion("scoped_out", command, "no changed paths" if wants_changed and not changed else "no affected projects")
    values = {"{changed}": quoted(changed), "{projects}": quoted(projects or [])}
    expanded = re.sub(r"\{changed\}|\{projects\}", lambda found: values[found.group(0)], command)
    if len(expanded.encode()) > CAP:
        return Expansion("unresolvable", command, f"the expanded command is over {CAP // 1024} KiB")
    return Expansion("expanded", expanded)
