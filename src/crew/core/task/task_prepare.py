"""`crew-tool.py task-prepare implement`: crew-implement's setup before the builder, in one call.

In order: the spec gate and the batch plan, where the worker runs (`--where`, else the recorded or AGENTS.md choice),
the branch or worktree, `mark-implementing --branch --root`, the stage metrics, `BASELINE.diff`, memory, and the
builder prompts, returned (batches of at most `BUILDER_MAX_TASKS` open tasks). No lock: the
orchestrator writes it at dispatch. Prints WORK_DIR and a summary; a failure names its step (1 user decision, else 2).
"""

from __future__ import annotations

import os
import re
from itertools import count
from pathlib import Path
from typing import Literal

from crew.core.task.api import Prepared, Step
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

BUILDER_MAX_TASKS = 3
# The builder prompt's headings, which crew-builder reads by name; OWNED_HEADING holds a scoped run's criteria.
GUIDANCE_HEADING, TASKS_HEADING = "## Project guidance", "## Tasks"
OWNED_HEADING = "## Acceptance criteria this run owns"
TASK_LINE = re.compile(r"^- \[([ xX])\] ")
Task = tuple[str, bool, str]  # id, done, the task's block
Batch = tuple[str, list[Task]]  # its TASK_RANGE value ("" for a run's only batch), its tasks
LABEL_TAIL = re.compile(r"^\**[:.]?\s*")  # what follows LABEL's id, stripped with it from a step title
STEP_MARKER = re.compile(r"^(?:\d+[).]|[-*])\s+")  # a template's `1)` or a nested list marker before the title
STEP_TITLE = 80  # the characters of a task's first line a progress step shows
ATOMIC_WORD = re.compile(r"\batomic\b", re.I)
RANGE = re.compile(r"(?<![\w.])(T?)(\d+(?:\.\d+)*[a-z]?)\s*(?:[-–—]|to)\s*(T?)(\d+(?:\.\d+)*[a-z]?)(?!\w|\.\d)")
MEMBER = re.compile(r"\b(T?\d+(?:\.\d+)*[a-z]?)\b")
ASIDE = re.compile(r"\([^()]*\)")  # parenthesized text in an atomic note is prose: `(see PR 8)`, `(Phase 4, 2 PRs)`
SPEC_PATH = re.compile(r"`([\w./-]+/[\w.-]+|[\w-]+\.\w+)`")


def label_of(line: str) -> str:
    """A task line's label (`T4`, `T4.6`, `T5.6c`), "" when it has none."""
    match = LABEL.match(line)
    return match.group(1) if match else ""


def tasks(spec: str) -> tuple[list[Task], list[str]]:
    """`(id, done, block)` for each top-level task under `## Tasks`, its indented lines included, its id its label, or
    for an unlabelled task `T<position>` (the next free number when a label holds it); and the notes: the section's
    other lines, and every `>` line of the spec, where an atomic group is declared."""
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


def numbers(name: str) -> tuple[int, ...]:
    """An id's numeric parts (`T4.6` -> (4, 6)), for placing it inside a dotted range."""
    return tuple(int(part) for part in re.findall(r"\d+", name))


def atomic_groups(notes: list[str], ids: set[str], scope: set[str] | None = None) -> list[set[str]]:
    """The task ids each `atomic` note joins: every member of its pairs, lists and ranges of whole ids, a bare number
    outside parentheses read as a `T` id (`T4.8, 4.9 and 4.10`, `Tasks 4-6 and 8`). Parenthesized text is prose, as are
    a note naming no task id and a version span (`3.11–3.12`); one naming an unknown or a single task, or a range between
    dotted ids (`T4.6–T4.8`), stops the run (exit 1) before anything is written. With `scope`, a note naming no scoped id
    is skipped first."""
    groups = []
    for line in notes:
        if not ATOMIC_WORD.search(line):
            continue
        text, whole, dotted = ASIDE.sub(" ", line), [], []
        for ta, a, tb, b in RANGE.findall(text):
            if a.isdigit() and b.isdigit():
                whole.append((int(a), int(b)))
            elif ta or tb:
                dotted.append((numbers(a), numbers(b)))
        named = MEMBER.findall(RANGE.sub(" ", text))
        members = {f"T{n}" for a, b in whole for n in range(a, b + 1)} | {name if name.startswith("T") else f"T{name}" for name in named}
        if scope is not None and not (members & scope or any(low <= numbers(s) <= high for s in scope for low, high in dotted)):
            continue
        unknown, known = sorted(members - ids), members & ids
        if dotted or unknown or len(known) == 1:
            said = "has a range between dotted ids" if dotted else f"names unknown {', '.join(unknown)}" if unknown else f"names one task, {next(iter(known))}"
            raise StepFailed("batches", f"atomic note {line.strip()!r} {said}: list the task ids, as in `> T4.6, T4.7 and T4.8 are atomic`", 1)
        if known:
            groups.append(known)
    return groups


def atomic_segments(open_ids: list[str], groups: list[set[str]]) -> dict[int, int]:
    """Start position -> end position of each atomic segment: a group's first to last open task, groups whose segments
    overlap merged into one, so a batch never ends inside one. StepFailed (exit 1) for a merged group with more than
    ``BUILDER_MAX_TASKS`` open members; a group is measured by its members, not by the span between them."""
    positions = {task: index for index, task in enumerate(open_ids)}
    spans = sorted((min(found), max(found), group) for group in groups if (found := [positions[task] for task in group if task in positions]))
    merged: list[tuple[int, int, set[str]]] = []
    for start, end, group in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]), merged[-1][2] | group)
        else:
            merged.append((start, end, group))
    for _, _, group in merged:
        members = {task for task in group if task in positions}
        if len(members) > BUILDER_MAX_TASKS:
            text = f"atomic group {group_text(members, open_ids)} has {len(members)} tasks"
            raise StepFailed("batches", f"{text}; the builder limit is {BUILDER_MAX_TASKS}; split the group in the spec's atomic note or remove the note", 1)
    return {start: end for start, end, _ in merged}


def batches(open_ids: list[str], groups: list[set[str]]) -> list[list[str]]:
    """Consecutive batches of at most ``BUILDER_MAX_TASKS``, never ending inside an atomic group."""
    segments = atomic_segments(open_ids, groups)
    if len(open_ids) <= BUILDER_MAX_TASKS:
        return [open_ids]
    out, current = [], []
    index = 0
    while index < len(open_ids):
        end = segments.get(index)
        if end is not None:
            segment = open_ids[index : end + 1]
            if current and len(current) + len(segment) > BUILDER_MAX_TASKS:
                out.append(current)
                current = []
            current.extend(segment)
            index = end + 1
            if len(current) >= BUILDER_MAX_TASKS:
                out.append(current)
                current = []
            continue
        current.append(open_ids[index])
        index += 1
        if len(current) == BUILDER_MAX_TASKS:
            out.append(current)
            current = []
    return out + ([current] if current else [])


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


def prompt(task_dir: Path, work_dir: Path, recalled: str, chosen: list[Task], span: str, scope: list[str], owned: list[str]) -> str:
    """One builder prompt; a scoped run's (`scope`) names its tasks on a SCOPE line and lists `owned`, the criteria they cite;
    the skills its tasks' paths call for (`path_skills`) close it."""
    header = [f"crew-task: {task_dir}", *([f"TASK_RANGE: {span}"] if span else [])]
    fields = [
        f"TASK_DIR: {task_dir}",
        f"WORK_DIR: {work_dir}",
        f"SPEC: {task_dir / 'SPEC.md'}",
        *([f"SCOPE: {' '.join(ident for ident, _, _ in chosen)}"] if scope else []),
        f"RECALLED_PATTERNS: {recalled.strip() or 'none'}",
    ]
    parts = [
        Section("", "\n".join(header) + "\n"),
        Section("", fill(__name__, "builder.md") + "\n"),
        Section("", "\n".join(fields) + "\n"),
        Section(GUIDANCE_HEADING, (guidance_for(work_dir, chosen)[0].rstrip() or "none") + "\n"),
        Section(SERVERS_HEADING, servers_section(work_dir, Path.home())),
        Section(TASKS_HEADING, "\n".join(block for _, _, block in chosen) + "\n"),
        Section(
            "## Bounded continuation",
            f"This dispatch contains at most {BUILDER_MAX_TASKS} tasks. Complete only the listed tasks. "
            "If more scope remains, save the part report and the next dispatch uses a fresh builder agent ID.\n",
        ),
        Section(OWNED_HEADING, "\n".join(owned or ["none"]) + "\n" if scope else ""),
        Section(SKILLS_HEADING, skills + "\n" if (skills := skills_section(task_paths([block for _, _, block in chosen], work_dir)[0], path_skills())) else ""),
    ]
    return render_joined(parts, "\n")


def scoped(every: list[Task], notes: list[str], scope: list[str]) -> tuple[list[Task], list[set[str]]]:
    """The open tasks whose ids (`T4.6`) `scope` names, in spec order, and the atomic groups touching them; StepFailed
    naming more than ``BUILDER_MAX_TASKS`` ids, an id that is not an open task, an unreadable atomic note, or an atomic
    group the scope holds only part of."""
    if len(scope) > BUILDER_MAX_TASKS:
        raise StepFailed("tasks", f"the scope names {len(scope)} tasks; split it into runs of at most {BUILDER_MAX_TASKS}", 1)
    open_ids = [task for task, done, _ in every if not done]
    missing = [wanted for wanted in scope if wanted not in open_ids]
    if missing:
        raise StepFailed("tasks", f"no open task {', '.join(missing)} under ## Tasks; open: {', '.join(open_ids) or 'none'}")
    wanted = set(scope)
    groups = atomic_groups(notes, {task for task, _, _ in every}, wanted)
    for group in groups:
        split = [member for member in open_ids if member in group - wanted]
        if split:
            raise StepFailed("tasks", f"the scope splits an atomic group: add {', '.join(split)}", 1)
    return [item for item in every if item[0] in wanted], groups


def plan_batches(spec: str, scope: list[str]) -> tuple[list[Batch], list[str]]:
    """Each batch's TASK_RANGE value ("" for the run's only batch) and its tasks, decided before anything is written: a
    refusal changes nothing; and each atomic group read, as `T5-T8` (a run of tasks) or `T2, T7`. A scoped run is one
    batch of the tasks `scope` names (the `SCOPE` line, at most ``BUILDER_MAX_TASKS``), so its report is the final one.
    Unlabelled tasks batch by their position ids (`T1-T3`)."""
    every, notes = tasks(spec)
    order = [task for task, _, _ in every]
    if scope:
        chosen, groups = scoped(every, notes, scope)
        return [("", chosen)], [group_text(group, order) for group in groups]
    open_ids = [task for task, done, _ in every if not done]
    # groups matter only when the open tasks split into batches
    groups = atomic_groups(notes, set(order)) if len(open_ids) > BUILDER_MAX_TASKS else []
    plan = batches(open_ids, groups) if open_ids else []
    last = len(plan) - 1
    spans = ("" if len(plan) == 1 else f"{ids[0]}-{ids[-1]}" + (" final" if index == last else "") for index, ids in enumerate(plan))
    return [(span, [item for item in every if item[0] in ids]) for span, ids in zip(spans, plan, strict=True)], [group_text(group, order) for group in groups]


def group_text(group: set[str], order: list[str]) -> str:
    """An atomic group in spec order: `T5-T8` when its members are consecutive tasks, else `T2, T7`."""
    members = [task for task in order if task in group]
    first = order.index(members[0])
    return f"{members[0]}-{members[-1]}" if order[first : first + len(members)] == members else ", ".join(members)


def builder_prompts(task_dir: Path, work_dir: Path, recalled: str, plan: list[Batch], scope: list[str], owned: list[str]) -> list[str]:
    """Each batch's prompt, written to `artifacts/builder-<range>.prompt.md`, and the dispatch that points at it (the
    header lines the hooks read, then the file), in dispatch order; empty when no task is open. A prompt carries the
    guidance and memory, too large for a tool result."""
    found = []
    for span, chosen in plan:
        text = prompt(task_dir, work_dir, recalled, chosen, span, scope, owned)
        label = span.split()[0] if span else "-".join(ident for ident, _, _ in chosen) if scope else "all"
        path = task_dir / "artifacts" / f"builder-{label}.prompt.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        found.append(fill(__name__, "builder-dispatch.md", header=text.split("\n\n", 1)[0], path=path) + "\n")
    return found


def task_steps(plan: list[Batch]) -> list[Step]:
    """One step per dispatched task, in spec order, keyed by its id and titled by its first line without label or markup."""
    found = []
    for _, chosen in plan:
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


def prepare_implement(root: Path, task_dir: Path, where: Literal["", "worktree", "here"] = "", branch: str = "", scope: list[str] | None = None) -> Prepared:
    """crew implement's setup in one call from the checkout `root`: the spec gate, the worker's checkout,
    mark-implementing, the builder prompts (only the tasks `scope` names, when given)."""
    task_dir, scope = task_dir.resolve(), scope or []
    step = "spec"
    try:
        spec, title = spec_gate(task_dir)
        plan, groups = plan_batches(spec, scope)
        step = "where"
        chosen = where or choose(root)[0]
        if chosen == "ask":
            raise StepFailed("where", 'ask once: "Use a worktree for this repo? Default: no", then pass --where', 1)
        if where:
            record(root, where, task_dir)
        step = "worktree"
        work_dir, branch = place(root, chosen, branch or spec_branch(spec), bool(branch), task_dir)
        step = "mark-implementing"
        mark_implementing(task_dir, branch, work_dir)
        dispatched = ",".join(ident for _, chosen_tasks in plan for ident, _, _ in chosen_tasks)
        append_metric(task_dir, f"implement_start tasks={dispatched}" if dispatched else "implement_start")  # the TUI's `tasks k/n`
        append_metric(task_dir, "stage_start stage=implement")
        step = "baseline"
        baseline = task_dir / "BASELINE.diff"
        if not baseline.is_file():
            baseline.write_text(output(work_dir, ["diff", "HEAD"]), encoding="utf-8")
        step = "memory"
        recalled, _ = memory_context("implement", title, spec_paths(spec, work_dir), root=work_dir)
        step = "dispatch"
        prompts = builder_prompts(task_dir, work_dir, recalled or "none", plan, scope, owned_criteria(spec, scope) if scope else [])
    except (GitError, OSError, ValueError) as error:
        raise StepFailed(step, str(error)) from error
    workers = f"{len(prompts)} builder prompt{'s' if len(prompts) != 1 else ''}, dispatched in order" if prompts else "no open task"
    atomic = "".join(f"; atomic: {group}" for group in groups)
    summary = f"prepare-implement: {branch} ({chosen}); {workers}{atomic}; write the lock at dispatch"
    return Prepared(str(work_dir), summary, prompts, task_steps(plan))
