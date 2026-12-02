"""A builder's report: the `task-report` verb over `workflow` (`complete`, and `save` for a harness with no capture hook).

`complete` saves the reply, ticks the completed tasks, prints the `tests.unit` command and ticks the met criteria on
`verified` (`workflow.complete`, which runs no process); the
subagent-stop hook saves through `workflow.save_report` too. The machine part is the closing `crew-reply` block
(`crew.core.replies.BuildReport`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from crew.core.replies import ReplyError, parse
from crew.core.task.task_usage import is_task
from crew.core.task.workflow import BUILDER, Completion, complete, save_report
from crew.lib.cli import ToolError


def unverified_claims(text: str) -> list[tuple[str, str]]:
    """`(claim, command)` pairs of the block's `unverified_claims`; none without a valid block."""
    try:
        return [(claim.claim, claim.verify) for claim in parse(text, BUILDER).unverified_claims]
    except ReplyError:
        return []


def capped(text: str, limit: int) -> list[str]:
    """The Unverified claims for a confirmation step: at most `limit`, then a pointer to the rest."""
    claims = unverified_claims(text)
    lines = [f"- {claim} — verify: `{command}`" for claim, command in claims[:limit]]
    if len(claims) > limit:
        lines.append(f"(+{len(claims) - limit} more in REPORT.md)")
    return lines


def task_report(
    task_dir: Path,
    action: Literal["complete", "save"],
    reply: str = "",
    repo: str = "",
    inspected: list[str] | None = None,
    verified: bool = False,
    agent_id: str = "",
) -> Completion:
    """A builder's report: `complete` it (save the reply, tick tasks, print `tests.unit`, record), or `save` a reply.

    Args:
        action: complete (the one call after the builder returns) or save (as the capture hook saves it)
        reply: the builder's final reply (complete: default the saved REPORT.md)
        repo: complete: the implementation checkout the build ran in (default: the task's worker tree)
        inspected: complete: ids of criteria whose check is `inspect`, ticked by the main session without a run
        verified: complete: true once the printed `run:` command passed in the main session; ticks the met criteria
        agent_id: save: the builder's agent id, recorded as the hook records it
    """
    if not is_task(task_dir):
        raise ToolError("not_a_task", f"{task_dir} is not a task directory", "task_dir", "pass the TASK_DIR from task-context", 2)
    if action == "save":
        line = save_report(task_dir, reply, "main-session", agent_id)
        if not line.startswith("saved "):
            raise ToolError("refused", line, "save")
        return Completion(line, [], [], [])
    return complete(task_dir, reply, repo or None, inspected, verified)
