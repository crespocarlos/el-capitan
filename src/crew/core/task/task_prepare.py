"""`crew-tool.py task-prepare implement`: crew-implement's setup before the builder, in one call.

In order: the spec gate and the batch plan, where the worker runs (`--where`, else the recorded or AGENTS.md choice),
the branch or worktree, `mark-implementing --branch --root`, the stage metrics, `BASELINE.diff`, memory, and the
builder prompts, returned (batches of `BATCH` over `BATCH_OVER` open tasks). No lock: the
orchestrator writes it at dispatch. Prints WORK_DIR and a summary; a failure names its step (1 user decision, else 2).
"""

from __future__ import annotations

import os
import re
from itertools import count
from pathlib import Path
from typing import Literal

from crew.core.task.api import Prepared, Step
from crew.core.task.task_gates import load_task, mark_implementing
from crew.core.task.task_guidance import collect, memory_context
from crew.core.task.task_guidance_kinds import render
from crew.core.task.task_progress import append_metric
from crew.core.task.task_state import LABEL, head, spec_branch, unresolved
from crew.core.task.task_worktree_cli import create, existing_worktree
from crew.core.task.task_worktrees import check, choose, record
from crew.lib.errors import StepFailed
from crew.lib.git import GitError, base_ref, fetch_remote, output, run_git

BATCH, BATCH_OVER = 6, 8
TASK_LINE = re.compile(r"^- \[([ xX])\] ")
Task = tuple[str, bool, str]  # id, done, the task's block
Batch = tuple[str, list[Task]]  # its TASK_RANGE value ("" for a run's only batch), its tasks
LABEL_TAIL = re.compile(r"^\**[:.]?\s*")  # what follows LABEL's id, stripped with it from a step title
STEP_MARKER = re.compile(r"^(?:\d+[).]|[-*])\s+")  # a template's `1)` or a nested list marker before the title
STEP_TITLE = 80  # the characters of a task's first line a progress step shows
ATOMIC_WORD = re.compile(r"\batomic\b", re.I)
RANGE = re.compile(r"(?<![\w.])(T?)(\d+(?:\.\d+)*[a-z]?)\s*(?:[-–—]|to)\s*(T?)(\d+(?:\.\d+)*[a-z]?)(?![\w.])")
MEMBER = re.compile(r"\b(T?\d+(?:\.\d+)*[a-z]?)\b")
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
    inside = False
    for line in spec.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Tasks"
            continue
        if not inside:
            continue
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


def atomic_groups(notes: list[str], ids: set[str], scope: set[str] | None = None) -> tuple[list[set[str]], list[str]]:
    """`(groups, warnings)`: the known task ids each `atomic` note joins, as pairs (`T4.6 and T4.6b`), ranges of whole
    ids (`4-6`, `T4–T6`) and lists (`3, 4 and 5`). A note naming an unknown task (`Tasks 4 and 5` in a dotted spec) or
    one known task warns and is not a group; one naming none is prose, as is a version span (`3.11–3.12`). A range
    between dotted `T` ids (`T4.6–T4.8`) stops the run (exit 1): its members cannot be read. With `scope`, a note
    naming no scoped id is skipped first."""
    groups, warnings = [], []
    for line in notes:
        if not ATOMIC_WORD.search(line):
            continue
        whole, dotted = [], []
        for ta, a, tb, b in RANGE.findall(line):
            if a.isdigit() and b.isdigit():
                whole.append((int(a), int(b)))
            elif ta or tb:
                dotted.append((numbers(a), numbers(b)))
        named = MEMBER.findall(RANGE.sub(" ", line))
        written = [name for name in named if name.startswith("T")]
        bare = [] if written or whole or dotted else named  # beside written ids or a range, bare numbers are prose (`2 PRs`)
        members = {f"T{n}" for a, b in whole for n in range(a, b + 1)} | set(written) | {f"T{name}" for name in bare}
        if scope is not None and not (members & scope or any(low <= numbers(s) <= high for s in scope for low, high in dotted)):
            continue
        if dotted:
            raise StepFailed("batches", f"cannot read the range in {line.strip()!r}: list the members, as in `> T4.6, T4.7 and T4.8 are atomic`", 1)
        unknown, known = sorted(members - ids), members & ids
        if unknown or len(known) == 1:
            said = f"names unknown {', '.join(unknown)}" if unknown else f"names one task, {next(iter(known))}"
            warnings.append(f"atomic note {line.strip()!r} {said}: not a group")
        elif known:
            groups.append(known)
    return groups, warnings


def batches(open_ids: list[str], groups: list[set[str]]) -> list[list[str]]:
    """One batch, or consecutive batches of at most `BATCH`, never ending inside a declared atomic group."""
    if len(open_ids) <= BATCH_OVER:
        return [open_ids]
    out, current = [], []
    for index, task in enumerate(open_ids):
        current.append(task)
        later = set(open_ids[index + 1 :])
        if len(current) >= BATCH and not any(task in group and group & later for group in groups):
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
            raise StepFailed("branch", "the spec has no `## Branch:`; pass --branch")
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
        raise StepFailed("branch", "the spec has no `## Branch:`; pass --branch")
    if "/" in base:
        fetch_remote(root, base.split("/", 1)[0], base.split("/", 1)[1])
    exists = run_git(root, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], check=False).returncode == 0
    output(root, ["switch", branch] if exists else ["switch", "-c", branch, base])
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
    said = [f"Guidance collected for: {', '.join(folders)}. For a file outside these, run `~/.agent/bin/crew-tool.py guidance --paths <file>`."]
    if ambiguous:
        said.append("Ambiguous, not collected: " + ", ".join(f"{name} ({count} files)" for name, count in sorted(ambiguous.items())) + ".")
    return render("builder", record["files"], paths, said)


def prompt(task_dir: Path, work_dir: Path, recalled: str, chosen: list[Task], span: str, scope: list[str]) -> str:
    header = [f"crew-task: {task_dir}"] + ([f"TASK_RANGE: {span}"] if span else [])
    guidance = guidance_for(work_dir, chosen)[0]
    return "\n".join(
        [
            *header,
            "",
            "Implement the tasks below as crew-builder: your agent definition owns the rules and the report.",
            "",
            f"TASK_DIR: {task_dir}",
            f"WORK_DIR: {work_dir}",
            f"SPEC: {task_dir / 'SPEC.md'}",
            *([f"SCOPE: {' '.join(scope)}"] if scope else []),
            f"RECALLED_PATTERNS: {recalled.strip() or 'none'}",
            "",
            "## Project guidance",
            "",
            guidance.rstrip() or "none",
            "",
            "## Tasks",
            "",
            *(block for _, _, block in chosen),
            "",
        ]
    )


def scoped(every: list[Task], notes: list[str], scope: list[str]) -> tuple[list[Task], list[str]]:
    """The open tasks whose ids (`T4.6`) `scope` names, in spec order, and the atomic notes' warnings; StepFailed
    naming an id that is not one, or an atomic group the scope holds only part of."""
    open_ids = [task for task, done, _ in every if not done]
    missing = [wanted for wanted in scope if wanted not in open_ids]
    if missing:
        raise StepFailed("tasks", f"no open task {', '.join(missing)} under ## Tasks; open: {', '.join(open_ids) or 'none'}")
    wanted = set(scope)
    groups, warnings = atomic_groups(notes, {task for task, _, _ in every}, wanted)
    for group in groups:
        split = [member for member in open_ids if member in group - wanted]
        if split:
            raise StepFailed("tasks", f"the scope splits an atomic group: add {', '.join(split)}", 1)
    return [item for item in every if item[0] in wanted], warnings


def plan_batches(spec: str, scope: list[str]) -> tuple[list[Batch], list[str]]:
    """Each batch's TASK_RANGE value ("" for the run's only batch) and its tasks, decided before anything is written: a
    refusal changes nothing; and the atomic notes' warnings. A scoped run is one batch of the tasks `scope` names (the
    `SCOPE` line), never part of an atomic group, so its report is the final one."""
    every, notes = tasks(spec)
    if scope:
        chosen, warnings = scoped(every, notes, scope)
        return [("", chosen)], warnings
    open_ids = [task for task, done, _ in every if not done]
    # groups matter only when the open tasks split into batches
    groups, warnings = atomic_groups(notes, {task for task, _, _ in every}) if len(open_ids) > BATCH_OVER else ([], [])
    plan = batches(open_ids, groups) if open_ids else []
    last = len(plan) - 1
    spans = ("" if len(plan) == 1 else f"{ids[0]}-{ids[-1]}" + (" final" if index == last else "") for index, ids in enumerate(plan))
    return [(span, [item for item in every if item[0] in ids]) for span, ids in zip(spans, plan, strict=True)], warnings


def builder_prompts(task_dir: Path, work_dir: Path, recalled: str, plan: list[Batch], scope: list[str]) -> list[str]:
    """Each batch's prompt, written to `artifacts/builder-<range>.prompt.md`, and the dispatch that points at it (the
    header lines the hooks read, then the file), in dispatch order; empty when no task is open. A prompt carries the
    guidance and memory, too large for a tool result."""
    found = []
    for span, chosen in plan:
        text = prompt(task_dir, work_dir, recalled, chosen, span, scope)
        label = span.split()[0] if span else "-".join(scope) or "all"
        path = task_dir / "artifacts" / f"builder-{label}.prompt.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        found.append(f"{text.split(chr(10) * 2, 1)[0]}\n\nYour prompt is the file {path}: read it in full and follow it.\n")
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
    """`(spec text, title)`; StepFailed unless the spec is APPROVED or IMPLEMENTING."""
    state = load_task(task_dir)
    if head(state) not in ("APPROVED", "IMPLEMENTING") or (head(state) == "APPROVED" and unresolved(state.text)):
        raise StepFailed("spec", f"status is {head(state) or 'unset'}; expected APPROVED or IMPLEMENTING, with no [NEEDS CLARIFICATION] left", 1)
    title = state.text.splitlines()[0].lstrip("#").strip() if state.text else ""
    return state.text, title


def prepare_implement(root: Path, task_dir: Path, where: Literal["", "worktree", "here"] = "", branch: str = "", scope: list[str] | None = None) -> Prepared:
    """crew implement's setup in one call from the checkout `root`: the spec gate, the worker's checkout,
    mark-implementing, the builder prompts (only the tasks `scope` names, when given)."""
    task_dir, scope = task_dir.resolve(), scope or []
    step = "spec"
    try:
        spec, title = spec_gate(task_dir)
        plan, warnings = plan_batches(spec, scope)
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
        append_metric(task_dir, "implement_start")
        append_metric(task_dir, "stage_start stage=implement")
        step = "baseline"
        baseline = task_dir / "BASELINE.diff"
        if not baseline.is_file():
            baseline.write_text(output(work_dir, ["diff", "HEAD"]), encoding="utf-8")
        step = "memory"
        recalled, _ = memory_context("implement", title, spec_paths(spec, work_dir), root=work_dir)
        step = "dispatch"
        prompts = builder_prompts(task_dir, work_dir, recalled or "none", plan, scope)
    except (GitError, OSError, ValueError) as error:
        raise StepFailed(step, str(error)) from error
    workers = f"{len(prompts)} builder prompt{'s' if len(prompts) != 1 else ''}, dispatched in order" if prompts else "no open task"
    warned = "".join(f"; warning: {line}" for line in warnings)
    summary = f"prepare-implement: {branch} ({chosen}); {workers}; write the lock at dispatch{warned}"
    return Prepared(str(work_dir), summary, prompts, task_steps(plan))
