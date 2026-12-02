"""The `prepare` commands: one call sets a stage up, on a temporary repository, with no network.

One test per verb (`review-prepare` in self mode, `task-prepare implement`, `task-prepare spec`) plus the PR-mode case,
where a stub `gh` first on PATH answers `pr view`, `pr diff` and GraphQL and logs each call, so the test sees the
head files fetched in exactly one GraphQL call. HOME is a temporary directory, so the memory store, the templates
and the review directories of the real owner are never touched.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import timedelta
from functools import partial
from pathlib import Path

import pytest
from cli_runner import run as cli
from task_fixture import record_status

from crew.core.review import review_context, review_workspace
from crew.core.review.review_capture import GRACE, no_reply
from crew.core.review.review_consolidate import draft, render_report
from crew.core.review.review_findings import normalize_findings, read_findings
from crew.core.review.review_flow import candidates, cap, head_excerpts, settle
from crew.core.review.review_records import read_runs
from crew.core.review.review_report import coverage, reviewer_lines
from crew.core.review.review_vocabulary import DISPOSITION, EMITTED, MAX_FINDINGS, OVER_CAP, Label, architecture_lines, structural
from crew.core.task import task_progress
from crew.core.task.task_gc import load_config
from crew.lib.cli import ToolError, text
from crew.lib.files import utc_now, utc_stamp
from crew.scripts.maintenance.doctor_env import check_architecture

ROOT = Path(__file__).resolve().parents[2]
FINDINGS = ROOT / "src" / "crew" / "tools" / "crew_review_findings.py"
TOOL = ROOT / "src" / "crew" / "tools" / "crew_tool.py"
UNCHANGED = "c\n" * 10  # below the edited line 2: line 9 is in the file and outside every hunk
REPLAYS = Path(__file__).resolve().parent / "fixtures" / "review-replay"  # raw-candidates.json of three real reviews
PR_308191 = Path(__file__).resolve().parent / "fixtures" / "pr-308191"  # a PR shaped like elastic/kibana#308191
PR_LIB = "x-pack/platform/plugins/shared/streams/server/lib"
PR_ROUTES = "x-pack/platform/plugins/shared/streams/server/routes"
PR_PLUGIN = "x-pack/platform/plugins/shared/streams/server/plugin.ts"
PR_CORE = "src/core/packages/data-streams/server/data_stream_client.ts"
STALE = time.time() - 2 * GRACE  # a dispatch older than the capture grace period
VIOLATIONS = "Review.findings[0].file is empty; Review.findings[1].title is empty"  # the two bad findings finish refuses a reply for


def lines(done: subprocess.CompletedProcess) -> list[str]:
    """A prepare verb's text answer: its directory, then its summary line."""
    return [line.split(": ", 1)[1] for line in done.stdout.splitlines()[:2]]


# `GH_MOVE` set: the second `pr view` reports another head, as a push during `prepare` would. The `gh` user is `me`, the
# PR's author too unless `GH_AUTHOR` names another; its head is in acme/widgets unless `GH_HEAD_OWNER` names a fork's owner.
GH_STUB = r"""
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\n")
files = json.load(open(os.environ["GH_FILES"]))
unchanged = json.load(open(os.environ["GH_UNCHANGED"])) if os.environ.get("GH_UNCHANGED") else {}
diff = open(os.environ["GH_DIFF"]).read() if os.environ.get("GH_DIFF") else None
if argv[:2] == ["pr", "diff"] and diff is not None:
    names = "".join(line[6:] + "\n" for line in diff.splitlines() if line.startswith("+++ b/"))
    sys.stdout.write(names if "--name-only" in argv else diff)
elif argv[:4] == ["api", "-X", "GET", "search/code"]:
    name = next(item for item in argv if item.startswith("q=")).split("=", 1)[1].split()[0]
    print(json.dumps({"items": [{"path": path} for path, body in {**files, **unchanged}.items() if body and name in body]}))
elif argv[:2] == ["pr", "view"] and ".state" in argv:
    print(os.environ.get("GH_STATE", "OPEN"))
elif argv[:2] == ["pr", "view"]:
    views = sum(1 for line in open(os.environ["GH_LOG"]) if line.startswith('["pr", "view"'))
    sha = "b" * 40 if os.environ.get("GH_MOVE") and views > 1 else "a" * 40
    print(json.dumps({"headRefOid": sha, "headRepository": {"name": "widgets"}, "author": {"login": os.environ.get("GH_AUTHOR") or "me"},
                      "headRepositoryOwner": {"login": os.environ.get("GH_HEAD_OWNER") or "acme"}}))
elif argv[:2] == ["api", "user"]:
    print("me")
elif argv[:2] == ["pr", "diff"]:
    for path in files:
        sys.stdout.write(f"{path}\n" if "--name-only" in argv else
                         f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+new\n")
elif argv[:2] == ["api", "graphql"]:
    pairs = dict(item.split("=", 1) for item in argv[2:] if "=" in item and item[0] != "-")
    repo = {}
    for key, value in pairs.items():
        if key.startswith("e"):
            path = value.split(":", 1)[1]
            body = {**unchanged, **files}.get(path)
            repo["f" + key[1:]] = None if body is None else (
                {"byteSize": 9, "isBinary": True, "isTruncated": False, "text": None} if body == "<binary>"
                else {"byteSize": len(body), "isBinary": False, "isTruncated": False, "text": body})
    print(json.dumps({"data": {"repository": repo}}))
else:
    sys.stderr.write("gh stub: unexpected call\n")
    sys.exit(1)
"""


def git(cwd: Path, *arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=cwd, check=True, capture_output=True, text=True).stdout


def repository(tmp: Path) -> Path:
    """A checkout on `main` with an `origin` holding it, guidance at the root, and a prompt file."""
    origin, repo = tmp / "origin.git", tmp / "widgets"
    git(tmp, "init", "-q", "--bare", str(origin))
    git(tmp, "init", "-q", "-b", "main", str(repo))
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "remote", "add", "origin", str(origin))
    (repo / "AGENTS.md").write_text("# Guide\n\nKeep it small.\n\n## Tests\nrun pytest\n\n## Persistent memory\nrecall\n")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("a\nb\n" + UNCHANGED)
    (repo / ".cursor" / "agents").mkdir(parents=True)
    (repo / ".cursor" / "agents" / "x.md").write_text("prompt\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "remote", "set-head", "origin", "main")
    return repo


def environment(tmp: Path, files: dict | None = None, unchanged: dict | None = None, diff: Path | None = None) -> dict:
    """HOME under `tmp` and a stub `gh` first on PATH (it fails every call it does not know); `unchanged` files are at
    the head but not in the diff, which is `diff` when given."""
    stub = tmp / "bin"
    stub.mkdir(exist_ok=True)
    (stub / "gh_stub.py").write_text(GH_STUB)
    (stub / "gh").write_text(f'#!/bin/sh\nexec {sys.executable} "{stub / "gh_stub.py"}" "$@"\n')
    (stub / "gh").chmod(0o755)
    (tmp / "files.json").write_text(json.dumps(files or {}))
    (tmp / "unchanged.json").write_text(json.dumps(unchanged or {}))
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    return {
        "HOME": str(home),
        "PATH": f"{stub}:/usr/bin:/bin",
        "GH_LOG": str(tmp / "gh.log"),
        "GH_FILES": str(tmp / "files.json"),
        "GH_UNCHANGED": str(tmp / "unchanged.json"),
        "GH_DIFF": str(diff) if diff else None,
        "CREW_MEMORY_DIR": None,
        "GH_MOVE": None,
        "GH_AUTHOR": None,
        "GH_HEAD_OWNER": None,
    }


def own_temp(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review directories under `tmp`: the commands run in this process, where `tempfile` caches its directory."""
    (tmp / "t").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp / "t"))


def reply(block: dict | None) -> str:
    """A persona's reply: prose for people, then the crew-reply block (none: prose only)."""
    return "Read src/a.py.\n" + (f"\n```crew-reply\n{json.dumps(block)}\n```\n" if block is not None else "")


def finding(title: str, confidence: int, kind: str) -> dict:
    return {
        "label": "attention",
        "title": title,
        "kind": kind,
        "confidence": confidence,
        "file": "src/a.py",
        "line": 2,
        "evidence": "src/a.py:2",
        "validation": "line 2 reads B",
        "verified": True,
    }


def finish_with_stubbed_personas(review: Path, env: dict, repo: Path) -> None:
    """The end of a review with stubbed personas: one answers with five findings, one of them a record the gate refuses
    (mended, never the whole reply lost), one replies without a block (unanswered), one scores a finding too low to act
    on, so finish first returns the probe's prompt; the probe confirms it, and finish persists a report holding every
    finding, the unanswered lens named."""
    finish = partial(cli, TOOL, "review-finish", "--review-dir", str(review), env=env, cwd=repo)
    waiting = finish()
    assert (
        waiting.returncode != 0
        and "no persona has replied yet: 3 dispatched (`*.expect`), 0 replies saved yet" in waiting.stderr
        and "wait for every completion notice" in waiting.stderr
    ), "personas still running: wait, never 'capture is not running'"
    markers = {path: path.read_text() for path in review.glob("*.expect") if path.stem != "layers"}
    for path in markers:
        os.utime(path, (STALE, STALE))  # past the grace period, and this HOME's heartbeat holds no subagent_stop
    dead = finish()
    assert (
        "0 replies saved, no subagent_stop since: capture is not running" in dead.stderr
        and "no harness registers el-capitan's hooks" in dead.stderr
        and "skip the resume" in dead.stderr
        and not (review / "REVIEW.md").exists()
    ), dead.stderr
    empty = review / f"{next(iter(markers)).stem}.unanswered"
    empty.write_text("the reply is empty\n")
    resumed = finish()
    assert all(text in resumed.stderr for text in (f"an empty reply from {empty.stem}: the reply is empty", "resume each once with those violations"))
    empty.unlink()
    assert not list(review.glob("*.unanswered")), "an early finish marks no lens unanswered"
    for path in markers:
        path.unlink()
    unsent = finish()
    assert "no persona has replied yet: nothing dispatched" in unsent.stderr and "send each dispatch prompt" in unsent.stderr, unsent.stderr
    for path, nonce in markers.items():
        path.write_text(nonce)
    assessment = {"word": "approve", "clause": "the change does what its title says"}
    caller = {**finding("A caller outside the diff breaks", 4, "correctness"), "file": "src/caller.py", "line": 1, "evidence": "src/caller.py:1"}
    bare = {**finding("Verified with no sentence", 4, "testing"), "validation": ""}  # one kind each: an anchor and kind merge
    unhunked = {**finding("Nothing changed here", 4, "security"), "line": 9, "evidence": "src/a.py:9", "hunks": []}  # no hunk covers line 9
    six = [
        finding("B is upper case", 4, "correctness"),
        caller,
        finding("C is never closed", 4, "documentation"),
        finding("D is unused", 4, "other"),
        bare,
        unhunked,
    ]
    (review / "adversarial.out.md").write_text(reply({"assessment": assessment, "findings": six}))
    (review / "code-quality.out.md").write_text(
        reply({"assessment": assessment, "findings": [{**finding("Anchorless", 4, "other"), "file": ""}, {**finding("Untitled", 4, "other"), "title": ""}]})
    )
    (review / "prompt-quality.unanswered").write_text("invalid: from an earlier reply\n")
    unknown = {**finding("Cites a hunk nobody wrote", 4, "security"), "line": 1, "evidence": "src/a.py:1", "hunks": ["h99"]}
    (review / "prompt-quality.out.md").write_text(reply({"assessment": assessment, "findings": [finding("B may be read twice", 2, "reliability"), unknown]}))
    first = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert first["ok"] and first["data"]["status"] == "probe" and "B may be read twice" in first["data"]["prompt"], first
    assert (review / "code-quality.unanswered").read_text() == f"invalid: {VIOLATIONS}\n" and first["data"]["unanswered"] == ["code-quality"]
    assert first["data"]["reasons"] == {"code-quality": f"invalid: {VIOLATIONS}"}, "the answered lens's stale mark is gone: the resume check below globs them"
    assert '"claim": 1' in first["data"]["prompt"] and first["data"]["completed"] == [], "a probe completes no lens step"
    probe = {"results": [{"claim": 1, "command": "python -c 'print(2)'", "observed": "2", "outcome": "confirmed"}], "tree": "clean"}
    (review / "probe.out.md").write_text(reply(probe))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert done["ok"] and done["data"]["status"] == "done", done
    assert done["data"]["completed"] == ["adversarial", "prompt-quality"], "only `done` names the finished lens steps"
    report = done["data"]["report"]
    reviewers = [line for line in report.split("### Reviewers", 1)[1].split("###", 1)[0].splitlines() if line.strip()]
    assert reviewers[0].startswith("- prepare: self; ") and reviewers[1:] == [
        "- lenses run: adversarial, prompt-quality",
        f"- unanswered: code-quality (invalid: {VIOLATIONS}); resume code-quality with these violations",
        "- skipped: architecture (not recommended for this change)",
        "- skipped: product-flow (not recommended for this change)",
    ], "finish owns the whole reply: no count of a finding not emitted, as every one was emitted"
    assert not any(re.fullmatch(r"([\w-]+: )?[\d ]+", line) for line in text(done).splitlines()), "no unexplained numeric line"
    assert all(f"— {title}" in report for title in ("C is never closed", "D is unused")), report
    assert "[attention · 4] — Cites a hunk nobody wrote" in report, "an unknown hunk id is dropped, the finding kept"
    assert "[needs more info · 4] — Nothing changed here" in report and "Relabelled: refused: attention finding 'Nothing changed here' cites no hunk" in report
    assert "[needs more info · 4] — Verified with no sentence" in report, "the bad record is mended and kept, its lens answered"
    assert "[attention · 4] — B is upper case" in report and "[attention · 4] — B may be read twice" in report, report
    assert "A caller outside the diff breaks" in report and "Outside the diff" in report, "kept, never a refusal"
    assert "code-quality (unanswered)" in report and "Verdict: INCOMPLETE" in report and done["data"]["verdict"] == "INCOMPLETE", report
    finish_after_a_valid_resume(review, env, repo, assessment)


def finish_after_a_valid_resume(review: Path, env: dict, repo: Path, assessment: dict) -> None:
    """The refused lens replies again, validly: finish is no longer INCOMPLETE, names no lens and leaves no mark."""
    (review / "code-quality.out.md").write_text(reply({"assessment": assessment, "findings": []}))
    again = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert again["ok"] and again["data"]["verdict"] != "INCOMPLETE" and again["data"]["unanswered"] == [], again
    assert "unanswered" not in again["data"]["report"] and not list(review.glob("*.unanswered")), "no stale mark after a valid reply"


def test_prepare_carries_each_hunks_text_within_its_caps() -> None:
    """40 lines a hunk and 400 in all, the cut flagged: a large diff never floods the orchestrator's context."""
    from crew.core.review.review_prepare import HUNK_LINES, HUNKS_LINES, hunk_records

    hunks = [{"id": f"h{n}", "header": "@@", "context": "", "lines": [{"t": "+", "s": str(i)} for i in range(50)]} for n in range(12)]
    records, cut = hunk_records({"files": [{"path": "a.py", "hunkIds": [h["id"] for h in hunks]}], "hunks": hunks})
    sizes = [len(r["text"].splitlines()) for r in records]
    assert cut and sizes[0] == HUNK_LINES and sum(sizes) == HUNKS_LINES and records[0]["file"] == "a.py", sizes


def test_every_label_has_a_disposition_and_the_caps_never_cut_a_blocking_or_adversarial_attention_finding(tmp: Path) -> None:
    assert set(DISPOSITION) == set(Label)
    labels = ["blocking"] * (MAX_FINDINGS + 2) + ["attention"]
    found = [{**finding(f"t{n}", 4, "correctness"), "label": label, "disposition": "patch", "uncapped": label == "blocking"} for n, label in enumerate(labels)]
    cap(found)
    assert [f["disposition"] for f in found] == ["patch"] * (MAX_FINDINGS + 2) + ["dropped"]

    def lens_findings(lenses: list[str]) -> list[dict]:  # stamped as `candidates` stamps them
        return [
            {
                **finding(f"t{n}", 4, "correctness"),
                "line": 10 * n,
                "evidence": f"src/a.py:{10 * n}",
                "persona": lens,
                "disposition": "patch",
                "uncapped": lens == "adversarial",
            }
            for n, lens in enumerate(lenses, 1)
        ]

    def emitted_after_normalize(found: list[dict], pr: bool = False) -> list[str]:
        (tmp / "raw-candidates.json").write_text(json.dumps(found))
        draft(tmp)
        return [f.title for f in normalize_findings(read_findings(tmp / "candidates.json"), ["src/a.py"], pr=pr).findings if f.is_emitted()]

    found = lens_findings(["adversarial"] * (MAX_FINDINGS + 2) + ["code-quality"])
    found[0].update(file="src/b.py", evidence="src/b.py:10")  # PR mode relabels it `needs more info` after the cap
    cap(found)
    assert [f["disposition"] for f in found] == ["patch"] * (MAX_FINDINGS + 2) + ["dropped"]
    assert len(emitted_after_normalize(found, pr=True)) == MAX_FINDINGS + 2, "the strict cap emits every adversarial one"
    found = lens_findings(["code-quality"] * (MAX_FINDINGS + 1) + ["adversarial"])
    found[-1]["evidence"] = "src/a.py"  # refused, so relabelled `needs more info` before the cut
    cap(found)
    assert found[-1]["label"] == "needs more info" and found[-1]["disposition"] == "decide", found[-1]
    assert found[-1]["title"] in emitted_after_normalize(found), "a refused adversarial attention finding is never cut"


def test_the_cap_cuts_by_label_then_score() -> None:
    found = [{**finding(f"t{n}", 3, "correctness"), "line": n, "disposition": "patch"} for n in range(MAX_FINDINGS)]
    found.append({**finding("Unsure", 4, "correctness"), "label": "needs more info", "disposition": "decide"})
    cap(found)
    assert [f["title"] for f in found if f["disposition"] == "dropped"] == ["Unsure"], "the lowest label goes first, whatever its score"


@pytest.mark.parametrize(
    ("change", "label", "kept", "refusal"),
    [
        ({"evidence": "src/a.py"}, "needs more info", "decide", "refused: unverified attention finding"),
        ({"evidence": "src/a.py", "disposition": "defer"}, "needs more info", "defer", "refused: unverified attention finding"),
        ({"label": "nit", "validation": None}, "nit", "patch", "refused: finding 'Refused' is verified but records no validation"),
        ({"label": "nit", "validation": None, "confidence_from": 2}, "nit", "patch", "refused: finding 'Refused' moves its confidence from 2"),
        ({"kind": "bogus"}, "attention", "dropped", "refused: finding 1 has invalid kind"),  # no field or label clears it
        ({"kind": "bogus", "confidence_from": 2}, "attention", "dropped", "refused: finding 1 has invalid kind"),  # mend's re-read raises
    ],
)
def test_a_record_the_gate_refuses_is_mended_and_kept(tmp: Path, change: dict, label: str, kept: str, refusal: str) -> None:
    found = [{**finding("Refused", 4, "correctness"), "disposition": "patch", "persona": "adversarial", **change}]
    found[0] = {key: value for key, value in found[0].items() if value is not None}
    cap(found)
    assert found[0]["label"] == label and found[0]["disposition"] == kept and found[0]["reason"].startswith(refusal), found
    if kept == "dropped":
        return
    assert found[0]["confidence"] == change.get("confidence_from", 4) and "confidence_from" not in found[0], "a refused score move is undone"
    (tmp / "raw-candidates.json").write_text(json.dumps(found))
    draft(tmp)
    normalized = normalize_findings(read_findings(tmp / "candidates.json"), [])  # refused the whole finish before the record was mended
    (tmp / "consolidation.json").write_text(json.dumps(normalized.to_json()))
    shown = "Relabelled: " if kept in EMITTED else ""  # a deferral is listed under `### Not emitted`, its reason after the title
    assert f"{shown}{refusal}" in Path(render_report(tmp, "self").path).read_text(), "the report shows why the record was changed"


@pytest.mark.parametrize(
    ("excerpt", "where", "label"),
    [
        ("B = 1\nC = 2", "", "blocking"),
        ("", "", "needs more info"),
        ("B = 1\nC = 2", "repo", "blocking"),
        ("B = 9", "repo", "needs more info"),
        ("FAR = 1", "repo", "needs more info"),
        (" \n", "repo", "needs more info"),
        ("B = 1\nC = 2", "head", "needs more info"),
    ],
    ids=["pasted", "absent", "held-at-sha", "not-at-sha", "elsewhere-in-file", "blank-only", "head-lacks-the-file"],
)
def test_a_reply_excerpt_is_accepted_and_lifts_the_excerpt_relabel(tmp: Path, excerpt: str, where: str, label: str) -> None:
    """matrix-codex-02 step 4: a finding verified at an `@sha` no PR head was fetched for keeps its label only with the
    lines it pasted under `excerpt`, the field the relabel names, which the reply schema accepts; in a self or changes
    review (`repo`), only whole lines the file holds near the cited line at that sha count; a fetched head lacking the
    file keeps none."""
    repo, sha, checked = tmp / "repo", "abc1234", where == "repo"
    if where == "head":
        (tmp / "head" / "files").mkdir(parents=True)
    if checked:
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "a.py").write_text("A = 0\nB = 1\nC = 2\n" + "x\n" * 10 + "FAR = 1\n")
        for argv in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c"]):
            subprocess.run(["git", "-C", str(repo), *argv], check=True)
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    pasted = {**finding("Wrong revision", 4, "correctness"), "label": "blocking", "evidence": f"src/a.py:2@{sha}"}
    pasted |= {"excerpt": excerpt} if excerpt else {}
    (tmp / "adversarial.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "fine"}, "findings": [pasted]}))
    found, unanswered = candidates(tmp, ["adversarial"], str(repo) if checked else "")
    cap(found)
    kept = excerpt if label == "blocking" or where == "" else ""
    assert unanswered == {} and found[0]["label"] == label and found[0].get("excerpt", "") == kept, found


def test_the_stamp_is_read_before_the_probe_relabels(tmp: Path) -> None:
    """An adversarial attention finding the probe leaves unsettled becomes `needs more info`, yet stays `uncapped`: never
    cut, and named by `ship_hold` were it ever left unemitted."""
    assessment = {"word": "approve", "clause": "the change does what its title says"}
    low = {**finding("Unsure race", 2, "reliability"), "line": 99, "evidence": "src/a.py:99"}
    others = [{**finding(f"t{n}", 4, "correctness"), "line": n, "evidence": f"src/a.py:{n}"} for n in range(1, MAX_FINDINGS + 1)]
    (tmp / "adversarial.out.md").write_text(reply({"assessment": assessment, "findings": [low]}))
    (tmp / "code-quality.out.md").write_text(reply({"assessment": assessment, "findings": others}))
    found, _ = candidates(tmp, ["adversarial", "code-quality"])
    settle([found[0]], None, "no-runtime: the probe cannot run here")
    cap(found)
    assert found[0]["label"] == "needs more info" and found[0]["uncapped"] is True and found[0]["disposition"] in EMITTED, found[0]
    assert sum(f["reason"] == OVER_CAP for f in found if "reason" in f) == 1, "a code-quality finding is cut in its place"


def test_a_lens_with_no_saved_reply_reads_no_reply_yet_and_writes_no_file(tmp: Path) -> None:
    """Only a refused reply leaves `.unanswered`; a lens with no `.out.md` is `no reply yet` in the result and the
    report, which then says nothing to resume."""
    assessment = {"word": "approve", "clause": "fine"}
    (tmp / "adversarial.out.md").write_text(reply({"assessment": assessment, "findings": []}))
    found, reasons = candidates(tmp, ["adversarial", "code-quality"])
    assert found == [] and reasons == {"code-quality": "no reply yet"} and not list(tmp.glob("*.unanswered")), reasons
    assert "- unanswered: code-quality (no reply yet)" in reviewer_lines(tmp, ["adversarial", "code-quality"], reasons, [])


def test_a_capture_note_that_cannot_be_built_leaves_the_wait_hint(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stale dispatch whose capture status cannot be read (a render or read error) keeps finish's own wait step."""
    from crew.harness import crew_hook

    def broken(since: float, harness: str = "") -> str:
        raise OSError("unreadable hooks file")

    (tmp / "adversarial.expect").write_text("nonce\n")
    os.utime(tmp / "adversarial.expect", (STALE, STALE))
    monkeypatch.setattr(crew_hook, "capture_stalled", broken)
    why, hint = no_reply(tmp, ["adversarial"])
    assert (why, "wait for every completion notice" in hint) == ("1 dispatched (`*.expect`), 0 replies saved yet", True), (why, hint)


@pytest.mark.parametrize(
    "env, recorded, stamped, dead",
    [("codex", "codex", "claude-code", True), ("codex", "codex", "codex", False), ("", "", "claude-code", False), ("not an id", "", "claude-code", False)],
    ids=["another harness ran", "its own harness ran", "unknown: any harness", "a malformed id is unknown"],
)
def test_a_stale_dispatch_checks_its_own_harness_subagent_stop(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, env: str, recorded: str, stamped: str, dead: bool
) -> None:
    """crew-tool takes the dispatching harness from `CREW_HARNESS` (the crew server's registration) and `.expect` records
    it: a stale dispatch is dead capture when that harness ran no subagent_stop since, whatever another harness ran; with
    no harness recorded, any harness's subagent_stop counts."""
    from crew.core.replies import DISPATCHER, expected, write_expect
    from crew.harness.crew_hook import HEARTBEAT
    from crew.lib.files import utc_stamp
    from crew.tools import crew_tool

    home, review = tmp / "home", tmp / "review"
    review.mkdir()
    (home / HEARTBEAT).parent.mkdir(parents=True)
    (home / HEARTBEAT).write_text(json.dumps({stamped: {"subagent_stop": utc_stamp(time.time())}}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CREW_HARNESS", env)
    try:
        with pytest.raises(SystemExit):  # a crew-tool run in this environment; the invalid verb ends it after the harness is read
            crew_tool.main(["no-such-verb"])
        write_expect(review, "adversarial")
    finally:
        DISPATCHER.set("")  # the next in-process test dispatches from no harness
    os.utime(review / "adversarial.expect", (STALE, STALE))
    why, hint = no_reply(review, ["adversarial"])
    assert expected(review, "adversarial")[1] == recorded, (review / "adversarial.expect").read_text()
    assert ("capture is not running (codex: " in why) == dead and ("skip the resume" in hint) == dead, (why, hint)


@pytest.mark.parametrize("name", sorted(path.name for path in REPLAYS.iterdir()))
def test_a_replayed_review_loses_no_attention_finding(tmp: Path, name: str) -> None:
    """Three real reviews' candidates, the old cap's cuts reset to each lens's own label: every attention finding not
    dropped as recorded is emitted or listed under the cap, and `### Not emitted` names each finding neither emitted
    nor merged. An old `unverified …` refusal replays through the new gate and is kept; a refutation replays as
    recorded. `coverage` adds up per lens, its `cut` the lens's lines under the cap."""
    found = json.loads((REPLAYS / name).read_text())
    refusals = [item for item in found if item.get("reason", "").startswith("unverified")]
    for item in found:
        if item["disposition"] == "dropped" and (item.get("reason") == OVER_CAP or item in refusals):
            item.update(disposition=DISPOSITION[item["label"]])
            item.pop("reason")
    attention = [item["title"] for item in found if item["label"] == "attention" and item["disposition"] != "dropped"]
    cap(found)
    assert all(item["disposition"] in EMITTED for item in refusals), "a refused record is kept, never dropped"
    (tmp / "raw-candidates.json").write_text(json.dumps(found))
    draft(tmp)
    normalized = normalize_findings(read_findings(tmp / "candidates.json"), [])
    (tmp / "consolidation.json").write_text(json.dumps(normalized.to_json()))
    report = Path(render_report(tmp, "self").path).read_text()
    over = report.split("### Over the cap", 1)[1].split("###", 1)[0] if "### Over the cap" in report else ""
    emitted = [item["title"] for item in found if item["disposition"] in ("patch", "decide")]
    assert all(title in emitted or title in over for title in attention), report
    assert all(re.search(r"— `[^`]+:\d+` \[[0-9a-f]+\]$", line) for line in over.strip().splitlines()), "each cut line names its anchor and fingerprint"
    not_emitted = report.split("### Not emitted", 1)[1].strip().splitlines() if "### Not emitted" in report else []
    merged = sum(f.disposition == "merged" for f in normalized.findings) + len(normalized.duplicates)
    listed_once = len(over.strip().splitlines())
    assert len(not_emitted) == len(found) - sum(f.is_emitted() for f in normalized.findings) - merged - listed_once, report
    said = reviewer_lines(tmp, [], {}, found)
    for lens, count in coverage(found, []).items():
        assert count["raised"] == sum(count.values()) - count["raised"], (lens, count)
        assert count["cut"] == sum(line.startswith(f"- {lens}:") for line in over.strip().splitlines()), (lens, report)
        assert not count["cut"] or any(line.startswith(f"- {lens}: ") and f"{count['cut']} cut past the review's cap" in line for line in said), said


def decided(run: Path, rows: list[tuple[str, str, str, str, int]], repo_key: str = "") -> None:
    """A finished earlier review `run`: each `(fingerprint, file, title, outcome, days ago)` as its finding and an
    outcome appended to the journal beside it, in row order; `repo_key` is what its `run.json` records."""
    run.mkdir(parents=True)
    if repo_key:
        (run / "run.json").write_text(json.dumps({"repo_key": repo_key}))
    (run / "consolidation.json").write_text(
        json.dumps({"findings": [{"fingerprint": key, "file": file, "line": 2, "title": title} for key, file, title, _, _ in rows]})
    )
    with (run.parent / "outcomes.jsonl").open("a") as journal:
        journal.writelines(
            json.dumps(
                {"ts": utc_stamp(utc_now() - timedelta(days=days)), "review_dir": str(run), "fingerprint": key, "outcome": outcome, "reason": "by design"}
            )
            + "\n"
            for key, _, _, outcome, days in rows
        )


def earlier_review(home: Path, origin: Path) -> None:
    """Earlier reviews of the origin's repository: a loose one whose rejected finding on `src/a.py` was later fixed,
    with a fixed one, a deferred one elsewhere and a deferred one on `src/a.py`; and a task's, rejected on `src/a.py`."""
    decided(
        home / ".agent" / "reviews" / "origin" / "20200101000000000000",
        [
            ("f1", "src/a.py", "Retry loop never ends", "rejected", 5),
            ("f2", "src/a.py", "Fixed long ago", "fixed", 5),
            ("f3", "src/other.py", "Elsewhere", "deferred", 5),
            ("f4", "src/a.py", "Slow path left for later", "deferred", 4),
            ("f1", "src/a.py", "Retry loop never ends", "fixed", 1),
        ],
        "origin",
    )
    task = home / ".agent" / "tasks" / "EARLIER"
    task.mkdir(parents=True)
    (task / ".task-id").write_text(json.dumps({"repo_remote_url": str(origin)}))
    decided(task / "review" / "20200102000000000000", [("f5", "src/a.py", "Timeout unbounded", "rejected", 2)])


def package_outcomes(package: str) -> list[str]:
    """The finding lines of a persona package's `## Prior outcomes` section."""
    return [line for line in package[package.index("\n## Prior outcomes\n") :].split("\n---", 1)[0].splitlines() if line.startswith("- [")]


KIBANA = "Kibana and EUI (opt-in: Kibana and EUI code)"  # the owner add-on's path skill, declared like typescript's


@pytest.mark.parametrize(
    "path,addons,expected",
    [
        ("web/App.tsx", [], ["TypeScript and React"]),
        ("web/App.tsx", ["owner"], ["TypeScript and React", KIBANA]),
        ("agents/x.md", [], ["Prompt authoring"]),
        (".claude/CLAUDE.md", [], ["Prompt authoring"]),
        ("src/a.py", ["owner"], []),
    ],
    ids=["typescript", "typescript-with-owner-addon", "agent-file", "claude-rules", "python-only"],
)
def test_a_builder_prompt_carries_the_skills_its_task_paths_call_for(tmp: Path, monkeypatch, path: str, addons: list[str], expected: list[str]) -> None:
    """The skills declaring `skill_paths` among core's and the add-ons the install manifest enables."""
    from crew.core.task.task_prepare import prompt

    monkeypatch.setenv("HOME", str(tmp / "home"))
    (tmp / "home" / ".agent").mkdir(parents=True)
    (tmp / "home" / ".agent" / "install-manifest.json").write_text(json.dumps({"addons": addons}))
    text = prompt(tmp / "task", repository(tmp), "", [("T1", False, f"- [ ] T1: edit `{path}`")], "", [], [])
    skills = text.partition("\n## Skills for this run\n")[2]
    assert [title for title in ("TypeScript and React", KIBANA, "Prompt authoring") if f"\n# {title}\n" in skills] == expected


def test_a_skill_whose_path_pattern_does_not_compile_is_skipped_with_one_line(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from crew.core.task.task_guidance import declared_path_skills

    for name, pattern in (("good", "\\.py$"), ("bad", "(\\.py")):
        (tmp / "skills" / name).mkdir(parents=True)
        (tmp / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\nskill_paths: '{pattern}'\n---\n", encoding="utf-8")
    assert list(declared_path_skills(tmp)) == ["good"]
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and str(tmp / "skills" / "bad" / "SKILL.md") in err[0] and "(\\.py" in err[0], err


def test_prior_outcomes_keep_the_newest_recent_decisions_of_this_repository_outside_the_prior_round(tmp: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp))
    reviews = (tmp / ".agent" / "reviews" / "widgets").resolve()
    decided(
        reviews / "1",
        [(f"n{day}", "src/a.py", f"Finding {day}", "deferred", day) for day in range(1, 13)]
        + [("old", "src/a.py", "Too old", "rejected", review_workspace.PRIOR_OUTCOMES_DAYS + 1)],
        "o/widgets",
    )
    decided(reviews / "2", [("prior", "src/a.py", "Prior round", "rejected", 0)], "o/widgets")
    decided(reviews / "3", [("fork", "src/a.py", "Another owner", "rejected", 0)], "p/widgets")
    decided(reviews / "4", [("n1", "src/a.py", "Finding 1", "fixed", 0)], "o/widgets")  # a later run fixed it
    found = review_workspace.prior_outcomes("o/widgets", ["src/a.py"], skip=reviews / "2")
    assert [line.split("` ", 1)[1].split(":")[0] for line in found] == [f"Finding {day}" for day in range(2, review_workspace.PRIOR_OUTCOMES_CAP + 2)]


def test_a_fork_self_review_sees_the_outcomes_of_a_pr_review_of_its_upstream(tmp: Path, monkeypatch) -> None:
    """Upstream first, as a PR targets it: the self review keys `org/x`, and a PR run that recorded only its target
    (`Org/X#5`, any case) matches it."""
    monkeypatch.setenv("HOME", str(tmp))
    checkout = tmp / "x"
    git(tmp, "init", "-q", str(checkout))
    git(checkout, "remote", "add", "origin", "git@github.com:me/x.git")
    git(checkout, "remote", "add", "upstream", "git@github.com:org/x.git")
    loose = tmp / ".agent" / "reviews" / "x"
    decided(loose / "20200101000000000000", [("f1", "src/a.py", "Lock held too long", "rejected", 1)])
    (loose / "20200101000000000000" / "run.json").write_text(json.dumps({"target": "Org/X#5"}))
    (loose / "20500101000000000000").mkdir()  # the round before this one
    (loose / "20500101000000000000" / "run.json").write_text("{}")
    review = loose / "20990101000000000000"
    review.mkdir()
    (review / "run.json").write_text("{}")
    review_workspace.write_prior_outcomes(review, "", checkout, ["src/a.py"])
    assert json.loads((review / "run.json").read_text())["repo_key"] == "org/x"
    assert (review / review_workspace.PRIOR_OUTCOMES_FILE).read_text() == "- [rejected] `src/a.py:2` Lock held too long: by design\n"


def dispatch_without_a_layer_map(review: Path, questions: str, env: dict) -> subprocess.CompletedProcess:
    """A diff across files needs its map or `--no-map`: dispatch says to send the layer prompt, even when its
    `layers.expect` (written when the prompt is built, not sent) is past the grace period, so dispatch never reads an
    unsent prompt as dead capture. The `--no-map --json` dispatch is returned."""
    dispatch = partial(cli, TOOL, "review-dispatch", "--review-dir", str(review), "--questions", questions, env=env)
    os.utime(review / "layers.expect", (STALE, STALE))
    unmapped, sent = dispatch(), dispatch("--no-map", "--json")
    assert (unmapped.returncode, sent.returncode) == (1, 0) and "send layers_prompt" in unmapped.stderr, unmapped.stderr
    assert "capture is not running" not in unmapped.stderr, unmapped.stderr
    return sent


def test_review_prepare_self_writes_every_input_and_holds_the_questions(tmp: Path, monkeypatch) -> None:
    repo = repository(tmp)
    git(repo, "switch", "-qc", "feat/parent")
    (repo / "src" / "parent.py").write_text("from the parent branch\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "parent")
    git(repo, "switch", "-qc", "feat/x")
    (repo / "src" / "a.py").write_text("a\nB\n" + UNCHANGED)
    (repo / "src" / "new.py").write_text("untracked\n")
    (repo / ".env.local").write_text("TOKEN=x\n")
    (repo / "dump.log").write_text("x" * (256 * 1024 + 1))
    (repo / ".cursor" / "agents" / "x.md").write_text("prompt 2\n")
    env = environment(tmp)
    own_temp(tmp, monkeypatch)
    done = cli(TOOL, "review-prepare", "--mode", "self", "--root", str(repo), "--base", "feat/parent", env=env, cwd=repo)
    assert done.returncode == 0, done.stderr
    review, line = lines(done)
    review = Path(review)
    assert (review / "paths.txt").read_text().split() == [".cursor/agents/x.md", "src/a.py", "src/new.py"]
    assert "untracked files not reviewed" in line and ".env.local, dump.log" in line and "git add -N" in line
    for name in ("diff.patch", "hunks.json", "hunks.index.md", "package.diff", "manifest.json", "run.json"):
        assert (review / name).is_file(), name
    assert str(repo.resolve() / "AGENTS.md") in json.loads((review / "agent-context.json").read_text())["files"]
    config = json.loads((review / "assemble.json").read_text())
    assert config["prompt_files"] == [".cursor/agents/x.md"] and "Size gate: full diff" in config["size_gate"]
    assert "recommended: adversarial code-quality prompt-quality" in line
    assert "questions" not in config and "selected" not in config and config["schema_version"] == 1
    whole = json.loads(cli(TOOL, "review-prepare", "--mode", "self", "--root", str(repo), "--json", env=env, cwd=repo).stdout)["data"]
    assert "src/parent.py" in whole["paths"] and whole["recommended"] == ["adversarial", "code-quality", "prompt-quality"]
    assert any(h["file"] == "src/a.py" and "+B" in h["text"] for h in whole["hunks"]), whole["hunks"] and whole["spine"] is False and "memory" in whole
    assert (
        f"crew-review-out: {whole['review_dir']} layers " in whole["layers_prompt"]
        and "hunks.md" in whole["layers_prompt"]
        and whole["next"].startswith("send layers_prompt verbatim to reviewer-layers and wait for its reply; then ")
        and f'crew_review_dispatch(review_dir="{whole["review_dir"]}", questions=' in whole["next"]
        and Path(whole["review_dir"]).parent == tmp / "home" / ".agent" / "reviews" / "widgets"
    ), "outside a task: the home every sandbox reads"
    asked = ["Does a question left unwritten stop assembly?", "Who reads src/a.py?"]
    wrong = {"code-quality": asked[:1], "architecture": asked * 3, "explorer": asked}
    prepared = (review / "assemble.json").read_text()
    refused = cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", json.dumps(wrong), "--size-gate", "Size gate: spine", env=env)
    problems = (
        "explorer is not a lens",
        "adversarial is required in self mode",
        "code-quality has 1 question(s)",
        "architecture has 6 question(s)",
        "prepare wrote the size gate",
    )
    assert refused.returncode == 1 and all(problem in refused.stderr for problem in problems), refused.stderr
    assert not list(review.glob("*.in.md")) and (review / "assemble.json").read_text() == prepared, "refused before assembly"
    lenses = ["adversarial", "code-quality", "prompt-quality"]
    sent = dispatch_without_a_layer_map(review, json.dumps(dict.fromkeys(lenses, asked)), env)
    assert json.loads((review / "assemble.json").read_text())["selected"] == lenses, "finish reads the dispatched lenses"
    for persona in lenses:
        text = (review / f"{persona}.in.md").read_text()
        assert text[text.rindex("## Questions for this lens") :].endswith(f"1. {asked[0]}\n2. {asked[1]}\n"), persona
    data = json.loads(sent.stdout)["data"]
    assert (
        list(data["prompts"]) == [f"reviewer-{lens}" for lens in lenses]
        and data["next"].endswith(f'crew_review_finish(review_dir="{review}")')
        and data["steps"] == [{"id": lens, "title": f"{lens} review", "active_form": f"Reviewing {lens}"} for lens in lenses]
    )
    for persona, prompt in zip(lenses, data["prompts"].values(), strict=True):  # under 1 KB: it points at the package
        assert prompt.startswith(f"crew-review-out: {review} {persona} ") and str(review / f"{persona}.in.md") in prompt and len(prompt.encode()) < 1024
    finish_with_stubbed_personas(review, env, repo)
    nothing = tmp / "clean"
    git(tmp, "clone", "-q", str(tmp / "origin.git"), str(nothing))
    empty = cli(TOOL, "review-prepare", "--mode", "changes", "--root", str(nothing), env=env, cwd=tmp)
    assert empty.returncode == 1 and "error nothing_to_review [diff]" in empty.stderr


@pytest.mark.parametrize("mode", ["spec", "idea"])
def test_a_spec_or_idea_review_runs_through_prepare_dispatch_and_finish(tmp: Path, mode: str, runs_ledger: Path) -> None:
    """A spec or idea review from outside the checkout needs `--root`, then runs prepare to finish with stub personas."""
    repo, env = repository(tmp), environment(tmp)
    (tmp / "SPEC.md").write_text("# Spec: retry\n\n## Summary\nRetry each failed call twice.\n\n## Tasks\n- [ ] T1: add the retry.\n")
    given = ["--spec", str(tmp / "SPEC.md")] if mode == "spec" else ["--idea", "Retry each failed call twice."]
    rootless = cli(TOOL, "review-prepare", "--mode", mode, *given, env=env, cwd=tmp)
    assert rootless.returncode == 2 and "pass root (the checkout the work is in)" in rootless.stderr, rootless.stderr
    prepared = json.loads(cli(TOOL, "review-prepare", "--mode", mode, *given, "--root", str(repo), "--json", env=env, cwd=tmp).stdout)["data"]
    review, lenses = Path(prepared["review_dir"]), ["adversarial", "architecture", "product-flow"]
    assert prepared["recommended"] == lenses and ("## Summary" if mode == "spec" else "Retry each") in prepared["source"], prepared
    asked = json.dumps(dict.fromkeys(lenses, ["What happens on a third failure?", "Who retries a non-idempotent call?"]))
    sent = json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=repo).stdout)
    package = (review / "adversarial.in.md").read_text()
    assert sent["ok"] and f"# The {mode} under review" in package and "Retry each failed call twice." in package and "# Diff" not in package, sent
    for lens in lenses:
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "the plan holds"}, "findings": []}))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert done["ok"] and done["data"]["status"] == "done" and done["data"]["verdict"] == "PASS", done
    ledger = [json.loads(line) for line in runs_ledger.read_text().splitlines()]
    assert (ledger[0]["target"], ledger[-1]["report"]) == (str(repo.resolve()), str(review.resolve() / "REVIEW.md")), ledger
    run = read_runs()[0]
    assert set(run.steps) == set(run.completed) == set(lenses), "dispatch ledgers the lenses it sent, finish the answered ones"


def test_a_changes_review_accepts_exactly_its_recommended_lenses_in_its_own_directory(tmp: Path) -> None:
    """Dispatch reads the run's own mode, so the recommended lenses are enough; two runs started together never share
    a directory; every package carries the earlier reviews' rejected findings on the reviewed paths."""
    repo, env = repository(tmp), environment(tmp)
    earlier_review(tmp / "home", tmp / "origin.git")
    (repo / "src" / "a.py").write_text("a\nB\n" + UNCHANGED)
    git(repo, "add", "-A")
    prepare = partial(cli, TOOL, "review-prepare", "--root", str(repo), "--full", "--json", env=env)
    runs = [json.loads(prepare("--mode", mode).stdout)["data"] for mode in ("changes", "self")]
    assert runs[0]["review_dir"] != runs[1]["review_dir"], "a second run in the same second gets its own directory"
    layers = json.loads((Path(runs[0]["review_dir"]) / "layers.json").read_text())["layers"]
    assert [layer["hunks"] for layer in layers] == [[h["id"] for h in runs[0]["hunks"]]] and not runs[0]["layers_prompt"], (
        "one file: prepare writes the one-layer map, so coverage stays enforced"
    )
    asked = json.dumps(dict.fromkeys(runs[0]["recommended"], ["Who calls a?", "What if a is empty?"]))
    sent = cli(TOOL, "review-dispatch", "--review-dir", runs[0]["review_dir"], "--questions", asked, "--json", env=env, cwd=repo)
    assert json.loads(sent.stdout)["ok"], sent.stdout
    packages = {path.stem: package_outcomes(path.read_text()) for path in Path(runs[0]["review_dir"]).glob("*.in.md")}
    shown = ["- [rejected] `src/a.py:2` Timeout unbounded: by design", "- [deferred] `src/a.py:2` Slow path left for later: by design"]
    assert packages and all(found == shown for found in packages.values()), packages
    stuck = Path(runs[1]["review_dir"])
    (stuck / "layers.out.md").write_text('```crew-reply\n{"layers": []}\n```\n')  # a map that failed twice, kept as evidence
    asked = json.dumps(dict.fromkeys(runs[1]["recommended"], ["Who calls a?", "What if a is empty?"]))
    refused = cli(TOOL, "review-dispatch", "--review-dir", str(stuck), "--questions", asked, env=env, cwd=repo)
    assert refused.returncode == 1 and "no_map=true" in refused.stderr and "--no-map" in refused.stderr, refused.stderr
    past = cli(TOOL, "review-dispatch", "--review-dir", str(stuck), "--questions", asked, "--no-map", "--json", env=env, cwd=repo)
    assert json.loads(past.stdout)["ok"], "no_map dispatches past a bad map"


def test_a_pr_review_records_nothing_on_a_task(tmp: Path) -> None:
    """A PR review run from a task's checkout attaches to no task: its finish writes no PROGRESS line anywhere."""
    env = environment(tmp, {"src/a.py": "a\nnew\n"})
    task = tmp / "home" / ".agent" / "tasks" / "T"
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# The checkout's task\n")
    pr = ["--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--task-dir", str(task), "--json"]
    prepared = json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tmp).stdout)["data"]
    review, lenses = Path(prepared["review_dir"]), prepared["recommended"]
    asked = json.dumps(dict.fromkeys(lenses, ["Who calls a?", "What if a is empty?"]))  # exactly the recommended lenses
    sent = json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=tmp).stdout)
    assert sent["ok"] and "crew-task:" not in "".join(sent["data"]["prompts"].values()), sent
    for lens in lenses:
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "it holds"}, "findings": []}))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=tmp).stdout)
    assert done["ok"] and done["data"]["status"] == "done", done
    assert not list((tmp / "home" / ".agent" / "tasks").rglob("PROGRESS.md")), "a PR review logs no METRIC on any task"
    withheld = json.loads((review / "run.json").read_text())["guidance_withheld"]
    assert withheld.startswith("no local checkout") and f"- guidance withheld: {withheld}" in done["data"]["report"], "run.json and the report say why"


@pytest.mark.parametrize(
    ("changed", "why"),
    [
        ({PR_PLUGIN: "  public setup(core: CoreSetup, plugins: StreamsSetupDeps) {"}, f"plugin setup: {PR_PLUGIN}"),
        (
            {"x-pack/platform/plugins/shared/streams/server/lib/di.ts": "    this.container.bind(StreamsClient).toSelf();"},
            "dependency-injection wiring: x-pack/platform/plugins/shared/streams/server/lib/di.ts",
        ),
        ({PR_CORE: "  version: number;\nexport interface DataStreamDefinition {"}, f"a cross-service contract: {PR_CORE}"),
        ({"x-pack/plugins/foo/common/types.ts": "export type Foo = string;"}, "public types: x-pack/plugins/foo/common/types.ts"),
        ({"x-pack/plugins/foo/server/a.ts": "const value = 1;", "x-pack/plugins/foo/server/a.test.ts": "it('works')", "docs/a.md": "x"}, ""),
        ({"x-pack/plugins/foo/server/a.ts": "    this.onClick = this.onClick.bind(this);"}, ""),
        ({"x-pack/plugins/foo/server/a.ts": "  const dataStreams = [];"}, ""),
        ({PR_PLUGIN: "return {};", PR_CORE: "name: string;"}, "spans packages: src/core/packages/data-streams, x-pack/platform/plugins/shared/streams"),
        ({"src/a.ts": "const a = 1;", "package.json": "{}"}, ""),
        ({".github/workflows/ci.yml": "on: push", "src/x": "x"}, ""),
        ({"hooks/x.py": "x = 1", "src/crew/y.py": "y = 1"}, ""),
    ],
)
def test_architecture_is_recommended_from_the_paths_and_the_changed_lines(tmp: Path, changed: dict, why: str) -> None:
    """With the Kibana example setting of src/crew/TOOLS.md, #308191's three signals each select architecture alone,
    as public types do; one package with its tests, a bound handler or a local list named for data streams does not.
    Without a setting, only the generic signals remain."""
    example = re.search(r"^`architecture: (.+?)`$", (ROOT / "src" / "crew" / "TOOLS.md").read_text(), re.M)
    assert example, "src/crew/TOOLS.md ships the Kibana example"
    (tmp / "AGENTS.md").write_text(f"architecture: {example.group(1)}\n")
    kibana, invalid = architecture_lines(tmp, tmp)
    assert structural(list(changed), changed, kibana) == why and not invalid
    assert structural(list(changed), changed, {}) == (why if why.startswith(("spans packages", "public types")) else "")


def test_a_repository_sets_its_architecture_patterns_and_an_invalid_one_falls_back(tmp: Path) -> None:
    """A repository's `architecture:` line names its own idioms; an invalid one falls back to the home config's, which
    the config loader accepts, and the doctor WARNs."""
    repo, agent = tmp / "repo", tmp / "home" / ".agent"
    repo.mkdir()
    agent.mkdir(parents=True)
    (agent / "config.json").write_text(json.dumps({"architecture": {"service wiring": r"\bprovide\("}}))
    changed = {"src/a.ts": "routes.add(handler);\nprovide(Service);"}
    (repo / "AGENTS.md").write_text("# Guide\n\narchitecture: route table=\\broutes\\.add\\(\n")
    lines, invalid = architecture_lines(repo, tmp / "home")
    assert (structural(list(changed), changed, lines), invalid) == ("route table: src/a.ts", "")
    (repo / "AGENTS.md").write_text("architecture: route table=routes.add(\n")
    lines, invalid = architecture_lines(repo, tmp / "home")
    assert structural(list(changed), changed, lines) == "service wiring: src/a.ts" and load_config(agent)["architecture"] == {"service wiring": r"\bprovide\("}
    warned = check_architecture(tmp / "home", repo)
    assert [(line.level, line.area) for line in warned] == [("WARN", "review")] and warned[0].text == invalid and "config.json's applies" in invalid


def pr_from_a_worktree(tmp: Path, env: dict, origin: str, upstream: str = "") -> tuple[dict, Path, Path]:
    """`review-prepare` of acme/widgets#7 from a subdirectory of a worktree whose `origin` is `origin` (and `upstream`,
    when given): the prepared data, the review directory and the worktree."""
    repo, tree = repository(tmp), tmp / "worktree"
    git(repo, "remote", "set-url", "origin", origin)
    if upstream:
        git(repo, "remote", "add", "upstream", upstream)
    git(repo, "worktree", "add", "-q", "--detach", str(tree))
    (tree / "deep").mkdir()
    pr = ["--mode", "pr", "--root", str(tree / "deep"), "--pr", "7", "--repo", "acme/widgets", "--json"]
    prepared = json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tree / "deep").stdout)["data"]
    return prepared, Path(prepared["review_dir"]), tree


def finish_with_an_unsettled_claim(review: Path, lenses: list[str], env: dict, cwd: Path) -> dict:
    """Every lens answers, adversarial with one claim scored too low to act on; finish's data."""
    low = {**finding("A caller passes one argument", 2, "correctness"), "file": f"{PR_LIB}/client.ts", "line": 3, "evidence": f"{PR_LIB}/client.ts:3@aaaaaaa"}
    for lens in lenses:
        found = [low] if lens == "adversarial" else []
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "comment", "clause": "a caller"}, "findings": found}))
    return json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=cwd).stdout)["data"]


FORK, UPSTREAM = "https://github.com/me/widgets-fork.git", "https://github.com/acme/widgets.git"


@pytest.mark.parametrize(
    ("origin", "upstream", "gh", "why"),
    [
        ("https://github.com/me/widgets.git", "", {}, "no local checkout with a remote naming acme/widgets exactly"),
        (FORK, UPSTREAM, {"GH_HEAD_OWNER": "me"}, "the head is in the fork me/widgets"),
        (FORK, UPSTREAM, {"GH_AUTHOR": "colleague"}, "the author colleague is not the gh user me"),
    ],
)
def test_a_pr_head_probe_runs_only_the_owners_own_branch(tmp: Path, origin: str, upstream: str, gh: dict, why: str) -> None:
    """A fork's remote matched by name keeps the guidance but never the probe; a fork's PR and a colleague's PR are
    never probed either: their unsettled claims stay unprobed and `### Reviewers` says why."""
    head = json.loads((PR_308191 / "head.json").read_text())
    env = {**environment(tmp, head["changed"], head["unchanged"], PR_308191 / "pr.diff"), **gh}
    prepared, review, tree = pr_from_a_worktree(tmp, env, origin, upstream)
    run = json.loads((review / "run.json").read_text())
    assert ("checkout" in run, "remote" in run, "guidance_withheld" in run, run["probe_withheld"].startswith(why)) == (False, False, False, True), run
    asked = json.dumps(dict.fromkeys(prepared["recommended"], ["Who calls createStreamsClient?", "What does initializeClient return?"]))
    assert json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--no-map", "--json", env=env, cwd=tree).stdout)["ok"]
    done = finish_with_an_unsettled_claim(review, prepared["recommended"], env, tree)
    assert done["status"] == "done" and f"- not probed: {run['probe_withheld']}" in done["report"], done


def test_a_pr_review_finds_its_checkout_and_reaches_an_unchanged_caller(tmp: Path, monkeypatch, runs_ledger: Path) -> None:
    """A diff shaped like #308191 (plugin setup, DI, a Core data-stream contract), reviewed from a worktree's
    subdirectory whose `origin` is a fork: guidance comes from the checkout through `upstream`, architecture is
    recommended, the changed function's and method's callers are searched, the unchanged caller lands in
    `head/context/` and its excerpt in a package, the caller past the byte cap is named in every package, and the
    owner's own PR is probed in a throwaway worktree at the PR head."""
    head = json.loads((PR_308191 / "head.json").read_text())
    env = environment(tmp, head["changed"], head["unchanged"], PR_308191 / "pr.diff")
    monkeypatch.setattr(review_context, "CONTEXT_BYTES", 300)
    prepared, review, tree = pr_from_a_worktree(tmp, env, FORK, UPSTREAM)
    run = json.loads((review / "run.json").read_text())
    searched = [json.loads(line) for line in (tmp / "gh.log").read_text().splitlines() if "search/code" in line]
    assert {"q=setup", "q=createStreamsClient"} <= {item.split()[0] for call in searched for item in call if item.startswith("q=")}, searched
    assert (Path(run["checkout"]), run["remote"], "guidance_withheld" in run) == (tree.resolve(), "upstream", False), run
    started = [json.loads(line) for line in runs_ledger.read_text().splitlines() if '"start"' in line]
    assert run["target"] == "acme/widgets#7" and [line["target"] for line in started] == ["acme/widgets#7"], (
        "a PR review from a checkout keeps the PR's key, so `crew review close` finds it",
        run,
        started,
    )
    read = {"agent_type": "reviewer-adversarial", "cwd": str(tmp), "input": {"file_path": str(tree / "AGENTS.md")}}
    guard = subprocess.run(
        [sys.executable, "-I", str(ROOT / "hooks" / "lib" / "pr_reads.py"), str(runs_ledger)],
        input=json.dumps(read),
        capture_output=True,
        text=True,
        check=True,
    )
    assert guard.stdout.startswith("deny ") and str(tree.resolve()) in guard.stdout, "the read guard denies the checkout prepare recorded"
    assert str(tree.resolve() / "AGENTS.md") in json.loads((review / "agent-context.json").read_text())["files"]
    assert prepared["recommended"] == ["adversarial", "architecture", "code-quality"] and run["recommended"]["architecture"].startswith("spans packages")
    context, caller, past = review / "head" / "context", f"{PR_ROUTES}/ingest.ts", f"{PR_ROUTES}/bulk.ts"
    assert (context / caller).is_file() and (context / PR_LIB / "init.ts").is_file() and not (context / past).exists(), prepared["summary"]
    assert f"{caller} (6 lines, unchanged: calls createStreamsClient, whose signature changed)" in prepared["head_files"], prepared["head_files"]
    asked = json.dumps(dict.fromkeys(prepared["recommended"], ["Who calls createStreamsClient?", "What does initializeClient return?"]))
    excerpt = json.dumps({"path": caller, "start": 4, "end": 4, "reason": "a caller passes one argument"})
    sent = cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--excerpts", excerpt, "--no-map", "--json", env=env, cwd=tree)
    assert json.loads(sent.stdout)["ok"], sent.stdout
    package = (review / "architecture.in.md").read_text()
    assert f"`{caller}:4@aaaaaaa`" in package and "4: " + "  const client = createStreamsClient(esClient);" in package, package
    assert f"skipped at the 300-byte cap: `{past}`" in package
    assert f"under `{review}/head/`" in package and "## What a PR review reads" in package, "the package states the read rule the hook enforces"
    probe = finish_with_an_unsettled_claim(review, prepared["recommended"], env, tree)
    assert probe["status"] == "probe" and "fetch upstream pull/7/head" in probe["prompt"], probe
    assert f"--detach <a new temporary directory> {'a' * 40}" in probe["prompt"], "the probe runs in a throwaway worktree at the PR head"


def test_context_fetching_notes_every_limit_and_failure_and_never_aborts(tmp: Path, monkeypatch) -> None:
    """A search at its hit limit, callers past the per-signature limit, and a GraphQL batch that times out each leave a
    note in `context.json`; prepare goes on."""
    name, callers = "createStreamsClient", [f"routes/c{index}.ts" for index in range(review_context.SEARCH_HITS)]
    hunks = [{"file": "lib/client.ts", "lines": [{"t": "-", "s": f"export function {name}(a) {{"}, {"t": "+", "s": f"export function {name}(a, b) {{"}]}]

    def ask(_repo: str, _sha: str, paths: list[str]) -> dict:
        if paths[0] != callers[0]:
            raise subprocess.TimeoutExpired("gh", 120)
        blob = {"byteSize": 9, "isBinary": False, "isTruncated": False, "text": f"{name}()"}
        return {f"f{index}": None if path == moved else blob for index, path in enumerate(paths)}

    moved = callers[1]  # on the default branch, where code search looks, but not at the head
    monkeypatch.setattr(review_context, "search", lambda _repo, _name: callers)
    monkeypatch.setattr(review_context, "ask", ask)
    monkeypatch.setattr(review_context, "BATCH", 10)
    record = review_context.fetch_context("acme/widgets", "acme/widgets", "a" * 40, hunks, ["lib/client.ts"], tmp)
    kept = [path for path in callers if path != moved][: review_context.CALLERS]
    assert (
        sorted(record["files"]) == kept
        and record["notes"]
        == [
            f"code search for {name} kept its first {review_context.SEARCH_HITS} hits: other files may use it",
            "10 unchanged files not fetched: Command 'gh' timed out after 120 seconds",
            f"callers of {name} past the first {review_context.CALLERS} not fetched: {', '.join(callers[review_context.CALLERS + 1 : 10])}",
            f"callers of {name} code search found but not fetched at the head: {moved} (absent)",
        ]
        == json.loads((tmp / "context.json").read_text())["notes"]
    ), record


@pytest.mark.parametrize(
    ("path", "module", "paths"),
    [("pkg/mod.py", ".util", ["pkg/util.py", "pkg/util/__init__.py"]), ("pkg/sub/mod.py", "..util", ["pkg/util.py", "pkg/util/__init__.py"])],
)
def test_a_python_relative_import_resolves_from_its_own_package(path: str, module: str, paths: list[str]) -> None:
    assert review_context.resolved(path, module) == paths


def test_a_call_taking_a_callback_is_not_a_changed_signature() -> None:
    lines = [
        {"t": "-", "s": "  setTimeout(function () {"},
        {"t": "+", "s": "  setTimeout(async function () {"},
        {"t": "-", "s": "  setup(core) {"},
        {"t": "+", "s": "  setup(core, plugins: () => void): void {"},
    ]
    assert review_context.changed_signatures([{"file": "a.ts", "lines": lines}]) == ["setup"]


def test_review_prepare_pr_fetches_every_head_file_in_one_gh_call(tmp: Path, monkeypatch) -> None:
    files = {"src/a.py": "a\nnew\n", "index.json": '{"own": true}\n', "img/logo.png": "<binary>", "gone.txt": None}
    env = environment(tmp, files)
    own_temp(tmp, monkeypatch)
    task = tmp / "task"
    task.mkdir()
    (task / "SPEC.md").write_text("---\nstatus: IMPLEMENTING\n---\n\n# Unrelated active task\n")
    done = cli(TOOL, "review-prepare", "--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--task-dir", str(task), env=env, cwd=tmp)
    assert done.returncode == 0, done.stderr
    review = Path(lines(done)[0])
    calls = [json.loads(line) for line in (tmp / "gh.log").read_text().splitlines()]
    assert [call[:2] for call in calls].count(["api", "graphql"]) == 1 and len(calls) == 4, calls
    assert not str(review).startswith(str(task)) and not (task / "review").exists()
    head = review / "head"
    assert (head / "files" / "src" / "a.py").read_text() == "a\nnew\n"
    assert (head / "files" / "index.json").read_text() == '{"own": true}\n'
    index = json.loads((head / "index.json").read_text())["files"]
    assert index["img/logo.png"]["status"] == "binary" and index["gone.txt"]["status"] == "absent"
    config = json.loads((review / "assemble.json").read_text())
    assert config["mode_kind"] == "pr" and "prompt_files" not in config and "repo" not in config
    assert "4 files at aaaaaaa in 1 call" in done.stdout and "src/a.py (2 lines)" in done.stdout, "head_files: each file's line count"
    shown = head_excerpts(review, [{"path": "src/a.py", "start": 2, "end": 2, "reason": "the new line"}])
    assert "`src/a.py:2@aaaaaaa` (the new line)" in shown and "2: new" in shown, shown
    with pytest.raises(ToolError, match="outside its 2 lines; ../x:1-1 is not a PR-head file"):
        head_excerpts(review, [{"path": "src/a.py", "start": 1, "end": 3, "reason": "r"}, {"path": "../x", "start": 1, "end": 1, "reason": "r"}])
    (tmp / "gh.log").unlink()
    moved = cli(TOOL, "review-prepare", "--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", env={**env, "GH_MOVE": "1"}, cwd=tmp)
    assert moved.returncode == 2 and "the PR moved" in moved.stderr
    resolver = cli(TOOL, "pr-read", "--kind", "head", "--pr", "7", "--repo", "acme/widgets", "--out", str(tmp / "resolver"), env=env, cwd=tmp)
    assert resolver.returncode == 0 and (tmp / "resolver" / "files" / "index.json").is_file(), resolver.stderr


def spec_text(tasks: str, note: str) -> str:
    return f"---\nbranch: feat/widgets\nstatus: APPROVED\n---\n\n# Widgets\n\n## Tasks\n{tasks}\n\n{note}\n\n## Hints\n`src/a.py` uses atomic_write.\n"


def spec_with(task: Path, tasks: str, note: str) -> Path:
    task.mkdir(parents=True, exist_ok=True)
    (task / "SPEC.md").write_text(spec_text(tasks, note))
    (task / ".task-id").write_text(json.dumps({"slug": task.name, "branch": "main"}))
    record_status(task, "APPROVED")
    return task


def implement_cli(repo: Path, env: dict, directory: Path, *extra: str) -> subprocess.CompletedProcess:
    return cli(TOOL, "task-prepare", "--stage", "implement", "--root", str(repo), "--task-dir", str(directory), *extra, env=env, cwd=repo)


def test_prepare_implement_refuses_a_shipped_task_whose_pr_merged_before_any_worktree(tmp: Path) -> None:
    repo, env = repository(tmp), environment(tmp)
    task = tmp / "home" / ".agent" / "tasks" / "T1"
    task.mkdir(parents=True)
    (task / "SPEC.md").write_text(spec_text("- [ ] T1: a follow-up.", "").replace("status: APPROVED", "status: DONE"))
    (task / ".task-id").write_text(json.dumps({"slug": "T1", "branch": "feat/widgets"}))
    record_status(task, "DONE")
    task_progress.append_pr(task, "https://github.com/acme/widgets/pull/7")
    refused = implement_cli(repo, {**env, "GH_STATE": "MERGED"}, task, "--where", "worktree")
    assert refused.returncode == 1 and "is MERGED, not OPEN" in refused.stderr, refused.stderr
    assert git(repo, "worktree", "list").count("\n") == 1 and not (tmp / "widgets-feat-widgets").exists()


@pytest.mark.parametrize(
    "lines,expected",
    [
        ("- [ ] **T3**: bold label", [("T3", "bold label")]),
        ("- [ ] T5.11: dotted\n- [ ] T5.12 dotted too", [("T5.11", "dotted"), ("T5.12", "dotted too")]),
        ("- [x] T5.6b: done\n- [ ] T5.6c: letter suffix", [("T5.6c", "letter suffix")]),
        ("- [ ] Do the **first** thing\n- [ ] Second", [("T1", "Do the first thing"), ("T2", "Second")]),
        ("- [ ] 1) From the template", [("T1", "From the template")]),
        ("- [ ] Setup\n- [ ] T3 fix", [("T1", "Setup"), ("T3", "fix")]),  # mixed labels: the ids TASK_RANGE and SCOPE name
        ("- [ ] T1: real\n\n## Notes\n```md\n## Tasks\n- [ ] T9: an example\n```", [("T1", "real")]),
    ],
    ids=["bold", "dotted", "suffix", "unlabelled", "template", "mixed", "fenced"],
)
def test_each_open_task_is_one_step_keyed_by_its_full_label(lines: str, expected: list[tuple[str, str]]) -> None:
    from crew.core.task.task_prepare import plan_batches, task_steps

    plan, _ = plan_batches(f"## Tasks\n{lines}\n", [])
    assert [(step.id, step.title) for step in task_steps(plan)] == expected


def test_prepare_implement_cuts_the_branch_and_writes_the_builder_prompts(tmp: Path) -> None:
    repo = repository(tmp)
    env = environment(tmp)
    tasks = tmp / "home" / ".agent" / "tasks"
    labelled = "- [x] T0: done.\n" + "\n".join(f"- [ ] T{n}: step {n}.\n  - **Verify:** `true`" for n in range(1, 10))
    criteria = (
        "## Acceptance criteria\n### Behavior\n- [ ] T2 adds the flag (`pytest -k flag`)\n- [ ] T3 documents it\n"
        "- [ ] the docs build (`make docs`)\n- [x] T2 keeps the old default\n"
    )
    task = spec_with(tasks / "T1", labelled, f"> Tasks 7 and 8 are atomic — commit together.\n\n{criteria}")
    implement = partial(implement_cli, repo, env)
    asked = implement(task)
    assert asked.returncode == 1 and "error refused [where]" in asked.stderr
    done = implement(task, "--where", "here", "--json")
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)["data"]
    assert Path(data["work_dir"]) == repo.resolve()
    assert "; atomic: T7-T8" in data["summary"], data["summary"]
    assert git(repo, "branch", "--show-current").strip() == "feat/widgets"
    assert json.loads((task / ".task-id").read_text())["branch"] == "feat/widgets"
    assert "IMPLEMENTING" in (task / "SPEC.md").read_text() and (task / "BASELINE.diff").is_file()
    assert not (repo / ".crew-worker.lock").exists()
    dispatches = data["prompts"]
    assert all(len(sent) < 1000 and sent.startswith(f"crew-task: {task.resolve()}\nTASK_RANGE: ") for sent in dispatches), "a dispatch fits a tool result"
    first, second, third = (written(sent) for sent in dispatches)
    assert first.startswith(f"crew-task: {task.resolve()}\nTASK_RANGE: T1-T3\n")
    guidance = first[first.index("## Project guidance") : first.index("## Tasks")]
    assert "run pytest" in guidance and "recall" in guidance, "under the cap, nothing is dropped"
    assert "Guidance collected for: ." in guidance, "no task names a path: the root's guidance, said so"
    assert "TASK_RANGE: T4-T6\n" in second and "T4: step 4" in second
    assert "TASK_RANGE: T7-T9 final" in third and "T7: step 7" in third and "T8: step 8" in third
    assert data["steps"] == [{"id": f"T{n}", "title": f"step {n}.", "active_form": f"Implementing T{n}"} for n in range(1, 10)], "open tasks only"
    other = implement(task, "--branch", "feat/other")
    assert other.returncode == 1 and "feat/widgets" in other.stderr and "feat/other" in other.stderr
    (only,) = json.loads(implement(task, "--tasks", "T2", "T9", "--json").stdout)["data"]["prompts"]
    scoped = written(only)
    from crew.core.task.task_builder_report import report_names, task_range_of

    assert report_names(task_range_of(only)) == ["REPORT.md"] and "TASK_RANGE" not in only, "one batch: no range, a plain REPORT.md"
    assert "\nSCOPE: T2 T9\n" in scoped
    assert "T2: step 2" in scoped and "T9: step 9" in scoped and "T3: step 3" not in scoped, scoped
    owns = scoped.split("## Acceptance criteria this run owns\n", 1)[1]
    assert owns.strip() == "- [ ] T2 adds the flag (`pytest -k flag`)", "a scoped run owns the unchecked criteria citing its ids, whatever the heading"
    assert '"event":"implement_start","tasks":"T2,T9"' in (task / "PROGRESS.md").read_text(), "the stage records the tasks it covers"
    unknown = implement(task, "--tasks", "T0", "T42")
    assert unknown.returncode == 2 and "no open task T0, T42" in unknown.stderr, unknown.stderr
    split = implement(task, "--tasks", "T7")
    assert split.returncode == 1 and "splits an atomic group: add T8" in split.stderr, split.stderr
    dotted = spec_with(tasks / "T4", "\n".join(f"- [ ] {label}: step {label}." for label in ("T4.1", "T4.2", "T4.6", "T5.6c")), "> T4.1 and T4.2 are atomic.")
    (alone,) = json.loads(implement(dotted, "--tasks", "T4.6", "--json").stdout)["data"]["prompts"]
    assert "T4.6: step" in written(alone) and "T4.1: step" not in written(alone), "a dotted id outside the pair: same integer part, not the group"
    pair = implement(dotted, "--tasks", "T4.1", "T5.6c")
    assert pair.returncode == 1 and "splits an atomic group: add T4.2" in pair.stderr, pair.stderr


def test_prepare_batches_and_scopes_by_task_id(tmp: Path) -> None:
    """Batches and spans key on task ids in spec order; an atomic note joins every id it names outside parentheses, bare
    numbers included, and one naming an unknown or a single task refuses before anything is written. The plan is read in
    process; one refusal runs the CLI, for the branch, status and BASELINE it must leave alone."""
    from crew.core.task.task_prepare import plan_batches

    def plan(tasks: str, note: str = "", *scope: str) -> tuple[list[tuple[str, list[tuple[str, str]]]], list[str]]:
        batches, groups = plan_batches(spec_text(tasks, note), list(scope))
        return [(span, [(ident, block) for ident, _, block in chosen]) for span, chosen in batches], groups

    def refusal(tasks: str, note: str, *scope: str) -> str:
        with pytest.raises(ToolError) as refused:
            plan(tasks, note, *scope)
        return str(refused.value)

    labelled = "\n".join(f"- [ ] T{n}: step {n}." for n in range(10))
    ranged, groups = plan(labelled, "> Tasks 4-6 are atomic (see PR 9, review 20261128131242).")
    assert [span for span, _ in ranged] == ["T0-T2", "T3-T3", "T4-T6", "T7-T9 final"], ranged
    assert groups == ["T4-T6"], "parentheses join nothing"
    numbered, _ = plan("\n".join(f"- [ ] Step {n}." for n in range(1, 11)))
    assert [span for span, _ in numbered] == ["T1-T3", "T4-T6", "T7-T9", "T10-T10 final"], "unlabelled tasks batch by their position ids"
    prose, groups = plan(labelled, "> The schema writes stay atomic (temp file + rename) on Python 3.11–3.12.")
    assert len(prose) == 4 and groups == [], "an atomic note naming no tasks, or a version span, is prose"
    assert plan(labelled + "\n- [ ] Fix the flaky test.", "", "T5")[0] == [("", [("T5", "- [ ] T5: step 5.")])], "one unlabelled task renumbers no label"
    assert [span for span, _ in plan(labelled, "", "T1", "T2", "T3")[0]] == [""], "a scope of three is one batch, as unscoped three tasks are"
    assert [span for span, _ in plan("\n".join(f"- [ ] T{n}: step {n}." for n in range(3)))[0]] == [""], "unscoped three tasks: one batch"
    assert "split it into runs of at most 3" in refusal(labelled, "", "T1", "T2", "T3", "T4"), "a scope over the bound refuses"
    assert plan("- [ ] T1: one.\n- [ ] T2: two.", "> T1 and T9 are atomic.")[1] == [], "a small spec ignores an atomic note"
    spread, groups = plan(labelled, "> T1 and T6 are atomic.")
    assert [span for span, _ in spread] == ["T0-T0", "T1-T6", "T7-T9 final"] and groups == ["T1, T6"], "a spread-out pair is not refused by span"
    program = "\n".join(f"- [ ] {label}: step {label}." for label in ("T1", "T2", "T3", *(f"T4.{n}" for n in range(1, 10))))
    paired = "> T4.8, 4.9 are atomic (Phase 4, 2 PRs)."
    split, groups = plan(program, paired)
    assert [(span, [ident for ident, _ in chosen]) for span, chosen in split] == [
        ("T1-T3", ["T1", "T2", "T3"]),
        ("T4.1-T4.3", ["T4.1", "T4.2", "T4.3"]),
        ("T4.4-T4.6", ["T4.4", "T4.5", "T4.6"]),
        ("T4.7-T4.9 final", ["T4.7", "T4.8", "T4.9"]),
    ], "no task in two batches"
    assert groups == ["T4.8-T4.9"], groups
    assert [ident for ident, _ in plan(program, paired, "T2")[0][0][1]] == ["T2"], "a scoped run skips a note naming none of its ids"
    assert "splits an atomic group: add T4.9" in refusal(program, paired, "T4.8"), "a bare number beside a T id is a member"
    oversized = refusal(labelled, "> Tasks 4-6 and 8 are atomic")
    assert "atomic group T4, T5, T6, T8 has 4 tasks" in oversized, "oversized groups refuse"
    assert "split the group in the spec's atomic note or remove the note" in oversized, "the refusal names the remedy"
    overlapping = "> Tasks 3 and 4 are atomic.\n> Tasks 4 and 5 are atomic."
    assert [span for span, _ in plan(labelled, overlapping)[0]] == ["T0-T2", "T3-T5", "T6-T8", "T9-T9 final"], "overlapping groups merge into one batch"
    assert "atomic group T3-T6 has 4 tasks" in refusal(labelled, f"{overlapping}\n> Tasks 5 and 6 are atomic."), "a merged group over the bound refuses"
    assert [span for span, _ in plan(labelled, "> Tasks 3-5 are atomic.")[0]][1] == "T3-T5", "a group of exactly three stays whole"
    for body, note, said in (
        (program, "> T4.6–T4.8 are atomic.", "has a range between dotted ids"),
        (program, "> T4.8 and T4.9b are atomic.", "names unknown T4.9b"),
        (program, "> Tasks 4 and 5 are atomic.", "names unknown T4, T5"),
        (labelled, "> Tasks 14 and 15 are atomic.", "names unknown T14, T15"),
        (program, "> T4.8 stays atomic.", "names one task, T4.8"),
    ):
        assert f"atomic note {note!r} {said}: list the task ids" in refusal(body, note), note
    collides = plan("- [ ] T1: one.\n- [ ] Fix the flaky test.\n- [ ] T2: two.", "", "T3")[0]
    assert collides == [("", [("T3", "- [ ] Fix the flaky test.")])], "an unlabelled task takes the next free id"
    repo, env = repository(tmp), environment(tmp)
    task = spec_with(tmp / "home" / ".agent" / "tasks" / "T6", program, "> T4.6–T4.8 are atomic.")
    refused = implement_cli(repo, env, task)
    assert refused.returncode == 1 and "has a range between dotted ids" in refused.stderr, refused.stderr
    untouched = (git(repo, "branch", "--show-current").strip(), (task / "BASELINE.diff").exists(), "status: APPROVED\n" in (task / "SPEC.md").read_text())
    assert untouched == ("main", False, True), f"refused before the branch, the status and the BASELINE: {untouched}"


def written(dispatch: str) -> str:
    """The prompt file a builder dispatch points at."""
    return Path(dispatch.rsplit("Your prompt is the file ", 1)[1].split(": read it", 1)[0]).read_text(encoding="utf-8")


def test_no_prepared_prompt_leaves_a_hand_filled_entry() -> None:
    """Review and spec take their questions at the call: no prompt or code names a hand-filled entry."""
    grep = ["git", "grep", "--untracked", "-lF", "TODO(prepare)", "--", "agents", "skills", "rules", "src"]
    found = subprocess.run(grep, cwd=ROOT, capture_output=True, text=True, check=False)
    assert found.stdout == "", found.stdout


QUESTIONS = ["Where does retry live?", "How are timeouts set today?", "Which tests cover the client?"]


@pytest.mark.parametrize("questions", [QUESTIONS[:2], QUESTIONS * 2 + ["Who calls it?"], [*QUESTIONS[:2], "  "]], ids=["two", "seven", "two-and-blank"])
def test_prepare_spec_refuses_questions_outside_the_range(tmp: Path, questions: list[str]) -> None:
    repo = repository(tmp)
    agent = tmp / "home" / ".agent"
    agent.mkdir(parents=True)
    refused = cli(TOOL, "task-prepare", "--stage", "spec", "--root", str(repo), "--slug", "x", "--questions", *questions, env=environment(tmp), cwd=tmp)
    assert refused.returncode == 2 and "3 to 6 research questions" in refused.stdout + refused.stderr
    assert not (agent / "tasks").exists(), "a refused call makes no task"


def test_prepare_spec_creates_the_task_and_the_explorer_prompt(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = repository(tmp)
    env = environment(tmp)
    agent = tmp / "home" / ".agent"
    agent.mkdir(parents=True)
    remembered = [
        "--title",
        "Retry calls back off",
        "--body",
        "Retry calls back off exponentially.\n",
        "--keywords",
        "retry",
        "--evidence",
        "x",
        "--no-draft",
    ]  # a durable unit, as an owner-approved add writes it
    assert cli(TOOL.with_name("crew_mem.py"), "init", env=env, cwd=tmp).returncode == 0
    assert cli(TOOL, "mem-write", "--type", "procedure", "--scope", "global", *remembered, env=env, cwd=tmp).returncode == 0
    spec = ["task-prepare", "--stage", "spec", "--root", str(repo), "--slug", "add-retry", "--paths", "src/a.py", "--json"]
    done = cli(TOOL, *spec, "--questions", *QUESTIONS, "--modules", "src/client", env=env, cwd=tmp)
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)["data"]
    task = Path(data["work_dir"])
    assert task.parent == agent / "tasks" and not (task / "SPEC.md").exists()
    identity = json.loads((task / ".task-id").read_text())
    assert identity["slug"] == "add-retry" and identity["branch"] == "main" and identity["uuid"] == task.name
    (text,) = data["prompts"]
    (expect,) = task.glob("spec-agents/*/specwriter-explorer.expect")
    assert text.splitlines()[0].endswith(f" specwriter-explorer {expect.read_text().strip()}") and f"crew-task: {task}" in text
    assert "Keep it small." in text and "3. Which tests cover the client?" in text and "Likely modules: src/client" in text
    (expect.parent / "specwriter-explorer.out.md").write_text("explorer summary\n", encoding="utf-8")  # read before SPEC.md exists
    early = json.loads(cli(TOOL, "spec-agents", "--task-dir", str(task), "--action", "replies", "--json", env=env).stdout)["data"]
    assert early["agents"] == {"specwriter-explorer": "explorer summary\n"}
    (expect.parent / "specwriter-explorer.out.md").unlink()
    (task / "SPEC.md").write_text("# Spec: add retry\n", encoding="utf-8")
    (agent / "config.json").write_text(json.dumps({"mcp": {"docs": ["d1"]}}), encoding="utf-8")  # set after prepare
    critics = json.loads(cli(TOOL, "spec-agents", "--task-dir", str(task), "--action", "dispatch", "--json", env=env).stdout)["data"]["agents"]
    assert sorted(critics) == ["specwriter-adversarial", "specwriter-scope"]
    assert all("# Spec: add retry" in prompt and "## Critic contract" in prompt for prompt in critics.values())
    assert all("## MCP servers" in prompt and "- docs: `d1`" in prompt for prompt in critics.values())
    assert all("Retry calls back off" in prompt[prompt.index("## Recalled patterns") :] for prompt in [*critics.values(), text]), "one recall, shared"
    assert all(f"checkout at `{repo}`" in prompt for prompt in [*critics.values(), text])
    pending = json.loads(cli(TOOL, "spec-agents", "--task-dir", str(task), "--action", "replies", "--json", env=env).stdout)["data"]["pending"]
    assert len(pending) == 3 and all(line.endswith("no reply yet") for line in pending), pending
    from crew.core.task import task_prepare_spec

    monkeypatch.setattr(task_prepare_spec, "TEMPLATES", Path("no-such-skill"))  # neither the checkout's nor the installed one
    missing = cli(TOOL, "task-prepare", "--stage", "spec", "--root", str(repo), "--slug", "x", "--bug", "--questions", *QUESTIONS, env=env, cwd=repo)
    assert missing.returncode == 2 and "error failed [template]" in missing.stderr


def test_spec_authoring_guidance_uses_post_pr_for_pr_only_checks() -> None:
    """The bug template selected during prepare gives CI-only checks metadata, not acceptance checkboxes."""
    from crew.core.task.task_prepare_spec import template_path

    skill = (ROOT / "skills" / "spec-writing" / "SKILL.md").read_text(encoding="utf-8")
    template = template_path("bug-spec-template.md").read_text(encoding="utf-8")
    example = 'post_pr: ["Scout suite passes on stateful classic"]'
    assert example in skill and example in template
    assert "not this list" in skill and "not as acceptance-criteria checkboxes" in template


def test_open_pr_guidance_presents_post_pr_as_informational() -> None:
    """Gate 2 separates post-PR checks from criteria and normal one-PR shipping."""
    skill = (ROOT / "skills" / "crew-open-pr" / "SKILL.md").read_text(encoding="utf-8")
    assert 'artifacts="criteria,spec"' in skill
    assert "**Informational post-PR verification**" in skill
    assert "do not block `DONE`" in skill
    assert "Do not suggest `phase=true` when" in skill
    assert "`post_pr` is a one-PR task's only remaining" in skill
    assert "proof." in skill


LIGHT, BASE = ["code-quality"], ["adversarial", "code-quality"]
ASKED = ["Who calls it?", "What if it is empty?"]


def light_checkout(tmp: Path, setting: str = "") -> tuple[Path, dict]:
    """`repository` on a new branch `feat/light`, where no task resolves; `main` holds a hook file and, with `setting`,
    a `full_review:` line in its AGENTS.md."""
    repo, env = repository(tmp), environment(tmp)
    (repo / "hooks" / "guard").mkdir(parents=True)
    (repo / "hooks" / "guard" / "shell.sh").write_text("guard\n")
    if setting:
        (repo / "AGENTS.md").write_text((repo / "AGENTS.md").read_text() + f"\nfull_review: {setting}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "switch", "-qc", "feat/light")
    return repo, env


def edit(repo: Path, files: dict[str, int]) -> None:
    """Write each path with that many lines, none of them in the base."""
    for path, count in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("".join(f"line {number}\n" for number in range(count)))


def move(repo: Path, old: str, new: str) -> None:
    (repo / new).parent.mkdir(parents=True, exist_ok=True)
    git(repo, "mv", old, new)


def prepared(repo: Path, env: dict, *flags: str, mode: str = "self") -> dict:
    """A prepare's answer, with the run config it wrote as `config`."""
    done = cli(TOOL, "review-prepare", "--mode", mode, "--root", str(repo), "--json", *flags, env=env, cwd=repo)
    assert done.returncode == 0, done.stderr or done.stdout
    data = json.loads(done.stdout)["data"]
    return {**data, "config": json.loads((Path(data["review_dir"]) / "assemble.json").read_text())}


def checkout_task(tmp: Path, branch: str = "feat/light") -> Path:
    """A task under the test HOME that resolves for `repository`'s origin and `branch`."""
    task = tmp / "home" / ".agent" / "tasks" / "LIGHT"
    task.mkdir(parents=True)
    (task / ".task-id").write_text(json.dumps({"repo_remote_url": str(tmp / "origin.git"), "branch": branch}))
    (task / "SPEC.md").write_text("---\nstatus: DONE\n---\n\n# The checkout's task\n")
    return task


def test_light_tier_selects_one_lens_for_a_small_no_task_diff(tmp: Path) -> None:
    """At the limits (5 files, 150 changed lines) one lens is selected, and its reason is the tier's."""
    repo, env = light_checkout(tmp)
    edit(repo, {f"src/new{number}.py": 30 for number in range(5)})
    found, why = prepared(repo, env), "light: 5 files, 150 changed lines"
    assert found["recommended"] == LIGHT and (found["config"]["light"], found["config"]["required"]) == (why, LIGHT), found["summary"]
    assert json.loads((Path(found["review_dir"]) / "run.json").read_text())["recommended"] == {"code-quality": why}


@pytest.mark.parametrize("files", [{f"src/new{number}.py": 1 for number in range(6)}, {"src/big.py": 151}], ids=["six-files", "151-lines"])
def test_light_tier_stops_at_six_files_or_151_lines(tmp: Path, files: dict[str, int]) -> None:
    repo, env = light_checkout(tmp)
    edit(repo, files)
    found = prepared(repo, env)
    assert found["recommended"] == sorted(found["config"]["required"]) == BASE and "light" not in found["config"], found["summary"]
    assert "light:" not in found["summary"] and "full:" not in found["summary"], "past the limits no tier is named"


@pytest.mark.parametrize(
    ("committed", "setting", "unstaged", "lenses", "said"),
    [
        (1, "", {}, LIGHT, "light: 3 files, 3 changed lines"),
        (4, "", {}, BASE, ""),
        (1, "^hooks/", {"hooks/guard/shell.sh": 2}, BASE, "full: full_review ^hooks/ matches hooks/guard/shell.sh"),
    ],
    ids=["within", "six-files", "unstaged-full-review-path"],
)
def test_light_tier_measures_the_branch_in_changes_mode(tmp: Path, committed: int, setting: str, unstaged: dict, lenses: list[str], said: str) -> None:
    """A staged diff of 2 files is light only when the branch's change is: its commits and unstaged edits count too."""
    repo, env = light_checkout(tmp, setting)
    edit(repo, {f"src/done{number}.py": 1 for number in range(committed)})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "earlier slices")
    edit(repo, {"src/staged0.py": 1, "src/staged1.py": 1})
    git(repo, "add", "-A")
    edit(repo, unstaged)
    found = prepared(repo, env, mode="changes")
    assert found["paths"] == ["src/staged0.py", "src/staged1.py"] and found["recommended"] == lenses, found["summary"]
    assert said in found["summary"] and ("light:" in found["summary"]) == (lenses == LIGHT), found["summary"]


@pytest.mark.parametrize("case", ["never-pushed", "reverted"])
def test_a_changes_review_whose_branch_cannot_be_measured_runs_the_full_set(tmp: Path, case: str) -> None:
    """With no base ref to fork from, or a staged change the working tree reverts, prepare still succeeds."""
    if case == "never-pushed":
        repo, env = tmp / "fresh", environment(tmp)
        git(tmp, "init", "-q", "-b", "feat/fresh", str(repo))
        git(repo, "remote", "add", "origin", str(tmp / "origin.git"))
        edit(repo, {"README.md": 1})
        git(repo, "add", "-A")
        git(repo, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "only")
    else:
        repo, env = light_checkout(tmp)
    edit(repo, {"src/staged.py": 1})
    git(repo, "add", "-A")
    if case == "reverted":
        (repo / "src" / "staged.py").unlink()
    found = prepared(repo, env, mode="changes")
    assert found["recommended"] == BASE and "full: the branch's change could not be measured" in found["summary"], found["summary"]


@pytest.mark.parametrize("case", ["task", "task-dir", "detached", "pr"])
def test_light_tier_never_applies_with_a_task_or_in_pr_mode(tmp: Path, case: str) -> None:
    """A small diff that a task owns, a PR's, or one whose task cannot be resolved keeps both lenses; only the resolver
    error is named."""
    repo, env = light_checkout(tmp)
    edit(repo, {"src/new.py": 1})
    if case == "pr":
        env = environment(tmp, {"src/a.py": "a\nnew\n"})
        done = cli(TOOL, "review-prepare", "--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--json", env=env, cwd=tmp)
        found = json.loads(done.stdout)["data"]
    elif case == "detached":
        git(repo, "checkout", "-q", "--detach")
        found = prepared(repo, env)
    else:
        task = checkout_task(tmp, "feat/light" if case == "task" else "another")
        found = prepared(repo, env, *(["--task-dir", str(task)] if case == "task-dir" else []))
    assert found["recommended"] == BASE and "light:" not in found["summary"], found["summary"]
    named = found["summary"].count("Cannot resolve repo and branch") == 1 and "full: the task resolver failed" in found["summary"]
    assert named if case == "detached" else "full:" not in found["summary"], found["summary"]


def test_light_tier_yields_to_a_path_rule(tmp: Path) -> None:
    repo, env = light_checkout(tmp)
    edit(repo, {"skills/x/SKILL.md": 1})
    assert prepared(repo, env)["recommended"] == ["adversarial", "code-quality", "prompt-quality"]


@pytest.mark.parametrize(
    ("setting", "change", "said"),
    [
        ("^hooks/", lambda repo: edit(repo, {"hooks/guard/shell.sh": 2}), "full: full_review ^hooks/ matches hooks/guard/shell.sh"),
        ("^hooks/", lambda repo: move(repo, "hooks/guard/shell.sh", "scripts/shell.sh"), "full: full_review ^hooks/ matches hooks/guard/shell.sh"),
        ("^hooks/(", lambda repo: edit(repo, {"src/new.py": 1}), "AGENTS.md `full_review:` is invalid"),
        ("", lambda repo: edit(repo, {"AGENTS.md": 1}), "full: AGENTS.md changed"),
        ("", lambda repo: move(repo, "AGENTS.md", "docs/GUIDE.md"), "full: AGENTS.md changed"),
    ],
    ids=["path", "renamed-away", "invalid-setting", "agents-md", "agents-md-renamed"],
)
def test_light_tier_yields_to_full_review_paths_and_agents_md(tmp: Path, setting: str, change, said: str) -> None:
    """A `full_review` path keeps every lens under its old name too, an invalid setting keeps them and is named, and
    a change to the root AGENTS.md cannot take its own `full_review` line away."""
    repo, env = light_checkout(tmp, setting)
    change(repo)
    found = prepared(repo, env)
    assert found["recommended"] == BASE and found["summary"].count(said) == 1, found["summary"]


def test_light_tier_yields_to_full(tmp: Path) -> None:
    repo, env = light_checkout(tmp)
    edit(repo, {"src/new.py": 1})
    found = prepared(repo, env, "--full")
    assert found["recommended"] == sorted(found["config"]["required"]) == BASE and "light" not in found["config"], found["summary"]


@pytest.mark.parametrize(
    ("files", "flags", "task", "mode", "said"),
    [
        ({"src/new.py": 1}, [], False, "self", "; light: 1 file, 1 changed line (crew review --full for every lens)"),
        ({"src/new.py": 1}, [], False, "changes", "; light: 1 file, 1 changed line (crew review changes --full for every lens)"),
        ({"src/new.py": 1}, ["--full"], False, "self", "; full: --full"),
        ({"skills/x/SKILL.md": 1}, [], False, "self", "; full: prompt-quality selected (paths: skills/x/SKILL.md)"),
        ({"src/new.py": 1}, [], True, "self", ""),
    ],
    ids=["light", "light-changes", "full-flag", "path-rule", "task"],
)
def test_prepare_summary_names_the_tier(tmp: Path, files: dict[str, int], flags: list[str], task: bool, mode: str, said: str) -> None:
    """The summary ends with the tier and what decided it; a task's review says neither. The `full_review`, AGENTS.md
    and resolver reasons are asserted where their cases are set up."""
    repo, env = light_checkout(tmp)
    edit(repo, files)
    git(repo, "add", "-A")
    if task:
        checkout_task(tmp)
    summary = prepared(repo, env, *flags, mode=mode)["summary"]
    assert summary.endswith(said) and ("light:" in summary or "full:" in summary) == bool(said), summary


def light_review(tmp: Path, *flags: str) -> tuple[Path, dict, Path]:
    """A prepared review of a one-line change where no task resolves: light unless `flags` say otherwise."""
    repo, env = light_checkout(tmp)
    edit(repo, {"src/new.py": 1})
    return repo, env, Path(prepared(repo, env, *flags)["review_dir"])


def dispatched(review: Path, lenses: list[str], env: dict, repo: Path) -> dict:
    asked = json.dumps(dict.fromkeys(lenses, ASKED))
    return json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=repo).stdout)


def finished(review: Path, lenses: list[str], env: dict, repo: Path) -> str:
    """The report of a review whose dispatched `lenses` all approve."""
    assert dispatched(review, lenses, env, repo)["ok"]
    for lens in lenses:
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "it holds"}, "findings": []}))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert done["ok"] and done["data"]["status"] == "done", done
    return done["data"]["report"]


def test_light_dispatch_takes_one_lens_and_a_full_one_still_needs_adversarial(tmp: Path) -> None:
    """Dispatch requires the lenses prepare recorded: the one light lens, both for a full review, and the mode's base
    lenses for a run config written without `required`."""
    repo, env, review = light_review(tmp)
    before = json.loads((review / "assemble.json").read_text())
    older = {key: value for key, value in before.items() if key not in ("required", "light")}
    (review / "assemble.json").write_text(json.dumps(older))
    refused = dispatched(review, LIGHT, env, repo)
    assert not refused["ok"] and "adversarial is required in self mode" in refused["error"]["message"], refused
    (review / "assemble.json").write_text(json.dumps(before))
    sent = dispatched(review, LIGHT, env, repo)
    assert sent["ok"] and list(sent["data"]["prompts"]) == ["reviewer-code-quality"], sent
    full = Path(prepared(repo, env, "--full")["review_dir"])
    refused = dispatched(full, LIGHT, env, repo)
    assert not refused["ok"] and "adversarial is required in self mode" in refused["error"]["message"], refused


def test_light_dispatch_with_more_lenses_is_not_light(tmp: Path) -> None:
    """A lens added to a light run makes it a full review, so Adversarial is required with it."""
    repo, env, review = light_review(tmp)
    refused = dispatched(review, ["code-quality", "prompt-quality"], env, repo)
    assert not refused["ok"] and "adversarial is required in self mode" in refused["error"]["message"], refused
    report = finished(review, ["adversarial", "code-quality", "prompt-quality"], env, repo)
    assert "lenses run: adversarial, code-quality, prompt-quality" in report and "light tier" not in report, report
    review = Path(prepared(repo, env)["review_dir"])
    report = finished(review, BASE, env, repo)
    assert "light" not in json.loads((review / "assemble.json").read_text()) and "lenses run: adversarial, code-quality" in report
    assert "light tier" not in report and "light:" not in report, report


def test_light_review_report_names_the_tier(tmp: Path) -> None:
    repo, env, review = light_review(tmp)
    report = finished(review, LIGHT, env, repo)
    assert "- light tier: one lens ran (1 file, 1 changed line); `crew review --full` runs every lens" in report, report
