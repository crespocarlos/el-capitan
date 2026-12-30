"""`elcap tool review-prepare`: a review's setup in one call, for every mode.

In order: the review directory; in self, changes and PR mode the diff (`diff.patch`, `paths.txt`, the hunk
artifacts, PR head files under `head/`); `agent-context.json`, `mem.md` and `outcomes.md`; `select`; and `assemble.json` (code modes).
Returns the directory, a summary line, the paths, hunks, memory, lenses and spine flag the questions are written from,
and the next call; a failure names its step (exit 1 nothing to review, else 2).
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path

from core.repo.guidance import collect, memory_context
from core.review import review_personas as registry
from core.review import review_vocabulary as tier
from core.review.assemble_inputs import SOURCE_FILE, RunConfig, mode_text
from core.review.review_context import head_listing, head_step
from core.review.review_head import MAX_FILE_BYTES, pr_checkout, pr_head, pr_remote, probe_target
from core.review.review_hunks import changed_text, check_diff, package_diff, write_hunks
from core.review.review_layers import write_one_layer
from core.review.review_records import append_run, ledger_target
from core.review.review_status import REVIEW_FILE
from core.review.review_vocabulary import CODE_MODES, QUESTIONS_MAX, QUESTIONS_MIN, Mode, architecture_lines, is_prompt_path, mode_arg, selected
from core.review.review_workspace import (
    PR_CONTRACT_FILE,
    changed_since,
    claim,
    finished_prior,
    lasting_base,
    manifest,
    note_run,
    prior_review_dir,
    read,
    repo_name,
    review_dir,
    unchanged_since,
    write,
    write_prior_outcomes,
)
from lib.cli import StepFailed, ToolError, checkout_root
from lib.git import GitError, base_ref, current_branch, fork_point, head_sha, merge_base, output, run_git
from lib.github import gh, gh_message
from lib.markdown import headings

SPINE_FILES, SPINE_LINES = 30, 1500
HUNK_LINES, HUNKS_LINES = 40, 400  # the changed lines `Prepared.hunks` carries per hunk, and in all
# Untracked files whose name says secret: never copied into a diff that every persona package carries.
SECRET_NAMES = (".env*", "*.pem", "*.key", "id_rsa*", "*.p12", "credentials*")


@dataclass(frozen=True)
class Request:
    """What `review_prepare` was asked: its parameters, read by every step."""

    mode: str
    base: str
    root: Path | None
    pr: int
    repo: str
    paths: list[str]
    query: str
    contract: bool
    compat: bool
    spec: str = ""
    idea: str = ""
    full: bool = False


def held_back(root: Path, path: str) -> bool:
    """An untracked file the self diff leaves out: a secret-shaped name, or more than `MAX_FILE_BYTES`."""
    if any(fnmatch.fnmatch(Path(path).name, pattern) for pattern in SECRET_NAMES):
        return True
    try:
        return (root / path).stat().st_size > MAX_FILE_BYTES
    except OSError:
        return False


def self_diff(root: Path, base: str) -> tuple[str, list[str]]:
    """`base` (default: the fork point) against the working tree, untracked files included, as one patch; plus the
    untracked files held back. A builder's new files are untracked, so they must be reviewed."""
    start = merge_base(root, base) if base else fork_point(root, base_ref(root))
    patch, skipped = output(root, ["diff", start]), []
    for path in output(root, ["ls-files", "--others", "--exclude-standard", "-z"]).split("\0"):
        if not path:
            continue
        if held_back(root, path):
            skipped.append(path)
            continue
        added = run_git(root, ["diff", "--no-index", "--", "/dev/null", path], check=False)
        if added.returncode not in (0, 1):
            raise GitError(added.stderr.strip() or f"cannot diff untracked {path}")
        patch += added.stdout
    return patch, skipped


def read_diff(mode: str, root: Path | None, args: Request) -> tuple[str, list[str]]:
    if mode == Mode.PR:
        result = gh("pr", "diff", str(args.pr), "--repo", args.repo, cwd=None)
        if result.returncode:
            raise RuntimeError(gh_message(result))
        return result.stdout, []
    if root is None:
        raise ValueError("not in a git checkout; pass --root <checkout>")
    return self_diff(root, args.base) if mode == Mode.SELF else (output(root, ["diff", "--cached"]), [])


def diff_step(chosen: Path, mode: str, root: Path | None, args: Request, parts: list[str]) -> dict:
    """Write `diff.patch`, `paths.txt` and the hunk artifacts; return the parsed diff."""
    text, skipped = read_diff(mode, root, args)
    if skipped:
        parts.append(f"untracked files not reviewed (secret-shaped or over 256 KiB): {', '.join(skipped)}; `git add -N <path>` reviews one")
    (chosen / "diff.patch").write_text(text, encoding="utf-8")
    try:
        parsed = check_diff(text, "the diff")
    except ValueError as error:
        raise ToolError("nothing_to_review", f"diff: {error}; nothing to review", "diff", "change something, or pass base for a stacked branch") from error
    write_hunks(parsed, chosen, package_diff(text, parsed))
    (chosen / "paths.txt").write_text("".join(f"{e['path']}\n" for e in parsed["files"]), encoding="utf-8")
    return parsed


def diff_size(parsed: dict) -> tuple[int, int]:
    """A parsed diff's files and changed lines: what the size gate and the light tier both measure."""
    return len(parsed["files"]), sum(h["additions"] + h["deletions"] for h in parsed["hunks"])


def size_gate(parsed: dict) -> str:
    files, lines = diff_size(parsed)
    if files > SPINE_FILES or lines > SPINE_LINES:
        return ""  # the orchestrator passes the spine strategy to `review_dispatch`
    return f"Size gate: full diff — {files} files, {lines} changed lines"


def guidance_root(mode: str, root: Path | None, repo: str) -> tuple[Path | None, str, str]:
    """The checkout guidance is read from (in PR mode only one with a remote of the PR's repository, a fork's by name
    included), why none, and in PR mode the remote naming that repository exactly ("" for a fork's)."""
    if root is None:
        return None, "no local checkout: the packages carry no guidance", ""
    if mode != Mode.PR:
        return root, "", ""
    remote, exact = pr_remote(root, repo)
    if not remote:
        return None, f"{root} has no remote of {repo}: the packages carry no guidance", ""
    return root, "", remote if exact else ""


def context_step(chosen: Path, paths: list[str], args: Request, found: dict) -> tuple[list[str], str, str]:
    """`agent-context.json`, `mem.md` and in PR mode where finish may probe (`probe_target`, from the PR `found`) and the
    PR's own contract (`pr-contract.md`); returns the notes a gap leaves, the memory text and the guidance checkout."""
    notes = []
    checkout, note, remote = guidance_root(args.mode, args.root, args.repo)
    record = {"files": {}, "targets": []}
    if checkout is not None:
        record = collect(checkout, [checkout / p for p in paths] or [checkout])
    elif note:
        notes.append(note)
        note_run(chosen, guidance_withheld=note)
    if args.mode == Mode.PR:
        note_run(chosen, pr=args.pr, **probe_target(args.repo, found, str(checkout or ""), remote))
        (chosen / PR_CONTRACT_FILE).write_text(found["contract"], encoding="utf-8")
    (chosen / "agent-context.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    text, reason = memory_context("review", args.query, paths, repo=args.repo or None, root=args.root)
    if text is None:
        notes.append(f"memory unavailable ({reason})")
    else:
        (chosen / "mem.md").write_text(text, encoding="utf-8")
    write_prior_outcomes(chosen, args.repo, args.root, paths, round_repeated=args.mode != Mode.PR)
    return notes, text or "", str(checkout or "")


def mode_block(mode: str, root: Path | None, args: Request, head: str) -> str:
    start = f"the merge base with {args.base}" if args.base else "the fork point"
    sources: dict[str, str] = {
        Mode.SELF: f"Self review of {root}: {start} against the working tree, untracked files included.",
        Mode.CHANGES: f"Changes review of {root}: the staged diff.",
        Mode.PR: f"PR review of #{args.pr} in {args.repo} at head {head[:7]}, read only at that SHA.",
    }
    return mode_text(f"{sources[mode]}\n\n")


def skeleton(mode: str, root: Path | None, parsed: dict, extra: dict) -> RunConfig:
    """`assemble.json` as prepared: the facts; `review_dispatch` adds the lenses, their questions and a spine size gate."""
    config = RunConfig(mode=extra["mode"], mode_kind=mode, size_gate=size_gate(parsed))
    if mode == Mode.PR:
        config.servers_root = extra.get("checkout") or ""
        return config
    config.repo = str(root)
    config.prompt_files = [e["path"] for e in parsed["files"] if is_prompt_path(e["path"]) and (Path(str(root)) / e["path"]).is_file()]
    config.prior_review_dir = extra.get("prior") or ""
    config.spec = extra.get("spec") or ""
    return config


def prior_step(chosen: Path, root: Path, args: Request, paths: list[str], parts: list[str]) -> str | None:
    """Write this round's manifest, with the commit it was taken on (`head`, absent on a branch with no commit yet),
    so a later replay can rebuild the reviewed tree, and its branch (absent when detached) and `base` (absent for a
    review of the staged files, which is not one of the whole branch), so `not_reviewed` can tell what changed since;
    the earlier round's directory, with how many files it saw unchanged in `parts`."""
    staged = args.mode == Mode.CHANGES
    current = manifest(root, paths, staged=staged) | ({} if staged else {"base": lasting_base(root, args.base)})
    with contextlib.suppress(GitError):  # an unborn branch: the blob ids alone describe the tree
        current["head"] = head_sha(root)
    with contextlib.suppress(GitError):
        current["branch"] = current_branch(root)
    write(chosen, current)
    previous = prior_review_dir(chosen)
    if previous is None:
        return None
    same = unchanged_since(root, current, read(previous) or {})
    parts.append(f"prior round {previous.name}: {len(same)} of {len(paths)} files unchanged")
    return str(previous)


def next_call(chosen: Path, spine: bool, pr: bool) -> str:
    """The dispatch call the orchestrator makes next, its arguments named."""
    gate = (', size_gate="<the spine size-gate line>"' if spine else "") + (", excerpts=[{path, start, end, reason}, ...]" if pr else "")
    asked = f'{{"<lens>": [{QUESTIONS_MIN} to {QUESTIONS_MAX} questions], ...}}'
    return f'review_dispatch(review_dir="{chosen}", questions={asked}{gate}): one key per lens you dispatch, every recommended one included'


def run_steps(args: Request, root: Path | None) -> Prepared:
    mode, pr = args.mode, args.mode == Mode.PR
    if pr and not (args.pr and "/" in args.repo):
        raise StepFailed("arguments", "PR mode needs --pr N and --repo OWNER/REPO")
    name = repo_name(args.repo) if pr or root is None else root.name
    step = "review-dir"
    target = ledger_target(None if pr else root, args.repo, args.pr)
    try:
        chosen = review_dir(name)
        claim(chosen, mode, name, target)
        parsed, extra, parts, found = {"files": [], "hunks": []}, {}, [], {"sha": ""}
        if pr:
            step = "head"
            found = pr_head(args.repo, args.pr)
        if mode in CODE_MODES:
            step = "diff"
            parsed = diff_step(chosen, mode, root, args, parts)
        if pr:
            step = "head"
            moved = pr_head(args.repo, args.pr)["sha"]
            if moved != found["sha"]:
                raise StepFailed(step, f"the PR moved from {found['sha'][:7]} to {moved[:7]} during prepare; rerun")
        paths = [e["path"] for e in parsed["files"]] or list(args.paths)
        if mode in (Mode.SELF, Mode.CHANGES):
            step = "prior-review"
            extra["prior"] = prior_step(chosen, root, args, paths, parts)
        if pr:
            step = "head"
            parts += head_step(chosen / "head", found, paths)
        step = "context"
        notes, memory, extra["checkout"] = context_step(chosen, paths, args, found)
        step = "select"
        recommended, light, why = select_step(args, paths, parsed, extra["checkout"], notes, chosen, target)
        personas, step, spine, follow, source = sorted(recommended), "assemble.json", False, "", ""
        if mode in CODE_MODES:
            extra["mode"], extra["spec"] = mode_block(mode, root, args, found["sha"]), code_spec(args.spec)
            config = skeleton(mode, root, parsed, extra)
            parts.insert(0, f"{len(parsed['files'])} files, {len(parsed['hunks'])} hunks; {config.size_gate or 'size gate: spine strategy'}")
            write_one_layer(chosen)
            spine, follow = not config.size_gate, next_call(chosen, not config.size_gate, pr)
        else:
            mode_line, source = source_step(chosen, mode, args)
            config = RunConfig(mode=mode_text(f"{mode_line}\n"), mode_kind=mode, repo=str(root or ""))
            follow = next_call(chosen, False, False)
        config.light, config.required = light, personas if light else required_lenses(mode, personas)
        (chosen / "assemble.json").write_text(json.dumps(config.to_json(), indent=2) + "\n", encoding="utf-8")
    except (GitError, RuntimeError, ValueError, OSError) as error:
        raise StepFailed(step, str(error)) from error
    line = "; ".join([f"prepare: {mode}", *parts[:1], f"recommended: {' '.join(personas)}", *parts[1:], *notes])
    note_run(chosen, recommended=recommended, summary=line)  # without the tier, which is the run config's: dispatch may leave it
    tiered = f"; {light} ({tier.FULL_ASK})" if light else f"; {why}" if why else ""
    return Prepared(str(chosen), line + tiered, paths, *hunk_records(parsed), memory, personas, spine, follow, head_listing(chosen), source)


def required_lenses(mode: str, personas: list[str]) -> list[str]:
    """The lenses dispatch refuses to go without: the mode's base lenses, and a full review's `full` lenses."""
    base = list(selected(mode, [], False, False))
    return base + [name for name in personas if name in registry.FULL and name not in base]


def code_spec(spec: str) -> str:
    """The resolved spec a code-mode review attaches to each package, "" for none; StepFailed for a path that is no file."""
    if not spec:
        return ""
    if not Path(spec).is_file():
        raise StepFailed("arguments", f"spec={spec} is not a file")
    return str(Path(spec).resolve())


def round_delta(chosen: Path, root: Path, parsed: dict, target: str) -> tuple[dict, str] | None:
    """A follow-up round's change: of the branch's change `parsed`, the files whose content differs from what the
    newest finished review of the same `target` read, with their hunks, and that review's run name; None for a first
    review."""
    prior = finished_prior(chosen, target, REVIEW_FILE)
    if prior is None:
        return None
    moved = set(changed_since(root, prior, [entry["path"] for entry in parsed["files"]]))
    files = [entry for entry in parsed["files"] if entry["path"] in moved]
    return {"files": files, "hunks": [hunk for hunk in parsed["hunks"] if hunk["file"] in moved]}, prior.name


def drift_reason(chosen: Path, root: Path, parsed: dict, target: str) -> str:
    """Why a light follow-up round is not light, else "": the branch's change `parsed` since the newest finished review
    of `target` that did not run light (the whole change when none did) exceeds `DRIFT_FACTOR` times the light
    limits, so rounds of small deltas cannot add up to a change no full review read."""
    prior = finished_prior(chosen, target, REVIEW_FILE, full_only=True)
    moved = {entry["path"] for entry in parsed["files"]}
    if prior is not None:
        moved = set(changed_since(root, prior, sorted(moved)))
    files = len(moved)
    lines = sum(h["additions"] + h["deletions"] for h in parsed["hunks"] if h["file"] in moved)
    if files <= tier.LIGHT_FILES * tier.DRIFT_FACTOR and lines <= tier.LIGHT_LINES * tier.DRIFT_FACTOR:
        return ""
    return f"{files} files, {lines} changed lines since " + (f"last full review {prior.name}" if prior else "the fork point")


def select_step(args: Request, paths: list[str], parsed: dict, checkout: str, notes: list[str], chosen: Path, target: str) -> tuple[dict[str, str], str, str]:
    """The lenses the change requires, each with why (`checkout`'s `architecture` setting, else HOME's), and the light
    tier's two reasons, measured on the branch's change, or, when that is over the limits and a finished review of the
    same target exists, on what changed since it (`round_delta`); a full code review (`full_reason`) adds the `full`
    lenses; an invalid setting adds its note to `notes`."""
    root = Path(checkout) if checkout else None
    lines, invalid = architecture_lines(root, Path.home())
    lenses = selected(args.mode, paths, args.contract, args.compat, changed_text(parsed), lines)
    unmeasured, since, drift = "", "", ""
    if root is not None and args.mode == Mode.CHANGES:
        try:
            parsed = check_diff(self_diff(root, args.base)[0], "the branch's change")
        except (GitError, ValueError) as error:
            unmeasured = f"the branch's change could not be measured ({error})"
    whole = [path for entry in parsed["files"] for path in (entry["path"], entry["oldPath"])]  # the branch's, before a round narrows it
    files, size = diff_size(parsed)
    over = files > tier.LIGHT_FILES or size > tier.LIGHT_LINES
    measurable = not unmeasured and args.mode in tier.LIGHT_MODES
    if over and measurable and root is not None and (delta := round_delta(chosen, root, parsed, target)) is not None:
        drift = drift_reason(chosen, root, parsed, target)
        parsed, since = delta
        delta_paths = [entry["path"] for entry in parsed["files"]]
        lenses = selected(args.mode, delta_paths, args.contract, args.compat, changed_text(parsed), lines)
    if args.spec and args.mode in CODE_MODES:  # a spec attached to a code review is a contract to check it against
        lenses = {**lenses, **{lens.name: "spec=" for lens in registry.ALL if lens.contract and lens.name not in lenses}}
    patterns, problem = tier.full_review_paths(root)
    full = tier.full_reason(args.full, problem, patterns, whole) if args.mode in CODE_MODES else ""
    if full:
        lenses = {**lenses, **{name: full for name in registry.FULL if name not in lenses}}
    elif args.mode in CODE_MODES and root is None:
        notes.append(tier.UNREAD_FULL_REVIEW)
    light, why = ("", unmeasured) if unmeasured else tier.light_tier(args.mode, lenses, diff_size(parsed), full, since, drift)
    notes += [note for note in (invalid, problem) if note and note not in full]  # once: the `full:` reason may state it
    label = f"full: {full}" if full else f"not light: {why}" if why else ""
    return ({str(tier.LIGHT_LENS): light} if light else lenses), light, label


def source_step(chosen: Path, mode: str, args: Request) -> tuple[str, str]:
    """Write the reviewed spec or idea to `SOURCE_FILE`; the mode line, and what the questions are written from (the
    spec's headings, or the idea text)."""
    if mode == Mode.IDEA:
        if not args.idea.strip():
            raise StepFailed("arguments", "idea mode needs idea=<the idea text>")
        text, mode_line = args.idea.strip() + "\n", "Idea review: the idea under review is below."
    else:
        path = Path(args.spec)
        if not args.spec or not path.is_file():
            raise StepFailed("arguments", "spec mode needs spec=<the spec's path>")
        text, mode_line = path.read_text(encoding="utf-8"), f"Spec review of {path}: the whole spec is below."
    (chosen / SOURCE_FILE).write_text(text, encoding="utf-8")
    return mode_line, text.strip() if mode == Mode.IDEA else "\n".join(headings(text))


def hunk_records(parsed: dict) -> tuple[list[dict], bool]:
    """Each hunk's id, file, header and changed text (`HUNK_LINES` each, `HUNKS_LINES` in all), and whether any was cut."""
    files = {hunk_id: entry for entry in parsed["files"] for hunk_id in entry["hunkIds"]}
    records, budget, cut = [], HUNKS_LINES, False
    for hunk in parsed["hunks"]:
        lines = [f"{line['t']}{line['s']}" for line in hunk.get("lines") or []]
        entry = files.get(hunk["id"], {})
        header, file = f"{hunk['header']} {hunk['context']}".strip(), entry.get("path", "")
        if entry.get("byName"):  # generated by name (a snapshot, a lockfile): one line can outweigh every other hunk
            records.append({"id": hunk["id"], "file": file, "header": header, "text": f"(generated: {len(lines)} changed lines, not shown)"})
            continue
        shown = lines[: min(HUNK_LINES, budget)]
        budget, cut = budget - len(shown), cut or len(shown) < len(lines)
        records.append({"id": hunk["id"], "file": file, "header": header, "text": "\n".join(shown)})
    return records, cut


@dataclass
class Prepared:
    """The review directory, a summary line, the facts the lens questions are written from, and the next call."""

    review_dir: str
    summary: str
    paths: list[str]
    hunks: list[dict]  # each hunk's id, file, header and changed text
    truncated: bool  # a hunk's text was cut at HUNK_LINES or HUNKS_LINES
    memory: str
    recommended: list[str]
    spine: bool  # the diff is spine-sized: dispatch takes the spine size-gate line
    next: str
    head_files: list[str] = field(default_factory=list)  # PR mode: `<path> (<n> lines)`, what excerpts may span
    source: str = ""  # spec mode: the spec's headings; idea mode: the idea text


def review_prepare(
    mode: Mode,
    root: str,
    base: str = "",
    pr: int = 0,
    repo: str = "",
    paths: list[str] | None = None,
    query: str = "",
    contract: bool = False,
    compat: bool = False,
    spec: str = "",
    idea: str = "",
    full: bool = False,
) -> Prepared:
    """A review's setup in one call: directory, diff, hunks, guidance, memory, persona selection, assemble.json.

    Args:
        mode: self, changes, pr, spec or idea (`auto` modifiers accepted)
        root: the reviewed checkout; PR mode ignores it
        base: self mode: diff from merge-base(BASE, HEAD) (default: the fork point from the default branch)
        pr: PR mode: the PR number
        repo: PR mode: OWNER/REPO
        paths: spec and idea: the related paths guidance is read for
        contract: a spec or PR contract supplies acceptance criteria (adds the acceptance lens)
        compat: the change alters behavior an existing consumer relies on
        query: the memory query, such as the spec or PR title
        spec: spec mode: the spec's path
        idea: idea mode: the idea text under review
        full: a code review: add attack, never the light tier (`elcap review --full`)
    """
    chosen = mode_arg(mode)
    if chosen not in Mode:
        raise StepFailed("arguments", f"unknown mode {mode!r}")
    top = pr_checkout(root) if chosen == Mode.PR else checkout_root(root)  # the one refusal without a checkout
    args = Request(chosen, base, top, pr, repo, paths or [], query, contract, compat, spec, idea, full)
    prepared = run_steps(args, top)
    target = ledger_target(None if chosen == Mode.PR else top, repo, pr)  # PR mode has a checkout too; its key is repo#pr
    local = {"checkout": str(top.resolve())} if chosen == Mode.PR and top is not None else {}  # kept from personas (`pr-review-reads`)
    append_run(str(Path(prepared.review_dir).resolve()), "start", kind="review", mode=args.mode, target=target, **local)
    return prepared
