"""`crew-tool.py task-prepare implement`: crew-implement's setup before the builder, in one call.

In order: the spec gate and the scope, where the worker runs (`--where`, else the recorded or AGENTS.md choice), the
branch or worktree, `workflow.start` (the scope and its worker into `.task-id`), `mark-implementing --branch --root`, the
stage metrics, `BASELINE.diff`, memory, and the one builder prompt, returned. Prints WORK_DIR and a summary; a failure
names its step (1 user decision, else 2).
"""

from __future__ import annotations

import os
import re
from itertools import count
from pathlib import Path
from typing import Literal

from crew.core.task import workflow
from crew.core.task.api import Fix, Prepared, Step
from crew.core.task.spec_meta import SpecMetaError, spec_meta
from crew.core.task.task_artifacts import owned_criteria
from crew.core.task.task_gates import closed_pr, load_task, mark_implementing, shipped
from crew.core.task.task_guidance import SKILLS_HEADING, collect, memory_context, path_skills, render, skills_section
from crew.core.task.task_progress import append_metric
from crew.core.task.task_state import LABEL, head, spec_branch, unresolved
from crew.core.task.task_status import title_line
from crew.core.task.task_worktree_cli import create, existing_worktree
from crew.core.task.task_worktrees import check, choose, record
from crew.core.task.vocabulary import TaskStatus
from crew.harness.mcp_roles import SERVERS_HEADING, servers_section
from crew.lib.cli import StepFailed
from crew.lib.git import SLOW_TIMEOUT, GitError, base_ref, output, run_git
from crew.lib.github import fetch_remote
from crew.lib.markdown import Section, fill, render_joined, sections

# The builder prompt's headings, which crew-builder reads by name; OWNED_HEADING holds a scoped run's criteria.
GUIDANCE_HEADING, TASKS_HEADING = "## Project guidance", "## Tasks"
OWNED_HEADING = "## Acceptance criteria this run owns"
TASK_LINE = re.compile(r"^- \[([ xX])\] ")
Task = tuple[str, bool, str]  # id, done, the task's block
LABEL_TAIL = re.compile(r"^\**[:.]?\s*")  # what follows LABEL's id, stripped with it from a step title
STEP_MARKER = re.compile(r"^(?:\d+[).]|[-*])\s+")  # a template's `1)` or a nested list marker before the title
STEP_TITLE = 80  # the characters of a task's first line a progress step shows
SPEC_PATH = re.compile(r"`([\w./-]+/[\w.-]+|[\w-]+\.\w+)`")


def label_of(line: str) -> str:
    """A task line's label (`T4`, `T4.6`, `T5.6c`), "" when it has none."""
    match = LABEL.match(line)
    return match.group(1) if match else ""


def tasks(spec: str) -> tuple[list[Task], list[str]]:
    """`(id, done, block)` for each top-level task under `## Tasks`, its indented lines included, its id its label, or
    for an unlabelled task `T<position>` (the next free number when a label holds it); and the notes: the section's
    other lines, and every `>` line of the spec."""
    found: list[list] = []
    notes = [line for line in spec.splitlines() if line.startswith(">")]
    body = "".join(part.body for part in sections(spec) if part.heading.strip() == "## Tasks")
    for line in body.splitlines():
        match = TASK_LINE.match(line)
        if match:
            found.append([label_of(line), match.group(1) != " ", line])
        elif found and (line.startswith((" ", "\t")) or not line.strip()):
            found[-1][2] += "\n" + line
        elif line.strip() and line not in notes:
            notes.append(line)
    taken = {label for label, _, _ in found if label}
    out = []
    for position, (label, done, block) in enumerate(found, 1):
        label = label or next(f"T{n}" for n in count(position) if f"T{n}" not in taken)
        taken.add(label)
        out.append((label, done, block.rstrip()))
    return out, notes


def spec_paths(spec: str, root: Path) -> list[str]:
    """The file paths the spec names in backticks that exist in the checkout, for memory ranking."""
    return sorted({path for path in SPEC_PATH.findall(spec) if (root / path).exists()})


def place(root: Path, where: str, branch: str, explicit: bool, task_dir: Path) -> tuple[Path, str]:
    """`(WORK_DIR, branch)`: a worktree, or the branch cut (or kept) in this checkout; an explicit `--branch` that is
    not the feature branch already checked out stops the run (exit 1) rather than being dropped."""
    base = base_ref(root)
    if where == "worktree":
        if not branch:
            raise StepFailed("branch", "the spec has no `branch:`; pass --branch")
        found = existing_worktree(branch, root)
        if found:
            return Path(found), branch
        code, result = create(branch, base, root)
        if code:
            raise StepFailed("worktree", result or f"crew-worktree exit {code}")
        return Path(result), branch
    state, detail = check(root, task_dir)
    if state == "on-feature-branch":
        if explicit and branch != detail:
            raise StepFailed(
                "branch",
                f"the checkout is on {detail}, not --branch {branch}; ask the user: switch to {branch} first, use --where worktree, or drop --branch to implement on {detail}",
                1,
            )
        return root, detail
    if state == "dirty":
        raise StepFailed("worktree check", f"dirty ({detail}); ask the user: commit, stash, --where worktree, or stop", 1)
    if not branch:
        raise StepFailed("branch", "the spec has no `branch:`; pass --branch")
    if "/" in base:
        fetch_remote(root, base.split("/", 1)[0], base.split("/", 1)[1])
    exists = run_git(root, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], check=False).returncode == 0
    output(root, ["switch", branch] if exists else ["switch", "-c", branch, base], timeout=SLOW_TIMEOUT)
    return root, branch


def task_paths(blocks: list[str], root: Path) -> tuple[list[str], dict[str, int]]:
    """`(paths, ambiguous)`: the repository paths the task blocks name in backticks, as written when it exists or has
    a directory part, else the one tracked file with that basename; and each basename that matches several tracked
    files, with its count, which is skipped rather than pulling in every match's guidance."""
    named = sorted({path for block in blocks for path in SPEC_PATH.findall(block)})
    bare = [path for path in named if "/" not in path and not (root / path).exists()]
    tracked = output(root, ["ls-files"]).splitlines() if bare else []
    found = [path for path in named if path not in bare]
    ambiguous = {}
    for name in bare:
        matches = [item for item in tracked if item.rsplit("/", 1)[-1] == name]
        if len(matches) == 1:
            found += matches
        elif matches:
            ambiguous[name] = len(matches)
    return sorted(set(found)), ambiguous


def guidance_for(work_dir: Path, chosen: list[Task]) -> tuple[str, str]:
    """`(the builder's guidance block, its note)` for the files the chosen tasks name; the root's when none resolves.
    The note names the directories collected and any ambiguous basename, so the builder knows what it lacks."""
    paths, ambiguous = task_paths([block for _, _, block in chosen], work_dir)
    record = collect(work_dir, [work_dir / p for p in paths])
    folders = sorted({os.path.relpath(Path(t["path"]).parent, work_dir) for t in record["targets"] if "error" not in t})
    if not folders:
        record, folders = collect(work_dir, [work_dir]), ["."]
    said = [f"Guidance collected for: {', '.join(folders)}. For a file outside these, call `crew_guidance(paths=[<file>], root=WORK_DIR)`."]
    if ambiguous:
        said.append("Ambiguous, not collected: " + ", ".join(f"{name} ({count} files)" for name, count in sorted(ambiguous.items())) + ".")
    return render("builder", record["files"], paths, said)


def prompt(task_dir: Path, work_dir: Path, recalled: str, chosen: list[Task], scope: list[str], owned: list[str]) -> str:
    """The builder prompt; a scoped run's (`scope`) names its tasks on a SCOPE line and lists `owned`, the criteria they cite;
    the skills its tasks' paths call for (`path_skills`) close it."""
    fields = [
        f"TASK_DIR: {task_dir}",
        f"WORK_DIR: {work_dir}",
        f"SPEC: {task_dir / 'SPEC.md'}",
        *([f"SCOPE: {' '.join(ident for ident, _, _ in chosen)}"] if scope else []),
        f"RECALLED_PATTERNS: {recalled.strip() or 'none'}",
    ]
    parts = [
        Section("", f"crew-task: {task_dir}\n"),
        Section("", fill(__name__, "builder.md") + "\n"),
        Section("", "\n".join(fields) + "\n"),
        Section(GUIDANCE_HEADING, (guidance_for(work_dir, chosen)[0].rstrip() or "none") + "\n"),
        Section(SERVERS_HEADING, servers_section(work_dir, Path.home())),
        Section(TASKS_HEADING, "\n".join(block for _, _, block in chosen) + "\n"),
        Section(OWNED_HEADING, "\n".join(owned or ["none"]) + "\n" if scope else ""),
        Section(SKILLS_HEADING, skills + "\n" if (skills := skills_section(task_paths([block for _, _, block in chosen], work_dir)[0], path_skills())) else ""),
    ]
    return render_joined(parts, "\n")


def fix_prompts(task_dir: Path, work_dir: Path, recalled: str, fixes: list[Fix]) -> list[str]:
    """The fixes' builder prompt, written to `artifacts/builder-fix-<n>.prompt.md` (n the next free number), and its one
    dispatch. It has no `crew-task:` line, so the capture hook saves no REPORT.md over the build's."""
    blocks = [(fix["id"], False, fix["text"]) for fix in fixes]
    intro = fill(__name__, "builder-fixes.md").strip()
    fields = [f"TASK_DIR: {task_dir}", f"WORK_DIR: {work_dir}", f"SPEC: {task_dir / 'SPEC.md'} (read-only context)"]
    fields += ["SCOPE: none (the fixes below are the whole work; no spec task is implied)", f"RECALLED_PATTERNS: {recalled.strip() or 'none'}"]
    paths = task_paths([text for _, _, text in blocks], work_dir)[0]
    parts = [
        Section("", intro + "\n"),
        Section("", "\n".join(fields) + "\n"),
        Section(GUIDANCE_HEADING, (guidance_for(work_dir, blocks)[0].rstrip() or "none") + "\n"),
        Section(SERVERS_HEADING, servers_section(work_dir, Path.home())),
        Section("## Fixes", "\n".join(f"- {ident}: {text}" for ident, _, text in blocks) + "\n"),
        Section(SKILLS_HEADING, skills + "\n" if (skills := skills_section(paths, path_skills())) else ""),
    ]
    text = render_joined(parts, "\n")
    taken = {int(m.group(1)) for p in (task_dir / "artifacts").glob("builder-fix-*.prompt.md") if (m := re.fullmatch(r"builder-fix-(\d+)\.prompt\.md", p.name))}
    path = task_dir / "artifacts" / f"builder-fix-{max(taken, default=0) + 1}.prompt.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return [fill(__name__, "builder-dispatch.md", header=intro, path=path) + "\n"]


def scoped(every: list[Task], scope: list[str]) -> list[Task]:
    """The open tasks whose ids (`T4.6`) `scope` names, in spec order; StepFailed for an id that is not an open task."""
    open_ids = [task for task, done, _ in every if not done]
    missing = [wanted for wanted in scope if wanted not in open_ids]
    if missing:
        raise StepFailed("tasks", f"no open task {', '.join(missing)} under ## Tasks; open: {', '.join(open_ids) or 'none'}")
    return [item for item in every if item[0] in set(scope)]


def builder_prompts(task_dir: Path, work_dir: Path, recalled: str, chosen: list[Task], scope: list[str], owned: list[str]) -> list[str]:
    """The builder's prompt, written to `artifacts/builder-<scope>.prompt.md`, and the dispatch that points at it (the
    header lines the hooks read, then the file); empty when no task is open. A prompt carries the guidance and memory,
    too large for a tool result."""
    if not chosen:
        return []
    text = prompt(task_dir, work_dir, recalled, chosen, scope, owned)
    label = "-".join(ident for ident, _, _ in chosen) if scope else "all"
    path = task_dir / "artifacts" / f"builder-{label}.prompt.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return [fill(__name__, "builder-dispatch.md", header=text.split("\n\n", 1)[0], path=path) + "\n"]


def task_steps(chosen: list[Task]) -> list[Step]:
    """One step per dispatched task, in spec order, keyed by its id and titled by its first line without label or markup."""
    found = []
    for ident, _, block in chosen:
        first = block.splitlines()[0]
        label = LABEL.match(first)
        text = LABEL_TAIL.sub("", first[label.end() :]) if label else TASK_LINE.sub("", first)
        title = STEP_MARKER.sub("", text).replace("**", "").strip()
        found.append(Step(ident, title[:STEP_TITLE].rstrip() or ident, f"Implementing {ident}"))
    return found


def spec_gate(task_dir: Path) -> tuple[str, str]:
    """`(spec text, title)`; StepFailed unless the spec is APPROVED, IMPLEMENTING, or DONE with an open PR (`shipped`),
    checked before any worktree is placed."""
    state = load_task(task_dir)
    allowed = head(state) in (TaskStatus.APPROVED, TaskStatus.IMPLEMENTING) or shipped(state)
    if not allowed or (head(state) == TaskStatus.APPROVED and unresolved(state.text)):
        raise StepFailed(
            "spec", f"status is {head(state) or 'unset'}; expected APPROVED, IMPLEMENTING or DONE with a PR, with no [NEEDS CLARIFICATION] left", 1
        )
    closed = closed_pr(state) if shipped(state) else ""
    if closed:
        raise StepFailed("spec", f"{closed}; nothing written", 1)
    try:
        spec_meta(state.text)
    except SpecMetaError as error:
        raise StepFailed("spec", f"SPEC.md's frontmatter: {error}", 1) from error
    return state.text, title_line(state.text).lstrip("#").strip()


def check_fixes(fixes: list[Fix]) -> None:
    """StepFailed unless every fix has a distinct id and some text."""
    ids = [fix.get("id", "").strip() for fix in fixes]
    if not all(ids) or len(set(ids)) != len(ids) or not all(fix.get("text", "").strip() for fix in fixes):
        raise StepFailed("fixes", "each fix needs a distinct id and its text", 2)


def prepare_implement(
    root: Path, task_dir: Path, where: Literal["", "worktree", "here"] = "", branch: str = "", scope: list[str] | None = None, fixes: list[Fix] | None = None
) -> Prepared:
    """crew implement's setup in one call from the checkout `root`: the spec gate, the worker's checkout, the scope and
    its worker into `.task-id`, mark-implementing, the builder prompt (only the tasks `scope` names, when given).
    With `fixes`, the spec stays untouched and no task or scope is recorded: the one prompt carries the fixes."""
    task_dir, scope = task_dir.resolve(), scope or []
    step = "spec"
    try:
        spec, title = spec_gate(task_dir)
        check_fixes(fixes or [])
        every = [] if fixes else tasks(spec)[0]
        chosen = scoped(every, scope) if scope else [item for item in every if not item[1]]
        step = "where"
        place_in = where or choose(root)[0]
        if place_in == "ask":
            raise StepFailed("where", 'ask once: "Use a worktree for this repo? Default: no", then pass --where', 1)
        if where:
            record(root, where, task_dir)
        step = "worktree"
        work_dir, branch = place(root, place_in, branch or spec_branch(spec), bool(branch), task_dir)
        step = "start"
        ids = [ident for ident, _, _ in chosen]
        warnings = (
            []
            if fixes
            else workflow.start(task_dir, ids, {"tree": str(work_dir), "harness": os.environ.get("CREW_HARNESS", "")}, whole=not scope, unticked=ids)
        )
        step = "mark-implementing"
        mark_implementing(task_dir, branch, work_dir)
        if fixes:
            append_metric(task_dir, f"implement_start fixes={','.join(fix['id'] for fix in fixes)}")
        else:
            append_metric(task_dir, f"implement_start tasks={','.join(ids)}" if ids else "implement_start")  # the TUI's `tasks k/n`
        append_metric(task_dir, "stage_start stage=implement")
        step = "baseline"
        baseline = task_dir / "BASELINE.diff"
        if not baseline.is_file():
            baseline.write_text(output(work_dir, ["diff", "HEAD"]), encoding="utf-8")
        step = "memory"
        recalled, _ = memory_context("implement", title, spec_paths(spec, work_dir), root=work_dir)
        step = "dispatch"
        if fixes:
            prompts = fix_prompts(task_dir, work_dir, recalled or "none", fixes)
        else:
            prompts = builder_prompts(task_dir, work_dir, recalled or "none", chosen, scope, owned_criteria(spec, scope) if scope else [])
    except (GitError, OSError, ValueError) as error:
        raise StepFailed(step, str(error)) from error
    workers = "one builder prompt" if prompts else "no open task"
    notes = "".join(f"; warning: {line}" for line in warnings)
    steps = [Step(fix["id"], fix["text"].splitlines()[0][:STEP_TITLE].rstrip(), f"Fixing {fix['id']}") for fix in fixes or []] or task_steps(chosen)
    return Prepared(str(work_dir), f"prepare-implement: {branch} ({place_in}); {workers}{notes}", prompts, steps)
