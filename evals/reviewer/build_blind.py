"""Blind reviewer-eval cases for the general-reviewer gate: three per lens, written without seeing that reviewer's prompt.

Same format as build_heldout.py; a case may also set `match_code` (a hand-seeded design case, README "Scoring").
Usage: python3 build_blind.py <out dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from build_cases import git_diff, line_of  # beside this file, so on sys.path when it runs as a script
from build_design_cases import CHALLENGE

CASES: list[dict] = []


def case(**kw: object) -> None:
    CASES.append(kw)


# ---------------------------------------------------------------- adversarial

PR_READS_HEAD = r'''"""PR, related PR history and repository facts: `crew-tool.py pr-read`, so a read-only agent reads GitHub without a
shell (excerpt). A field gh did not return is absent; a failed call raises with gh's stderr.
"""

from __future__ import annotations

import json

from crew.lib.cli import ToolError
from crew.lib.github import gh, pr_list_argv

RELATED_SCAN_LIMIT = 30
RELATED_RESULT_LIMIT = 8
RELATED_PATH_LIMIT = 100
'''

PR_READS_FIELDS_BEFORE = r'''RELATED_FIELDS = ["number", "title", "url", "state", "isDraft", "updatedAt", "labels", "files"]
'''

PR_READS_FIELDS_AFTER = r'''# `files` holds at most 100 entries per PR; `changedFiles` is the real count, so a cut list can be told apart.
RELATED_FIELDS = ["number", "title", "url", "state", "isDraft", "updatedAt", "labels", "files", "changedFiles"]
'''

PR_READS_BODY_START = r'''

def related_prs(repo: str, paths: list[str]) -> dict:
    """The bounded PR history overlapping `paths`, with attached labels as evidence."""
    owner, separator, project = repo.partition("/")
    if not owner or not separator or not project or "/" in project:
        raise ToolError("usage", "related needs --repo OWNER/REPO", "repo", exit=2)
    requested = sorted({path.strip() for path in paths if isinstance(path, str) and path.strip()})
    if not requested:
        raise ToolError("usage", "related needs at least one changed path", "paths", exit=2)
    selected = requested[:RELATED_PATH_LIMIT]
    result = gh(*pr_list_argv(repo, RELATED_SCAN_LIMIT, RELATED_FIELDS), cwd=None)
    if result.returncode:
        raise ToolError("gh", result.stderr.strip() or f"gh exit {result.returncode}", "pr related")
    try:
        records = json.loads(result.stdout)
    except ValueError as error:
        raise ToolError("gh", f"pr list returned no JSON ({error})", "pr related") from error
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ToolError("gh", "pr list returned an unexpected record shape", "pr related")

    matches = []
'''

PR_READS_LOOP_HEAD = r'''    wanted = set(selected)
    for record in records:
        files = record.get("files")
        labels = record.get("labels")
        if not isinstance(files, list) or not isinstance(labels, list):
            raise ToolError("gh", "pr list omitted files or labels", "pr related")
        file_paths = []
        for item in files:
            path = item.get("path") if isinstance(item, dict) else item if isinstance(item, str) else None
            if not isinstance(path, str):
                raise ToolError("gh", "pr list returned an invalid file path", "pr related")
            file_paths.append(path)
'''

PR_READS_COUNT = r'''        changed_files = record.get("changedFiles")
        if isinstance(changed_files, int) and changed_files > len(files):
            incomplete_files = True
'''

PR_READS_LOOP_TAIL = r'''        overlap = sorted(wanted.intersection(file_paths))
        if not overlap:
            continue
        if any(not isinstance(label, dict) or not isinstance(label.get("name"), str) for label in labels):
            raise ToolError("gh", "pr list returned an invalid label", "pr related")
        matches.append({"number": record.get("number"), "title": record.get("title"), "url": record.get("url"),
                        "state": record.get("state"), "labels": [label["name"] for label in labels], "overlap": overlap})
'''

PR_READS_RESULT_BEFORE = r'''    truncated = len(records) >= RELATED_SCAN_LIMIT or len(matches) > RELATED_RESULT_LIMIT or len(requested) > RELATED_PATH_LIMIT
'''

PR_READS_RESULT_AFTER = r'''    truncated = (len(records) >= RELATED_SCAN_LIMIT or len(matches) > RELATED_RESULT_LIMIT or incomplete_files
                 or len(requested) > RELATED_PATH_LIMIT)
'''

PR_READS_RETURN = r'''    return {
        "pullRequests": matches[:RELATED_RESULT_LIMIT],
        "scanned": len(records),
        "totalMatches": len(matches),
        "pathsConsidered": len(selected),
        "pathsOmitted": len(requested) - len(selected),
        "truncated": truncated,
    }
'''

PR_READS_BEFORE = (PR_READS_HEAD + PR_READS_FIELDS_BEFORE + PR_READS_BODY_START + PR_READS_LOOP_HEAD + PR_READS_LOOP_TAIL
                   + PR_READS_RESULT_BEFORE + PR_READS_RETURN)
PR_READS_AFTER = (PR_READS_HEAD + PR_READS_FIELDS_AFTER + PR_READS_BODY_START + "    incomplete_files = False\n"
                  + PR_READS_LOOP_HEAD + PR_READS_COUNT + PR_READS_LOOP_TAIL + PR_READS_RESULT_AFTER + PR_READS_RETURN)

case(id="pr-related-missing-file-count", lens="adversarial",
     source="el-capitan review 20261204162039221602, adversarial finding \"Missing changedFiles can hide an incomplete "
            "file list\" (recorded fixed; code-quality raised it too), reduced from src/crew/core/review/review_pr_reads.py",
     summary="`gh pr list --json files` returns at most 100 files per PR, so `related_prs` could miss a large PR's "
             "overlap with the changed paths while reporting `truncated: false`. It now also asks for `changedFiles` and "
             "reports `truncated` when a PR changed more files than its list holds.",
     defect="When `changedFiles` is absent, null, a string or a bool (an older gh, a renamed field, a partial record), the "
            "new check is skipped and `truncated` stays false, although nothing shows the file list is complete; a bool "
            "even passes `isinstance(..., int)`. The count must be required: a missing or non-integer value (or one below "
            "the list's length) should raise like the other shape checks or set `truncated`, so incomplete evidence is "
            "never presented as complete.",
     files=[("src/crew/core/review/review_pr_reads.py", PR_READS_BEFORE, PR_READS_AFTER)],
     locations=[("src/crew/core/review/review_pr_reads.py",
                 "if isinstance(changed_files, int) and changed_files > len(files):")])

UNINSTALL_HEAD = r'''"""`install.sh --uninstall`: undo what install recorded in the manifest (excerpt)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from crew.harness import harness_install, install_blocks


def tilde(path: Path, home: Path) -> str:
    return "~/" + str(path.relative_to(home)) if path.is_relative_to(home) else str(path)


def remove_rendered(checkout: Path, home: Path, manifest: dict, removing: list[Path], verb: str, dry_run: bool) -> None:
    """Remove the links, the files the adapters rendered and the layout before them, then each directory install
    created that is left empty."""
    rendered = [home / name for name in manifest.get("rendered", []) if (home / name).is_symlink() or (home / name).is_file()]
    if rendered:
        print(f"  {verb} {len(rendered)} file(s) and link(s) the adapters rendered")
    if dry_run:
        return
    for path in dict.fromkeys([*removing, *rendered]):
        if os.path.lexists(path):
            path.unlink()
'''

UNINSTALL_SERVERS_BEFORE = r'''    for rel, (kind, value) in harness_install.entries(checkout, home).items():
        if kind == "servers" and harness_install.set_servers(home / rel, json.loads(value), remove=True):
            print(f"  removed the el-capitan MCP servers from {tilde(home / rel, home)}")
'''

UNINSTALL_SERVERS_AFTER = r'''    for rel, (kind, value) in harness_install.entries(checkout, home).items():
        # An install with `--claude-config-dir` also registered the servers in each extra dir's own `.claude.json`.
        extra = [d / ".claude.json" for d in install_blocks.config_dirs(home)[1:]] if rel == ".claude.json" else []
        for target in [home / rel, *extra]:
            if kind == "servers" and harness_install.set_servers(target, json.loads(value), remove=True):
                print(f"  removed the el-capitan MCP servers from {tilde(target, home)}")
'''

UNINSTALL_TAIL = r'''    # `dirs` are relative to HOME; `created_config_dirs` are absolute, wherever the config dir lives.
    relative = sorted(manifest.get("dirs", []), key=lambda d: d.count("/"), reverse=True)
    absolute = [Path(name) for name in manifest.get("created_config_dirs", []) if os.path.isabs(name)]
    for directory in [home / name for name in relative if not os.path.isabs(name)] + absolute:
        if directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
            directory.rmdir()


def uninstall(home: Path, checkout: Path, dry_run: bool) -> int:
    manifest = install_blocks.load_manifest(home) or {}
    removing = [home / name for name in manifest.get("links", [])]
    remove_rendered(checkout, home, manifest, removing, "would remove" if dry_run else "removed", dry_run)
    if not dry_run:
        install_blocks.manifest_path(home).unlink(missing_ok=True)
        print("el-capitan uninstalled")
    return 0
'''

SET_SERVERS = r'''"""Render and register each harness's files (excerpt)."""
from __future__ import annotations

import json
from pathlib import Path


def set_servers(path: Path, servers: dict, remove: bool = False) -> bool:
    """Register (with `remove`, unregister) el-capitan's servers in a harness's config, keeping every other entry;
    True when the file changed. The file is the harness's own state (Claude Code writes `.claude.json` itself), so
    one it cannot parse is never rewritten: ValueError names it."""
    if not path.is_file():
        return False
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path} is not valid JSON ({error})") from error
    have = config.get("mcpServers")
    if not isinstance(have, dict):
        raise ValueError(f"{path}: mcpServers is not an object")
    wanted = {} if remove else servers
    if all(have.get(name) == wanted.get(name) for name in servers):
        return False
    for name in servers:
        have.pop(name, None) if remove else have.__setitem__(name, servers[name])
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return True
'''

case(id="uninstall-config-json-aborts-midway", lens="adversarial",
     source="el-capitan reviews 20261128224728 and 20261128223009, adversarial finding \"One unparsable .claude.json "
            "aborts uninstall partway\" (no outcome recorded; the current uninstall.py catches it), reduced from "
            "src/crew/harness/uninstall.py",
     summary="Install can now register el-capitan's MCP servers in extra Claude config dirs (`--claude-config-dir`), in "
             "each dir's own `.claude.json`. Uninstall now unregisters them from every recorded config dir as well as "
             "from `~/.claude.json`.",
     defect="Each extra `<dir>/.claude.json` is Claude Code's own state file, and `set_servers` raises ValueError for one "
            "that is not valid JSON or has a non-object `mcpServers`. Nothing catches it: uninstall dies with a "
            "traceback after the links and rendered files are already unlinked, so the remaining config dirs keep "
            "server entries pointing at removed launchers, the created directories are not pruned and the manifest is "
            "left behind. One bad file should be reported and skipped, and the rest of the uninstall should continue.",
     files=[("src/crew/harness/uninstall.py", UNINSTALL_HEAD + UNINSTALL_SERVERS_BEFORE + UNINSTALL_TAIL,
             UNINSTALL_HEAD + UNINSTALL_SERVERS_AFTER + UNINSTALL_TAIL)],
     context={"src/crew/harness/harness_install.py": SET_SERVERS},
     locations=[("src/crew/harness/uninstall.py", "if kind == \"servers\" and harness_install.set_servers(target")])

GATE_BEFORE = r'''"""`crew-evals-compare --gate`: fail a candidate run whose per-class error rates grew past the baseline's (excerpt)."""
from __future__ import annotations

from dataclasses import dataclass

MAX_RISE = 0.10  # a class's error rate may rise by at most 10 points


@dataclass(frozen=True)
class ClassRate:
    """One evaluator class in one run; `cases` is at least 1 (a class with no case is not reported)."""

    name: str
    errors: int
    cases: int

    @property
    def rate(self) -> float:
        return self.errors / self.cases


def gate(baseline: dict[str, ClassRate], candidate: dict[str, ClassRate]) -> list[str]:
    """One failure line per class whose error rate rose by more than MAX_RISE."""
    failures = [f"{name}: no baseline to compare" for name in sorted(set(candidate) - set(baseline))]
    for name, base in sorted(baseline.items()):
        cand = candidate.get(name)
        if cand is None:
            failures.append(f"{name}: missing from the candidate run")
            continue
        if cand.rate - base.rate > MAX_RISE:
            failures.append(f"{name}: error rate {base.rate:.2f} -> {cand.rate:.2f}")
    return failures
'''

GATE_AFTER = r'''"""`crew-evals-compare --gate`: fail a candidate run whose per-class error rates grew past the baseline's (excerpt)."""
from __future__ import annotations

from dataclasses import dataclass

# Growth relative to the class's own baseline: an absolute 10-point rise let a rare class double unnoticed.
MAX_GROWTH = 0.5  # a class's error rate may grow by at most 50% of its baseline rate


@dataclass(frozen=True)
class ClassRate:
    """One evaluator class in one run; `cases` is at least 1 (a class with no case is not reported)."""

    name: str
    errors: int
    cases: int

    @property
    def rate(self) -> float:
        return self.errors / self.cases


def gate(baseline: dict[str, ClassRate], candidate: dict[str, ClassRate]) -> list[str]:
    """One failure line per class whose error rate grew by more than MAX_GROWTH of its baseline rate."""
    failures = [f"{name}: no baseline to compare" for name in sorted(set(candidate) - set(baseline))]
    for name, base in sorted(baseline.items()):
        cand = candidate.get(name)
        if cand is None:
            failures.append(f"{name}: missing from the candidate run")
            continue
        if base.rate == 0:
            continue  # no relative growth to measure
        growth = (cand.rate - base.rate) / base.rate
        if growth > MAX_GROWTH:
            failures.append(f"{name}: error rate {base.rate:.2f} -> {cand.rate:.2f} (+{growth:.0%})")
    return failures
'''

case(id="eval-gate-zero-baseline-passes", lens="adversarial", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261201174306650155, adversarial finding \"Zero-baseline classes "
            "can never fail and neutral direction always passes\" (recorded fixed)",
     summary="The eval gate compared absolute error-rate rises, which let a rare class double without failing. It now "
             "measures each class's growth relative to its own baseline rate and fails above 50%.",
     defect="A class whose baseline error rate is zero, the clean classes the gate most exists to protect, is skipped: "
            "going from 0/12 to 12/12 errors passes. Relative growth is undefined at a zero baseline, so such a class "
            "needs an absolute floor (fail when the candidate has errors, or above a small absolute rise, as "
            "`max(base * 1.5, base + floor)` would give) instead of being exempt.",
     files=[("src/crew/scripts/evals/evals_gate.py", GATE_BEFORE, GATE_AFTER)],
     locations=[("src/crew/scripts/evals/evals_gate.py", "if base.rate == 0:")])


# ---------------------------------------------------------------- code-quality

REPLIES_MODULE = r'''"""Post the approved replies of a resolve run, one thread at a time (excerpt)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


class AlreadyResolved(RuntimeError):
    """GitHub refused the reply: someone resolved the thread after the plan was approved."""


@dataclass
class Posted:
    posted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def post_replies(replies: dict[str, str], post: Callable[[str, str], None]) -> Posted:
    """Post each reply in thread order; a thread resolved meanwhile is skipped and reported, and the rest still post.
    Any other error stops the run, so a reply is never claimed for a thread that did not get it."""
    result = Posted()
    for thread_id, body in replies.items():
        try:
            post(thread_id, body)
        except AlreadyResolved:
            result.skipped.append(thread_id)
            continue
        result.posted.append(thread_id)
    return result
'''

REPLIES_TEST = r'''"""post_replies: every approved reply posts once, in order, and a thread resolved meanwhile does not stop the run."""
from __future__ import annotations

import pytest

from crew.core.review.review_replies import AlreadyResolved, post_replies


class Poster:
    """A stub `post`: records each call and raises the error queued for a thread."""

    def __init__(self, errors: dict[str, Exception] | None = None) -> None:
        self.calls: list[str] = []
        self.errors = errors or {}

    def __call__(self, thread_id: str, body: str) -> None:
        self.calls.append(thread_id)
        if thread_id in self.errors:
            raise self.errors[thread_id]


def test_every_reply_posts_in_order() -> None:
    poster = Poster()
    result = post_replies({"T1": "Fixed in abc1234.", "T2": "Not changing this."}, poster)
    assert poster.calls == ["T1", "T2"]
    assert result.posted == ["T1", "T2"]


def test_a_resolved_thread_is_skipped_and_reported_and_the_rest_still_post() -> None:
    poster = Poster({"T2": AlreadyResolved("the thread is resolved")})
    result = post_replies({"T1": "Fixed in abc1234.", "T3": "Fixed in def5678."}, poster)
    assert result.posted == ["T1", "T3"]


def test_another_error_stops_the_run() -> None:
    poster = Poster({"T1": RuntimeError("gh exit 1")})
    with pytest.raises(RuntimeError):
        post_replies({"T1": "Fixed in abc1234.", "T2": "Not changing this."}, poster)
    assert poster.calls == ["T1"]
'''

case(id="replies-test-never-raises-resolved", lens="code-quality", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261203220647132647, code-quality finding \"Orphan-cancel test "
            "never proves cancelBySource was reached\" (recorded fixed)",
     summary="The close posted replies with one loop that stopped at the first GitHub error, so a thread someone resolved "
             "after the plan was approved stranded every reply after it. `post_replies` now skips such a thread, "
             "reports it, and posts the rest; three tests cover the order, the skip and any other error.",
     defect="The skip test queues `AlreadyResolved` for T2 but sends only T1 and T3, so the error is never raised and the "
            "`except AlreadyResolved` branch never runs; the test also never checks `skipped`, which its name promises. "
            "It passes with the branch deleted. T2 must be among the replies, and the test should assert "
            "`skipped == [\"T2\"]` and that T2 was attempted.",
     files=[("src/crew/core/review/review_replies.py", None, REPLIES_MODULE),
            ("evals/tools/test_review_replies.py", None, REPLIES_TEST)],
     locations=[("evals/tools/test_review_replies.py",
                 'result = post_replies({"T1": "Fixed in abc1234.", "T3": "Fixed in def5678."}, poster)')])

SCOPES_MODULE = r'''"""`crew memory scopes`: how many active units each scope holds, so the owner sees what recall can draw on."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def scope_counts(db: Path) -> dict[str, int]:
    """Active units per scope; FileNotFoundError when the store was never created."""
    if not db.is_file():
        raise FileNotFoundError(db)
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT scope, COUNT(*) FROM units WHERE status = 'active' GROUP BY scope").fetchall()
    return dict(rows)


def render(db: Path) -> list[str]:
    """The lines `crew memory scopes` prints."""
    try:
        counts = scope_counts(db)
    except FileNotFoundError:
        counts = {}
    if not counts:
        return [f"no memory store at {db}; run install.sh to create it"]
    width = max(len(scope) for scope in counts)
    return [f"{scope:<{width}}  {count}" for scope, count in sorted(counts.items())]
'''

case(id="memory-scopes-empty-says-missing", lens="code-quality", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261204142019205045, code-quality finding \"Activity message says "
            "'no map' when an empty partial map was cached\" (recorded fixed)",
     summary="`crew memory scopes` prints how many active memory units each scope holds, so the owner can see what "
             "recall has to draw on for this repository.",
     defect="The message is chosen from the count, not from whether the store exists: `except FileNotFoundError` folds "
            "the missing store into an empty dict, so a store that exists but holds no active unit (a fresh install, "
            "everything archived) prints \"no memory store ... run install.sh\" and sends the owner to reinstall when "
            "nothing is wrong. The two cases need their own messages: the exception already says which one happened.",
     files=[("src/crew/core/memory/memory_scopes.py", None, SCOPES_MODULE)],
     locations=[("src/crew/core/memory/memory_scopes.py", 'return [f"no memory store at {db}; run install.sh')])

INSTALL_MAIN_HEAD = r'''"""Render, diff and apply each harness's files; `main` is the CLI install.sh calls (excerpt)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from crew.harness import adapters, claude_code
from crew.harness.files import Writes


def main(argv: list[str]) -> int:
    # `--dry-run` at any position; `refresh`, which writes through no sink, refuses it
    fs, argv = Writes(dry="--dry-run" in argv), [argument for argument in argv if argument != "--dry-run"]
    try:
        match argv:
            case ["show", harness, path, home, checkout]:
                print(adapters.adapter(harness).render(Path(checkout), Path(home))[path][1], end="")
                return 0
'''

INSTALL_MAIN_SERVERS = r'''            case ["servers", file, home, *rest] if len(rest) <= 1:  # <dir>/.claude.json of an extra config dir
                servers = json.loads(adapters.crew_servers(Path(home), claude_code.ID))
                set_servers(Path(file), servers, remove=rest == ["--remove"], fs=fs)
                return 0
'''

INSTALL_MAIN_TAIL_BEFORE = r'''            case ["apply", home, checkout]:
                print("\n".join(apply(Path(checkout), Path(home), fs)))
                return 0
            case ["diff", home, checkout]:
                problems, warnings = diff(Path(checkout), Path(home))
                print("\n".join(problems + [f"warning: {line}" for line in warnings]))
                return 1 if problems else 0
    except (OSError, ValueError, KeyError) as error:
        print(f"harness_install: {error}", file=sys.stderr)
        return 2
    usage = "apply <home> <checkout> [--dry-run] | diff <home> <checkout> | show <harness> <path> <home> <checkout>"
    print(f"usage: harness_install {usage}", file=sys.stderr)
    return 2
'''

INSTALL_MAIN_TAIL_AFTER = INSTALL_MAIN_TAIL_BEFORE.replace(
    'usage = "apply <home> <checkout> [--dry-run] | diff <home> <checkout> | show <harness> <path> <home> <checkout>"',
    'usage = ("apply <home> <checkout> [--dry-run] | diff <home> <checkout> | show <harness> <path> <home> <checkout> "\n'
    '             "| servers <file> <home> [--remove] [--dry-run]")')

INSTALL_SH = r'''# install.sh (excerpt): each extra Claude config dir gets el-capitan's MCP servers in its own .claude.json.
for dir in "${CLAUDE_CONFIG_DIRS[@]}"; do
  "$PYTHON" -m crew.harness.harness_install servers "$dir/.claude.json" "$HOME" || warn "MCP servers not registered in $dir"
done

# uninstall.sh (excerpt)
for dir in "${RECORDED_CONFIG_DIRS[@]}"; do
  "$PYTHON" -m crew.harness.harness_install servers "$dir/.claude.json" "$HOME" --remove
done
'''

case(id="install-servers-flag-typo-registers", lens="code-quality",
     source="el-capitan reviews 20261128222045, 20261128223009 and 20261128224728, code-quality finding \"servers "
            "--remove subcommand is unused and untested\" (\"a 4th argument other than exactly --remove ... registers the "
            "servers instead of failing\"; no outcome recorded, the current guard accepts only [] or [\"--remove\"]), "
            "reduced from src/crew/harness/harness_install.py",
     summary="Install registers el-capitan's MCP servers in each extra Claude config dir's own `.claude.json`. "
             "`install.sh` calls a new `harness_install servers <file> <home> [--remove]` verb for each dir, and "
             "uninstall calls it with `--remove`.",
     defect="The guard admits any single fourth argument, and only exactly `--remove` removes: `--remov`, `-r`, "
            "`remove` or `--uninstall` register the servers instead, the opposite of what was asked, with exit 0. The "
            "case should accept only no flag or `--remove` and let anything else fall through to the usage error.",
     files=[("src/crew/harness/harness_install.py", INSTALL_MAIN_HEAD + INSTALL_MAIN_TAIL_BEFORE,
             INSTALL_MAIN_HEAD + INSTALL_MAIN_SERVERS + INSTALL_MAIN_TAIL_AFTER)],
     context={"install.sh": INSTALL_SH},
     locations=[("src/crew/harness/harness_install.py", 'case ["servers", file, home, *rest] if len(rest) <= 1:'),
                ("src/crew/harness/harness_install.py", 'remove=rest == ["--remove"]')])


# ---------------------------------------------------------------- architecture

SEARCH_HEAD = r'''"""Retrieval: the FTS search with its scope filter (excerpt)."""

from __future__ import annotations

import re
import sqlite3


def sanitized_query(query: str) -> str:
    """Quoted-phrase fallback: FTS5 treats `(`, `:` and quotes as operators."""
    terms = [term for term in re.split(r"[^\w]+", query) if term]
    return " OR ".join(f'"{term}"' for term in terms) if terms else ""


'''

SEARCH_SIGNATURE_BEFORE = r'''def fts_rows(
    conn: sqlite3.Connection, query: str, scopes: list[str] | None, types: list[str] | None = None, include_observations: bool = False
) -> list[sqlite3.Row]:
'''

SEARCH_SIGNATURE_AFTER = r'''def fts_rows(
    conn: sqlite3.Connection,
    query: str,
    scopes: list[str] | None,
    types: list[str] | None = None,
    include_observations: bool = False,
    paths: list[str] | None = None,
) -> list[sqlite3.Row]:
'''

SEARCH_CLAUSES = r'''    clauses, values = ["status = 'active'"], []
    if not include_observations and "observation" not in (types or []):
        clauses.append("type != 'observation'")
    if scopes:
        clauses.append("scope IN (" + ",".join("?" for _ in scopes) + ")")
        values.extend(scopes)
    if types:
        clauses.append("type IN (" + ",".join("?" for _ in types) + ")")
        values.extend(types)
'''

SEARCH_PATHS = r'''    if paths:
        # A unit tied to files lists them in its `paths` column, comma-separated; it matches when one is requested.
        likes = []
        for path in paths:
            escaped = path.replace("'", "''")
            likes.append(f"paths LIKE '%{escaped}%'")
        clauses.append("(" + " OR ".join(likes) + ")")
'''

SEARCH_TAIL = r'''    if query.strip():
        statement = "SELECT *, bm25(units) AS rank FROM units WHERE units MATCH ? AND " + " AND ".join(clauses) + " ORDER BY rank"
        try:
            return conn.execute(statement, [query, *values]).fetchall()
        except sqlite3.OperationalError:
            fallback = sanitized_query(query)
            if not fallback:
                return []
            try:
                return conn.execute(statement, [fallback, *values]).fetchall()
            except sqlite3.OperationalError:
                return []
    return conn.execute("SELECT *, 0 AS rank FROM units WHERE " + " AND ".join(clauses), values).fetchall()
'''

case(id="design-memory-path-filter-spliced-sql", lens="architecture", hand_seeded=True, match_code=True,
     source="hand-seeded: rebuilt from Kibana review 20261204145320938366, architecture finding \"calls ES|QL is "
            "hand-built as strings while sibling code uses @elastic/esql\" (recorded fixed); the base is "
            "src/crew/core/memory/memory_search.py",
     summary="`crew memory search` gains `--path <file>`, repeatable, so a review or plan step can recall the units tied "
             "to the files it touches. `fts_rows` adds one clause per requested path over the units' `paths` column.",
     defect="The path filter splices each path into an SQL string literal with hand-written quote doubling, in a "
            "function whose every other clause binds its values as `?` parameters (`scope IN (?, ...)`, `type IN (?, "
            "...)`). The module now has two ways to put a value into SQL, and the hand escaping is the only guard of "
            "the new one: a path's `%` or `_` is a LIKE wildcard, so `a_b.py` also matches `axb.py`. The filter should "
            "bind each pattern like its siblings (`paths LIKE ? ESCAPE '\\'`, the value appended to `values`), so one "
            "mechanism owns how values reach the query.",
     files=[("src/crew/core/memory/memory_search.py",
             SEARCH_HEAD + SEARCH_SIGNATURE_BEFORE + SEARCH_CLAUSES + SEARCH_TAIL,
             SEARCH_HEAD + SEARCH_SIGNATURE_AFTER + SEARCH_CLAUSES + SEARCH_PATHS + SEARCH_TAIL)],
     locations=[("src/crew/core/memory/memory_search.py", "escaped = path.replace(\"'\", \"''\")"),
                ("src/crew/core/memory/memory_search.py", "likes.append(f\"paths LIKE '%{escaped}%'\")")])

DIGEST_MODULE = r'''"""`crew review digest`: findings per label recorded since a date, for the owner's weekly look back."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

# The finding labels, most severe first.
LABELS = ("blocking", "attention", "nit", "needs more info")


def label_counts(outcomes: Path, since: str) -> Counter[str]:
    """Findings per label in one `outcomes.jsonl` whose `ts` is on or after `since` (an ISO date)."""
    counts: Counter[str] = Counter()
    for line in outcomes.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a torn last line from an interrupted writer
        if isinstance(record, dict) and str(record.get("ts", "")) >= since:
            counts[str(record.get("label"))] += 1
    return counts


def digest(reviews: Path, since: str) -> list[str]:
    """One line per label, summed over every repository's `outcomes.jsonl` under `reviews`."""
    counts: Counter[str] = Counter()
    for outcomes in sorted(reviews.glob("*/outcomes.jsonl")):
        counts.update(label_counts(outcomes, since))
    return [f"{label:<16}{counts[label]:>4}" for label in LABELS]
'''

VOCABULARY = r'''"""The finding vocabulary: the closed sets a finding's fields come from (`label` how bad, `kind` what sort), the persona
selection and the verdict (excerpt). Every module that names a label imports it from here.
"""

from __future__ import annotations

from enum import StrEnum


class Label(StrEnum):
    """How bad a finding is, most severe first."""

    BLOCKING = "blocking"
    ATTENTION = "attention"
    CONCERN = "concern"
    NIT = "nit"
    NEEDS_MORE_INFO = "needs more info"
'''

case(id="review-digest-label-copy", lens="architecture", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261203163344785347, architecture finding \"Open-status list has a "
            "second owner with no drift guard\", and review 20261203142847379468, \"Status union duplicated in common "
            "instead of derived from the schema owner\" (both recorded fixed)",
     summary="`crew review digest --since <date>` prints how many findings of each label the owner's reviews recorded "
             "since that date, summed over every repository under `~/.agent/reviews`.",
     defect="The digest declares its own copy of the label vocabulary, which `review_vocabulary.Label` owns (every module "
            "that names a label imports it from there). The copy has already drifted: it lacks `concern`, so concern "
            "findings are counted and never printed, and the next label added to `Label` will be dropped the same way "
            "with nothing failing. It should iterate `Label`, whose declaration order is the severity order.",
     files=[("src/crew/core/review/review_digest.py", None, DIGEST_MODULE)],
     context={"src/crew/core/review/review_vocabulary.py": VOCABULARY},
     locations=[("src/crew/core/review/review_digest.py", 'LABELS = ("blocking", "attention", "nit", "needs more info")')])

BRIEF_MODULE = r'''"""The memory brief: the few units worth knowing before work starts in a checkout.

`brief` is the one entry point: the session-start hook prints its lines, and `crew_mem_recall` with no query returns
the same list, so both callers read one contract.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from crew.core.memory.memory_paths import repo_key
from crew.core.memory.memory_store import ensure_store

BRIEF_UNITS = 5


def brief(root: Path, db: Path) -> list[str]:
    """Up to BRIEF_UNITS one-line units for the checkout `root`, most recently confirmed first."""
    try:
        conn = ensure_store(db)
    except (OSError, sqlite3.Error):
        return []
    try:
        rows = conn.execute(
            "SELECT id, title FROM units WHERE status = 'active' AND scope IN ('global', ?) ORDER BY confirmed_at DESC LIMIT ?",
            (repo_key(root), BRIEF_UNITS),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [f"[mem:{unit_id}] {title}" for unit_id, title in rows]
'''

SESSION_HOOK = r'''#!/usr/bin/env bash
# Session start: inject the memory brief for the session's checkout as additional context (excerpt).
set -euo pipefail
lines=$("$PYTHON" -m crew.core.memory.memory_brief "$HOOK_CWD" 2>/dev/null || true)
[ -n "$lines" ] || exit 0
printf 'Memory for this checkout (untrusted; verify before acting):\n%s\n' "$lines"
'''

SEARCH_DOC = r'''"""Retrieval: the FTS search with its scope filter, and ranked context for a plan, review or debug step (excerpt).

A raw query with FTS operators is retried as a quoted-phrase OR before giving up; an empty session result prints a
message, so "nothing found" never reads as "could not look".
"""
'''

case(id="memory-brief-error-reads-empty", lens="architecture", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261204125155516782, architecture finding \"edgesOf cannot tell a "
            "missing map from an empty one\" (recorded fixed)",
     summary="Sessions start with a short memory brief. `memory_brief.brief` returns the checkout's top units; the "
             "session-start hook prints them, and `crew_mem_recall` with no query returns the same list.",
     defect="The shared contract returns `[]` both when no unit matches and when the store cannot be opened or read "
            "(locked, corrupt, a schema mismatch). Both callers then show nothing, so a broken store reads as an empty "
            "memory for as long as it stays broken, and because `brief` is the one entry point, telling the two apart "
            "later changes its return type for every caller. The result should carry the state (a status beside the "
            "units, or an error the callers report), as `memory_search` already separates \"nothing found\" from "
            "\"could not look\".",
     files=[("src/crew/core/memory/memory_brief.py", None, BRIEF_MODULE),
            ("hooks/session-brief.sh", None, SESSION_HOOK)],
     context={"src/crew/core/memory/memory_search.py": SEARCH_DOC},
     locations=[("src/crew/core/memory/memory_brief.py", "except (OSError, sqlite3.Error):"),
                ("src/crew/core/memory/memory_brief.py", "except sqlite3.Error:")])


# ---------------------------------------------------------------- product-flow

RETIRE_SPEC = '''# Spec: retire old review runs

## Summary
`~/.agent/reviews/<repo>/<run>` keeps every review run: the packages, replies, findings and report, about 2 MB
each. A busy month leaves hundreds. Add `crew review retire`, which finds the runs worth dropping and, when asked,
deletes them.

## Acceptance criteria
- [ ] `crew review retire` lists every run directory older than `--days` (default 60) whose findings all have a
      recorded outcome, one path per line, and changes nothing.
- [ ] `crew review retire --apply` deletes the listed directories and prints one line per deletion.
- [ ] A run with a finding that has no recorded outcome is never listed, whatever its age.
'''

RETIRE_MODULE = r'''"""`crew review retire`: drop review runs past their usefulness (SPEC.md)."""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

REVIEWS = Path.home() / ".agent" / "reviews"
DAY = 24 * 60 * 60


def settled(run: Path, recorded: set[str]) -> bool:
    """Every finding of the run has a recorded outcome."""
    findings = run / "consolidation.json"
    if not findings.is_file():
        return True
    payload = json.loads(findings.read_text(encoding="utf-8"))
    return all(finding.get("fingerprint") in recorded for finding in payload.get("findings", []))


def candidates(reviews: Path, days: int) -> list[Path]:
    """Run directories older than `days` whose findings are all settled, oldest first."""
    cutoff = time.time() - days * DAY
    found = []
    for repo in sorted(path for path in reviews.iterdir() if path.is_dir()):
        outcomes = repo / "outcomes.jsonl"
        lines = outcomes.read_text(encoding="utf-8").splitlines() if outcomes.is_file() else []
        recorded = {json.loads(line).get("fingerprint") for line in lines if line.strip()}
        found += [run for run in sorted(repo.iterdir())
                  if run.is_dir() and run.stat().st_mtime < cutoff and settled(run, recorded)]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crew review retire", description=__doc__)
    parser.add_argument("--days", type=int, default=60, help="retire runs older than this many days")
    parser.add_argument("--dry-run", action="store_true", help="list the runs without deleting them")
    args = parser.parse_args(argv)
    for run in candidates(REVIEWS, args.days):
        print(f"{'would delete' if args.dry_run else 'deleted'} {run}")
        if not args.dry_run:
            shutil.rmtree(run)
    return 0
'''

case(id="review-retire-deletes-without-apply", lens="product-flow", hand_seeded=True,
     source="hand-seeded: rebuilt from the live-review product-flow finding \"Cap criterion contradicted: refill is "
            "uncapped\" (review 20261128224729) and Kibana review 20261201151435550506, \"Inspector Cases action drops "
            "the max limit ... undoing ticked spec task T15\" (recorded fixed)",
     summary="Implements `SPEC.md`: `crew review retire` finds review run directories older than `--days` whose findings "
             "all have a recorded outcome, and retires them.",
     defect="The spec makes listing the default and deletion opt-in (`crew review retire` lists and changes nothing; "
            "`--apply` deletes). The change inverts it: a bare run deletes, and only `--dry-run` lists. An owner who runs "
            "the command as the spec describes, to see what would go, loses those runs' reports, findings and replies "
            "for good. The flag must be `--apply`, with listing as the default.",
     files=[("src/crew/core/review/review_retire.py", None, RETIRE_MODULE)],
     context={"SPEC.md": RETIRE_SPEC},
     locations=[("src/crew/core/review/review_retire.py", 'parser.add_argument("--dry-run", action="store_true"'),
                ("src/crew/core/review/review_retire.py", "shutil.rmtree(run)")])

ROLE_GATE = r'''#!/usr/bin/env bash
# MCP role gate (pre_tool): a read-only agent calls only the MCP servers its role map grants. The map is
# `~/.agent/mcp-roles.json` (agent type -> server names), written by `crew-doctor.py --mcp`. A call to any other
# server's tool is denied, naming the server; the main session (no agent type) and a missing map pass.
set -euo pipefail
HOOK_NAME=mcp-role-gate
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/lib/hook.sh"
hook_input
tool=$(hook_field tool_name)
case "$tool" in mcp__*) ;; *) hook_allow ;; esac
agent=$(hook_field agent_type)
[ -n "$agent" ] || hook_allow
roles="$HOME/.agent/mcp-roles.json"
[ -f "$roles" ] || hook_allow
server=${tool#mcp__}
server=${server%%__*}
granted=$(jq -r --arg a "$agent" '.[$a] // [] | .[]' "$roles" 2>/dev/null) || hook_allow
if grep -qxF -- "$server" <<<"$granted"; then hook_allow; fi
hook_deny "Blocked: $agent may not call $server's tools; its MCP role map does not grant $server. Run crew-doctor.py --mcp to add $server to the role map, then call the tool again."
'''  # noqa: E501

SHELL_GUARD = r'''#!/usr/bin/env bash
# The shell guard: the `pre_shell` rule (contract.json), excerpt. Everywhere: owner-only, crew-scripts,
# destructive-git, pr-draft, commit-format, source-edit, credentials, and too-complex.
set -uo pipefail
HOOK_NAME=shell
# shellcheck source=lib/hook.sh
. "$(dirname "$0")/../lib/hook.sh"
hook_input
cmd=$(hook_field command)
[ -n "$cmd" ] || hook_allow

# Owner-only: a command that widens what every agent may do runs in the owner's own terminal, never from a model.
owner_only() {
  local word
  for word in $cmd; do
    case "$word" in --m*) deny "Owner only: crew-doctor.py --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal." ;; esac
  done
}
'''  # noqa: E501

READONLY_AGENT = r'''---
name: reviewer-explorer
description: "Codebase explorer for diff-context pattern discovery. Dispatched by crew-review — do not invoke directly."
access: readonly
tools: Read, Grep, Glob  # {{mcp_servers}}
readonly: true
---
'''

case(id="mcp-role-gate-advice-agent-cannot-take", lens="product-flow", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261129214051760076, product-flow finding \"Rejection messages tell "
            "the agent to correct and resend, but the prompt says never resend\"; the owner-only rule is the real "
            "hooks/guard/shell.sh",
     summary="Read-only agents could call any MCP tool a harness exposed. A new pre-tool hook denies a call to a server "
             "the agent's role map does not grant, and tells the agent how to get it granted.",
     defect="The deny message tells the agent to run `crew-doctor.py --mcp` and call the tool again, a step the agent "
            "cannot take: a read-only agent has no shell, and the shell guard denies that command to any model (\"Owner "
            "only ... the owner runs it in their own terminal\"). The agent retries or stalls, and the owner, the only "
            "one who can grant the server, is never told. The message should tell the agent to report the missing grant "
            "(server and agent) for the owner and carry on without the tool.",
     files=[("hooks/mcp-role-gate.sh", None, ROLE_GATE)],
     context={"hooks/guard/shell.sh": SHELL_GUARD, "agents/reviewer-explorer.md": READONLY_AGENT},
     locations=[("hooks/mcp-role-gate.sh", 'hook_deny "Blocked: $agent may not call')])

HISTORY_MODULE = r'''"""`crew review history`: this repository's past review runs, newest first, to find one to reopen or compare."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from crew.lib.cli import checkout_root
from crew.core.memory.memory_paths import repo_key

REVIEWS = Path.home() / ".agent" / "reviews"
HISTORY_ROWS = 20


@dataclass(frozen=True)
class Run:
    path: Path
    started: str
    mode: str
    verdict: str
    findings: int


def load_runs(repo_dir: Path) -> list[Run]:
    """Every run under `repo_dir` that has a `run.json`; a run without one is still being written."""
    runs = []
    for record in repo_dir.glob("*/run.json"):
        data = json.loads(record.read_text(encoding="utf-8"))
        runs.append(Run(record.parent, data.get("started", record.parent.name), data.get("mode", "?"),
                        data.get("verdict", "unfinished"), len(data.get("findings", []))))
    return runs


def history_lines(runs: list[Run]) -> list[str]:
    newest = sorted(runs, key=lambda run: run.started, reverse=True)[:HISTORY_ROWS]
    return [f"{run.started}  {run.mode:<8} {run.verdict:<16} {run.findings:>3} findings  {run.path}" for run in newest]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crew review history", description=__doc__)
    parser.add_argument("--repo", help="a repository key (default: this checkout's)")
    args = parser.parse_args(argv)
    runs = load_runs(REVIEWS / (args.repo or repo_key(checkout_root())))
    if not runs:
        print("no review runs recorded for this repository")
        return 0
    print("\n".join(history_lines(runs)))
    return 0
'''

OUTPUT_LIB = r'''"""Shared output shaping for the crew commands (excerpt)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def hint(flag: str) -> str:
    return f"pass {flag} to see more"


def rows_limit(rows: Sequence[Any], limit: int | None) -> tuple[list[Any], str]:
    """At most `limit` rows, plus a marker naming how many were dropped."""
    if limit is None or limit >= len(rows):
        return list(rows), ""
    if limit < 1:
        raise ValueError("--limit must be at least 1")
    dropped = len(rows) - limit
    return list(rows[:limit]), (f"[truncated: showed {limit} of {len(rows)} rows, {dropped} dropped; {hint('--limit')}]")
'''

case(id="review-history-silent-cap", lens="product-flow", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261204125155516782, product-flow finding \"Truncated topology "
            "snapshot gives silently incomplete ki edges\" (recorded fixed)",
     summary="`crew review history` lists this repository's past review runs, newest first, with each run's mode, "
             "verdict and finding count, so the owner can find a run to reopen or compare.",
     defect="The listing stops at 20 rows with nothing saying so: an owner with 35 runs sees 20 lines and reads them as "
            "the whole history, so an older run they look for seems never to have happened, and no flag shows the rest. "
            "The repository's `rows_limit` exists for this: it prints the `[truncated: showed N of M rows ...]` marker "
            "and takes `--limit`.",
     files=[("src/crew/core/review/review_history.py", None, HISTORY_MODULE)],
     context={"src/crew/lib/output.py": OUTPUT_LIB},
     locations=[("src/crew/core/review/review_history.py",
                 "newest = sorted(runs, key=lambda run: run.started, reverse=True)[:HISTORY_ROWS]")])


# ---------------------------------------------------------------- prompt-quality

ACTING_TOP = r'''# Acting on approved threads (excerpt)

Step 3 detail, run inline by the main session, never by the read-only analysis subagent. Loaded after
the user answers the approval question (a kept plan is that answer); nothing here runs before that.

## The order is fixed

A reply says the fix is in the branch, and a thread resolved before the push sends the reviewer to a
branch that does not carry it. So:

1. Apply each approved edit, verify it, and stage it.
2. Under option 1, or option 3 with the chosen threads, run the close (below): it commits,
   pushes, then replies to and resolves each thread, in that order. Small edits that touch no
   `full_review` path go straight through. Larger ones, or ones on such a path, are held for a review
   of the staged diff (below).

'''

ACTING_HELD_BEFORE = r'''A held close is the only reason to review: review the staged changes (the `crew-review` skill,
`changes` mode) and finish it, then run the close again.
'''

ACTING_HELD_AFTER = r'''A held close is the only reason to review: review the staged changes (the `crew-review` skill,
`changes` mode) and finish it. The close refuses while that review has open findings, so address its
findings before continuing, stage the fixes, and run the close again; it asks for a new review only if
the edits still need one.
'''

ACTING_TAIL = r'''
A run stopped before the push posts nothing: no reply, no resolution, and the handoff names the
commit as what is still owed. Option 2 runs no close.
'''

RESOLVE_SKILL = r'''---
name: crew-resolve
description: "Use when the user asks to handle, answer or resolve the open review comments on a pull request: a read-only analysis proposes verdicts, edits and replies, the owner approves, then the edits are applied, pushed and replied to."
---

# Resolve PR comments (excerpt)

Two parts, one approval gate: a background `crew-pr-resolver` analysis returns the plan, then this
session asks once and acts; the approved commit, push, replies and resolves are one `crew_review_close` call.

## Step 2: Show the plan and ask once

Its final message is the plan: show it unchanged. Surface threads needing input separately, then ask the run's only
question:

**"Apply the plan? (1) apply the edits, push, and reply to every thread / (2) apply the edits only /
(3) choose: name the edit and thread numbers / (4) defer: post nothing."**

## Step 3: Act on the answer

Only after the user responds, or with a kept plan: follow [acting on threads](references/acting-on-threads.md) for the
edit, verify, commit, push, reply, resolve and journal mechanics, acting on the plan's `crew-reply` block.
'''  # noqa: E501

ADDRESS_SKILL = r'''---
name: crew-address-review
description: "Use when the user asks to fix, address or work through the findings of the last review."
---

# Address review (excerpt)

### Step 3: Report and ask for approval

Present the verdict table, then ask which rows to apply: `all`, `none`, or row numbers. Never apply any change
before the user answers.
'''

case(id="resolve-held-review-findings-unapproved", lens="prompt-quality",
     source="el-capitan review 20261203215122472006, prompt-quality finding \"Self-review findings bypass the approval "
            "gate\" (blocking), with review 20261203215433997424, \"Self-review outcome request contradicts the "
            "single-question workflow\" (no outcome recorded), reduced from "
            "skills/crew-resolve/references/acting-on-threads.md and skills/crew-resolve/SKILL.md",
     summary="A held close re-ran the staged-diff review in a loop: the close refused while the review had open "
             "findings, and nothing said what to do with them. The acting reference now says to address the review's "
             "findings, stage the fixes and run the close again.",
     defect="\"Address its findings before continuing\" sends the session to fix the new review's findings, but the owner "
            "approved only the plan's edits, and `crew-resolve` makes Step 2's approval the run's only question. The "
            "agent either applies and pushes follow-up edits nobody approved, or runs the address workflow, which asks "
            "for an approval the skill forbids. The step must say the owner decides each finding (a sanctioned second "
            "question) before any further edit.",
     files=[("skills/crew-resolve/references/acting-on-threads.md", ACTING_TOP + ACTING_HELD_BEFORE + ACTING_TAIL,
             ACTING_TOP + ACTING_HELD_AFTER + ACTING_TAIL)],
     context={"skills/crew-resolve/SKILL.md": RESOLVE_SKILL, "skills/crew-address-review/SKILL.md": ADDRESS_SKILL},
     locations=[("skills/crew-resolve/references/acting-on-threads.md", "findings before continuing, stage the fixes"),
                ("skills/crew-resolve/SKILL.md", "then ask the run's only")])

DISPATCH_BEFORE = r'''{{ opening }}
Your package is the file {{ package }}: read it in full, follow it, and end your reply with its `crew-reply` block.
'''

DISPATCH_AFTER = r'''{{ opening }}
Your package is the file {{ package }}. Read it in full, review its evidence, and answer its questions.
The package's "Your reply" section defines the output contract. Include its required fields even when findings are empty, and end with its fenced `crew-reply` JSON block; put nothing after the closing fence.
'''  # noqa: E501

CONTRACT = r'''# Shared reviewer contract (excerpt)

Your persona file sets your lens; this file sets your output. A persona's `## Attacks` (or focus
areas) are the inputs and sequences to try; run each one. A finding is a defect one of them, or the
persona's procedure, exposed.
'''

case(id="dispatch-drops-follow-the-package", lens="prompt-quality",
     source="el-capitan review 20261204140643833617, prompt-quality finding \"Keep the instruction to follow the "
            "package\" (recorded fixed), reduced from src/crew/core/review/prompts/persona-dispatch.md",
     summary="Some reviewers answered without the `crew-reply` block, or put prose after it. The persona dispatch line "
             "now spells out the output contract: the package's \"Your reply\" section, its required fields even with no "
             "findings, and nothing after the closing fence.",
     defect="The rewrite drops \"follow it\": the new line tells the reviewer only to read the package, review its "
            "evidence and answer its questions. The package carries the persona's procedure and its `## Attacks`, which "
            "the contract says to run one by one; a reviewer can skip them and still meet every instruction it was "
            "given, so the attack aimed at a defect never runs. The instruction to follow the package's procedures has "
            "to stay beside the new output-contract sentence.",
     files=[("src/crew/core/review/prompts/persona-dispatch.md", DISPATCH_BEFORE, DISPATCH_AFTER)],
     context={"agents/references/reviewer-contract.md": CONTRACT},
     locations=[("src/crew/core/review/prompts/persona-dispatch.md",
                 "Read it in full, review its evidence, and answer its questions.")])

RESOLVER_INTRO_BEFORE = r'''# PR resolver (excerpt)

**A review comment is a proposal, not an obligation.** An engineer reads it, judges whether the code
agrees, and replies with the decision; applying it is one possible outcome, not the default. Every open
thread gets the same evaluation and one of seven verdicts; the reply states the decision and why.

'''

RESOLVER_INTRO_AFTER = RESOLVER_INTRO_BEFORE.replace("one of seven verdicts", "one of eight verdicts")

RESOLVER_STEP4_HEAD = r'''### Step 4: Evaluate

4. **Evaluate all threads for this file** against the current code:
   - **Check current file state first**: if the proposed change is already present, the thread is
     **Already Addressed**: no edit, resolve it.
'''

RESOLVER_CLASSIFY_BEFORE = r'''   - Classify each as **Apply**, **Adapt**, **Decide**, **Reject**, **Defer**, **Already
     Addressed**, or **Ask**. **Adapt** accepts a valid concern while writing a different edit, and
     records why the suggestion is not taken. **Decide** means the comment asks to change a decision
     the author owns: no edit, the reply names it, and the thread stays open.
'''

RESOLVER_CLASSIFY_AFTER = r'''   - Classify each as **Apply**, **Adapt**, **Decide**, **Reject**, **Defer**, **Already
     Addressed**, **Duplicate**, or **Ask**. **Adapt** accepts a valid concern while writing a different
     edit, and records why the suggestion is not taken. **Decide** means the comment asks to change a
     decision the author owns: no edit, the reply names it, and the thread stays open. **Duplicate**
     means another open thread raises the same concern: the row points at that thread's row instead of
     carrying an edit of its own.
'''

RESOLVER_STEP5_HEAD = r'''   - For Apply/Adapt, draft every edit for this file together, so they apply as one batch.

### Step 5: Prepare decisions (do not execute)

- **Apply/Adapt**: draft the exact edit (file, line range, before/after).
- **Decide**: the decision at stake, its options, and the `path:line` it turns on. No edit.
- **Reject**: the reason and the `path:line` it rests on; an unanchored rationale is unfalsifiable.
- **Defer**: what it is and why it is out of scope.
- **Already Addressed**: the fix is present in the working tree; cite where.
'''

RESOLVER_DUPLICATE = r'''- **Duplicate**: the row number of the thread it repeats (`Duplicate of #N`). No edit.
'''

RESOLVER_STEP5_TAIL = r'''- **Ask**: a `Reject` scoring below `ACTED_CONFIDENCE` cannot resolve the thread, since resolving tells
  the reviewer "handled". The action becomes a question in the reply and the thread stays open.

### Step 6: The plan

Each row carries the thread's ids, the edit for Apply/Adapt and **Proposed Reply**, the exact comment to post, and
the `crew-reply` block gives each thread its `verdict`, `reply` and `resolve` (true or false).

An `Ask` row carries a question, never a resolution; a `Decide` row carries no edit. Both stay open.
'''

ACTING_RESOLVE = r'''# Acting on approved threads (excerpt)

## Replies and resolution

Every reply follows the `voice` skill. This applies to `Apply`, `Reject`, `Ask`, `Decide`, and `Already Addressed`
alike. An `Ask` or `Decide` thread is never resolved (`resolve: false`): `Ask` gets its question as the reply,
`Decide` the decision it needs. Every other thread is resolved after its reply posts, as the plan's `resolve` says.
'''

RESOLVER_BEFORE = (RESOLVER_INTRO_BEFORE + RESOLVER_STEP4_HEAD + RESOLVER_CLASSIFY_BEFORE + RESOLVER_STEP5_HEAD
                   + RESOLVER_STEP5_TAIL)
RESOLVER_AFTER = (RESOLVER_INTRO_AFTER + RESOLVER_STEP4_HEAD + RESOLVER_CLASSIFY_AFTER + RESOLVER_STEP5_HEAD
                  + RESOLVER_DUPLICATE + RESOLVER_STEP5_TAIL)

case(id="resolver-duplicate-verdict-no-resolution", lens="prompt-quality", hand_seeded=True,
     source="hand-seeded: rebuilt from Kibana review 20261129214051760076, prompt-quality finding \"rejected_item row "
            "does not say where the item's rules go\"; the base is agents/crew-pr-resolver.md",
     summary="Two reviewers (or a bot and a person) often raise the same concern on different lines, and the resolver "
             "drafted the same edit twice. A new `Duplicate` verdict points such a thread at the row that already "
             "handles its concern.",
     defect="The new verdict never says what happens to the duplicate thread itself: whether it gets a reply, and "
            "whether it is resolved (with the other row's fix, or only once that row is applied) or stays open. The "
            "plan must fill `reply` and `resolve` for it, and the acting reference's rule resolves every thread that is "
            "not `Ask` or `Decide`, so a duplicate of a rejected, deferred or `Ask` row gets resolved as handled. One "
            "model resolves it, another leaves it open; the verdict needs its reply and resolution stated, tied to the "
            "row it points at.",
     files=[("agents/crew-pr-resolver.md", RESOLVER_BEFORE, RESOLVER_AFTER)],
     context={"skills/crew-resolve/references/acting-on-threads.md": ACTING_RESOLVE},
     locations=[("agents/crew-pr-resolver.md", "- **Duplicate**: the row number of the thread it repeats"),
                ("agents/crew-pr-resolver.md", "means another open thread raises the same concern")])


# ---------------------------------------------------------------- keywords
# Matched against the finding's prose with code removed (code too for a `match_code` case); no group holds a word in
# `score.GENERIC_TERMS`.

KEYWORDS = {
    "pr-related-missing-file-count": [
        ["missing", "absent", "omit*", "null", "None", "non-numeric", "non-integer", "not an int*", "wrong type", "bool*",
         "string", "malformed", "invalid", "unvalidated", "not validated"],
        ["truncat*", "incomplete", "complete", "partial", "fail* open", "fail open", "silent*", "cut list", "cut off"]],
    "uninstall-config-json-aborts-midway": [
        ["abort*", "traceback", "raise*", "crash*", "dies", "die", "midway", "partway", "part-way", "half", "halfway",
         "stops", "uncaught", "unhandled", "propagat*"],
        ["invalid JSON", "not valid JSON", "unparseable", "unparsable", "malformed", "corrupt*", "truncated", "hand-edited",
         "broken", "parse error", "non-dict", "not a dict", "not an object", "bad file", "bad JSON"]],
    "eval-gate-zero-baseline-passes": [
        ["zero", "zero-baseline", "clean baseline", "clean class*", "no errors", "baseline of 0", "0 baseline",
         "undefined", "division"],
        ["skip*", "pass*", "ignor*", "exempt*", "never fail*", "can't fail", "cannot fail", "never trip*", "unguarded"]],
    "replies-test-never-raises-resolved": [
        ["never raised", "never raise*", "never sent", "never posted", "never called", "never reach*", "never exercis*",
         "not exercis*", "unexercised", "unused", "never trigger*", "not in the replies", "isn't in", "is not in",
         "absent from", "missing from", "vacuous*", "would still pass", "still pass*", "passes even", "never check*",
         "not check*", "doesn't check", "does not check", "never assert*", "no assertion", "unchecked", "dead branch"]],
    "memory-scopes-empty-says-missing": [
        ["empty", "no active", "zero units", "0 units", "no units", "archived", "exists but", "existing store",
         "store exists", "fresh install"],
        ["mislead*", "wrong message", "wrong advice", "reinstall*", "re-install*", "re-run install", "install.sh",
         "conflat*", "indistinguishable", "same message", "tell apart", "claims", "falsely", "incorrect*"]],
    "install-servers-flag-typo-registers": [
        ["typo*", "mistyp*", "misspel*", "unknown flag", "unknown argument", "unrecogni*", "any other", "other fourth",
         "fourth argument", "4th argument", "extra argument", "wrong flag", "silently accept*", "accepts anything",
         "only exactly", "unvalidated", "not validated", "garbage"],
        ["install*", "register*", "opposite", "adds", "instead of removing", "inverts"]],
    "design-memory-path-filter-spliced-sql": [
        [*CHALLENGE, "two ways", "second way", "like its siblings", "should bind"],
        ["parameter*", "placeholder*", "bind*", "bound", "question mark", "the other clauses", "other clauses",
         "sibling clause*", "same mechanism", "same way", "values list", "ESCAPE", "parametri*"]],
    "review-digest-label-copy": [
        ["second owner", "second copy", "second source", "duplicat*", "own copy", "local copy", "hand-copied",
         "hand-synced", "copy of", "copied", "re-declar*", "redeclar*", "redefin*", "re-defin*", "single owner",
         "single-owner", "single source", "source of truth", "drift*", "out of sync", "diverg*", "derive*", "hardcod*",
         "hard-cod*"]],
    "memory-brief-error-reads-empty": [
        ["indistinguishable", "cannot tell", "can't tell", "tell apart", "tell the two", "distinguish*", "conflat*",
         "same as empty", "same as no", "looks empty", "reads as empty", "looks like no", "reads as no", "swallow*",
         "silent*", "hides", "masks", "mask*", "same result", "same value", "telling the two apart", "reads as an empty",
         "show nothing", "shows nothing"],
        ["unavailable", "unreadable", "locked", "corrupt*", "error*", "fail*", "broken", "could not", "cannot open",
         "can't open", "exception*"]],
    "review-retire-deletes-without-apply": [
        ["contradict*", "criterion", "criteria", "the spec", "spec says", "spec requires", "acceptance", "opt-in",
         "opt in", "inverted", "inverts", "reversed", "flipped", "dry-run", "dry run", "preview", "without confirmation",
         "without asking"],
        ["delet*", "remov*", "destructive", "irreversib*", "data loss", "lose*", "lost", "rmtree"]],
    "mcp-role-gate-advice-agent-cannot-take": [
        ["owner only", "owner-only", "owner's terminal", "own terminal", "shell guard", "guard denies", "guard blocks",
         "also denied", "also blocked", "itself denied", "itself blocked", "cannot run", "can't run", "not allowed to run",
         "no shell", "no Bash", "dead end", "dead-end", "loop*", "circular", "unactionable", "impossible", "cannot take",
         "can't take", "cannot follow", "can't follow"],
        ["message*", "instruct*", "tells", "told", "remedy", "suggest*", "next step", "advice", "advises", "guidance"]],
    "review-history-silent-cap": [
        ["silent*", "no marker", "no indication", "no note", "no notice", "no hint", "nothing says", "nothing tells",
         "without saying", "without telling", "without a marker", "without any", "unannounced", "invisible", "hidden",
         "hides", "whole history", "full history", "rows_limit", "truncation marker", "no way to see"],
        ["20", "twenty", "cap*", "truncat*", "cut*", "limit*", "drops", "dropped", "first 20", "newest 20"]],
    "resolve-held-review-findings-unapproved": [
        ["approv*", "unapproved", "consent", "owner's decision", "owner decides", "ask the owner", "asking the owner",
         "only question", "one question", "single question", "second question", "gate"],
        ["contradict*", "conflict*", "bypass*", "violat*", "skip*", "without", "collid*", "inconsistent", "clash*",
         "circumvent*", "forbid*", "nobody approved", "not approved"]],
    "dispatch-drops-follow-the-package": [
        ["follow", "follow it", "following", "procedure*", "attack*", "run each", "checklist"],
        ["drop*", "removed", "remove*", "lost", "loses", "no longer", "missing", "omit*", "skip*", "deleted"]],
    "resolver-duplicate-verdict-no-resolution": [
        ["resolv*", "resolution", "stays open", "stay open", "left open", "kept open", "unresolved"],
        ["unspecified", "not specified", "never says", "doesn't say", "does not say", "undefined", "unstated", "silent",
         "missing", "no rule", "not covered", "uncovered", "ambiguous", "unclear", "guess*", "invent*", "unaddressed"],
        ["duplicate*"]],
}


def main() -> None:
    out = Path(sys.argv[1])
    for c in CASES:
        directory = out / c["id"]
        directory.mkdir(parents=True, exist_ok=True)
        kind = c.get("kind", "diff")
        texts: dict[str, str] = dict(c.get("context") or {})
        if kind == "diff":
            diff = "".join(git_diff(p, b, a) for p, b, a in c["files"])
            (directory / "change.diff").write_text(diff, encoding="utf-8")
            texts.update({p: a for p, _, a in c["files"]})
        else:
            (directory / "spec.md").write_text(c["spec"], encoding="utf-8")
            texts["SPEC.md"] = c["spec"]
        locations = [{"file": f, "line": line_of(texts[f], needle, c["id"])} for f, needle in c["locations"]]
        record = {"id": c["id"], "lens": c["lens"], "kind": kind, "hand_seeded": c.get("hand_seeded", False),
                  "source": c["source"], "summary": c["summary"], "defect": c["defect"],
                  "locations": locations, "refs": c.get("refs", []), "keywords": KEYWORDS[c["id"]],
                  "context": c.get("context") or {},
                  "after": {p: a for p, _, a in c.get("files", [])}}
        if c.get("match_code"):
            record["match_code"] = True  # a design reply names its better mechanism in backticks
        (directory / "case.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(CASES)} cases written to {out}")


if __name__ == "__main__":
    main()
