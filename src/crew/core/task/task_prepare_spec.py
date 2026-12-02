"""crew-spec's agents: `task-prepare spec` sets the task up and returns the explorer prompt; `spec-agents`
returns the critics' prompts and every spec agent's saved reply.

A new task directory under a fresh UUID with `.task-id` (remote, branch, slug, creation time), recalled memory, the
spec run directory, and the complete explorer prompt: its dispatch marker, the research questions and module hints the
call carries (refused outside 3 to 6 questions, before any task is made), guidance and memory.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.core.replies import write_expect
from crew.core.task.api import Prepared
from crew.core.task.task_guidance import collect, memory_context, render
from crew.core.task.task_next import SPEC_DRAFTED, Facts, answer
from crew.core.task.workflow_state import new_record, update
from crew.harness.mcp_roles import SERVERS_HEADING, servers_section
from crew.lib.cli import StepFailed, ToolError
from crew.lib.files import utc_now, utc_stamp
from crew.lib.git import GitError, current_branch, remote_url
from crew.lib.markdown import Section, fill, render_document, render_round_trip

QUESTIONS_MIN, QUESTIONS_MAX = 3, 6  # the explorer's research questions, the range spec-writing Step 1 asks for
EXPLORER = "specwriter-explorer"
CRITICS = ("specwriter-scope", "specwriter-adversarial")
CRITIC_CONTRACT = "critic-contract.md"  # beside the reviewer contract
TEMPLATES = Path("skills") / "spec-writing" / "references"
CHECKOUT_FILE = "checkout"  # in the spec run: the checkout's path, which the critics read and whose MCP servers they get
MEMORY_FILE = "mem.md"  # in the spec run: prepare's one recall, which the explorer and the critics both receive
CHECKOUT_HEADING = "## Checkout"


def template_path(name: str) -> Path:
    """A spec template in the `spec-writing` skill's `references/`: the checkout's when run from it, else the installed
    neutral home's (`~/.agent/skills`)."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / TEMPLATES / name
        if candidate.is_file():
            return candidate
    return Path.home() / ".agent" / TEMPLATES / name


def guidance_text(record: dict, paths: list[str]) -> str:
    """Each guidance file once, ranked for the explorer and capped (`task_guidance.narrow`), or "none"."""
    return render("explorer", record["files"], paths)[0].rstrip() or "none"


def research_questions(questions: list[str]) -> list[str]:
    """The non-blank questions; `ToolError` (exit 2) outside the range, so no task is made for an incomplete call."""
    kept = [question.strip() for question in questions if question.strip()]
    if not QUESTIONS_MIN <= len(kept) <= QUESTIONS_MAX:
        message = f"spec needs {QUESTIONS_MIN} to {QUESTIONS_MAX} research questions, got {len(kept)}"
        raise ToolError("usage", message, "questions", "call prepare for spec again with 3 to 6 questions written from the request", 2)
    return kept


def explorer_prompt(marker: str, task_dir: Path, root: Path, questions: list[str], modules: list[str], paths: list[str], guidance: str, recalled: str) -> str:
    context = [f"Repo: {root.name}", f"Likely modules: {', '.join(modules) or 'none'}", f"Specific files mentioned: {', '.join(paths) or 'none'}"]
    parts = [
        Section("", f"{marker}\ncrew-task: {task_dir}\n"),
        Section("## Research questions", "".join(f"{number}. {question}\n" for number, question in enumerate(questions, 1)) + "\n"),
        Section("## Repo context", "".join(f"{line}\n" for line in context) + "\n"),
        Section(CHECKOUT_HEADING, checkout_rule(str(root)) + "\n\n"),
        Section(SERVERS_HEADING, servers_section(root, Path.home()) + "\n"),
        Section("## Project guidance", f"{guidance}\n\n"),
        Section("## Recalled patterns", f"{recalled.strip() or 'none'}\n"),
    ]
    # Headings here sit on their body's first line, as `sections` reads them; the closing line follows a rule.
    return render_round_trip(parts) + render_document([Section("", fill(__name__, "spec-explorer.md") + "\n")])


def checkout_rule(checkout: str) -> str:
    """The read rule naming the checkout a spec agent reads, the same for the explorer and the critics."""
    return fill(__name__, "spec-checkout.md", checkout=checkout)


def critic_prompt(head: list[str], draft: str, contract: str, servers: str = "", checkout: str = "", recalled: str = "") -> str:
    """A spec critic's dispatch prompt: the `head` lines (its reply marker and task, none in the live eval), then the
    template's two paragraphs around the draft, the checkout's read rule (when the run recorded one), the repo's MCP
    servers, the recalled memory (when given) and the critic contract."""
    intro, closing = fill(__name__, "spec-critic.md").split("\n\n")
    parts = [
        Section("## Critique context", f"{intro}\n"),
        *([Section(CHECKOUT_HEADING, f"{checkout_rule(checkout)}\n")] if checkout else []),
        Section("## Draft spec", f"{draft.rstrip()}\n"),
        Section(SERVERS_HEADING, servers),
        *([Section("## Recalled patterns", f"{recalled.strip()}\n")] if recalled else []),
        Section("## Critic contract", f"{contract.rstrip()}\n"),
    ]
    return "\n".join([*head, render_document(parts, "\n").lstrip("\n")]) + render_document([Section("", f"{closing}\n")])


def new_task(tasks_dir: Path, root: Path, slug: str) -> Path:
    """The task directory with its `.task-id`; StepFailed (exit 1) without an origin remote or a branch."""
    url = remote_url(root, "origin")
    try:
        branch = current_branch(root)
    except GitError as error:
        raise StepFailed(".task-id", str(error), 1) from error
    if not url:
        raise StepFailed(".task-id", "no `origin` remote", 1)
    identity = str(uuid.uuid4()).upper()
    task_dir = tasks_dir / identity
    task_dir.mkdir(parents=True)
    record = new_record(uuid=identity, repo_remote_url=url, branch=branch, slug=slug, created_at=utc_stamp())
    update(task_dir, lambda current: current.update(record))
    return task_dir


def prepare_spec(root: Path, slug: str, questions: list[str], bug: bool = False, paths: list[str] | None = None, modules: list[str] | None = None) -> Prepared:
    """crew spec's setup in one call from the checkout `root`: a new task directory, the template, memory and the
    explorer prompt."""
    paths, questions = paths or [], research_questions(questions)
    step = "template"
    try:
        template = template_path("bug-spec-template.md" if bug else "spec-template.md")
        if not template.is_file():
            raise StepFailed(step, f"{template} is missing; run install.sh")
        step = ".task-id"
        task_dir = new_task(Path.home() / ".agent" / "tasks", root, slug)
        step = "memory"
        recalled, reason = memory_context("plan", " ".join([slug, *questions]), paths, root=root)
        recalled = recalled or f"warning: memory unavailable ({reason})\n"
        step = "explorer"
        spec_run = task_dir / "spec-agents" / utc_now().strftime("%Y%m%dT%H%M%SZ")
        spec_run.mkdir(parents=True)
        (spec_run / MEMORY_FILE).write_text(recalled, encoding="utf-8")
        guidance = guidance_text(collect(root, [root / p for p in paths] or [root]), paths)
        marker = write_expect(spec_run, EXPLORER)
        (spec_run / CHECKOUT_FILE).write_text(f"{root}\n", encoding="utf-8")
        text = explorer_prompt(marker, task_dir, root, questions, modules or [], paths, guidance, recalled)
    except (GitError, OSError, ValueError) as error:
        raise StepFailed(step, str(error)) from error
    summary = f"prepare-spec: {'bug' if bug else 'feature'} template; the explorer prompt below: dispatch it verbatim"
    return Prepared(str(task_dir), summary, [text], next=answer(SPEC_DRAFTED, Facts(task_dir, root)))


@dataclass
class SpecAgents:
    """The spec run's directory and, per agent, its dispatch prompt (`dispatch`) or its latest reply (`replies`)."""

    spec_run: str
    agents: dict[str, str]
    pending: list[str]


def spec_agents(task_dir: Path, action: Literal["dispatch", "replies"]) -> SpecAgents:
    """The spec critics' dispatch prompts for the draft SPEC.md, or every spec agent's latest saved reply.

    Args:
        task_dir: the spec's task, which `task-prepare spec` made
        action: dispatch (one prompt per critic, sent verbatim) or replies (`pending` names an agent with none yet)
    """
    runs = sorted(path for path in (task_dir / "spec-agents").glob("*") if path.is_dir())
    if not runs:
        raise ToolError("not_a_task", f"no spec run in {task_dir}", "task_dir", "run task-prepare spec first", 2)
    run = runs[-1]
    if action == "dispatch":
        from crew.core.review.assemble_inputs import contract_path

        if not (task_dir / "SPEC.md").is_file():
            raise ToolError("not_a_task", f"no SPEC.md in {task_dir}", "task_dir", "draft SPEC.md, then dispatch the critics", 2)
        draft, contract = (task_dir / "SPEC.md").read_text(encoding="utf-8"), contract_path().with_name(CRITIC_CONTRACT).read_text(encoding="utf-8")
        checkout = (run / CHECKOUT_FILE).read_text(encoding="utf-8").strip() if (run / CHECKOUT_FILE).is_file() else ""
        servers = servers_section(Path(checkout) if checkout else None, Path.home())
        saved = run / MEMORY_FILE  # the one recall prepare made, which the explorer received too
        recalled = saved.read_text(encoding="utf-8") if saved.is_file() else "warning: memory unavailable (the spec run saved no recall)\n"
        prompts = {
            critic: critic_prompt([write_expect(run, critic), f"crew-task: {task_dir}"], draft, contract, servers, checkout, recalled) for critic in CRITICS
        }
        return SpecAgents(str(run), prompts, [])
    replies = {name: (run / f"{name}.out.md").read_text(encoding="utf-8") for name in (EXPLORER, *CRITICS) if (run / f"{name}.out.md").is_file()}
    pending = [
        f"{name}: {(run / f'{name}.unanswered').read_text(encoding='utf-8').strip() if (run / f'{name}.unanswered').is_file() else 'no reply yet'}"
        for name in (EXPLORER, *CRITICS)
        if (run / f"{name}.expect").is_file() and (name not in replies or (run / f"{name}.unanswered").is_file())
    ]
    return SpecAgents(str(run), replies, pending)
