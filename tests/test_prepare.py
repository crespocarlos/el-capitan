"""The `prepare` commands: one call sets a stage up, on a temporary repository, with no network.

One test per verb (`review-prepare` in self mode) plus the PR-mode case,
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

from core.review import review_workspace
from core.review.review_capture import GRACE, no_reply
from core.review.review_consolidate import draft
from core.review.review_entries import render_report
from core.review.review_findings import normalize_findings, read_findings
from core.review.review_flow import candidates, cap, head_excerpts, settle
from core.review.review_records import read_runs
from core.review.review_report import coverage, reviewer_lines, run_lines
from core.review.review_vocabulary import DISPOSITION, EMITTED, MAX_FINDINGS, MAX_NITS, OVER_CAP, Label, architecture_lines, structural
from harness.runtime.rules import pr_reads
from lib.cli import ToolError, text
from lib.files import utc_now, utc_stamp
from lib.runtime import RuntimePaths

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "src" / "tools" / "elcap_tool.py"
UNCHANGED = "c\n" * 10  # below the edited line 2: line 9 is in the file and outside every hunk
REPLAYS = Path(__file__).resolve().parent / "fixtures" / "review-replay"  # raw-candidates.json of a real review
PR_308191 = Path(__file__).resolve().parent / "fixtures" / "pr-308191"  # a PR shaped like elastic/kibana#308191
PR_LIB = "x-pack/platform/plugins/shared/streams/server/lib"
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
                      "headRepositoryOwner": {"login": os.environ.get("GH_HEAD_OWNER") or "acme"}, "title": "Guard the widget",
                      "body": "The panel shows only Overview until the space is set up.", "baseRefOid": "c" * 40,
                      "closingIssuesReferences": [{"number": 3, "url": "https://github.com/acme/widgets/issues/3"}]}))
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
        "ELCAP_MEMORY_DIR": None,
        "GH_MOVE": None,
        "GH_AUTHOR": None,
        "GH_HEAD_OWNER": None,
    }


def own_temp(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review directories under `tmp`: the commands run in this process, where `tempfile` caches its directory."""
    (tmp / "t").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp / "t"))


def reply(block: dict | None) -> str:
    """A persona's reply: prose for people, then the elcap-reply block (none: prose only)."""
    return "Read src/a.py.\n" + (f"\n```elcap-reply\n{json.dumps(block)}\n```\n" if block is not None else "")


def unresolved(row: dict) -> dict:
    return {"finding": row["finding"], "result": "unresolved", "reason": "nothing read", "missing": "src/caller.ts"}


def finish_pr(review: Path, env: dict, cwd: Path, decide=unresolved) -> dict:
    """`review-finish` of a PR review; when it asks for the verifier, a reply holding `decide(row)` for each numbered
    finding of its prompt, then finish again. The last envelope."""
    call = ["review-finish", "--review-dir", str(review), "--json"]
    done = json.loads(cli(TOOL, *call, env=env, cwd=cwd).stdout)
    if done.get("data", {}).get("status") != "verify":
        return done
    rows = json.loads(done["data"]["prompt"].split("```json\n", 1)[1].split("\n```", 1)[0])
    (review / "verifier.out.md").write_text(reply({"results": [decide(row) for row in rows]}))
    return json.loads(cli(TOOL, *call, env=env, cwd=cwd).stdout)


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
        and "no persona has replied yet: 4 dispatched (`*.expect`), 0 replies saved yet" in waiting.stderr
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
    handoff = {"lens": "Reviewer-Attack", "file": "src/a.py", "line": 2, "clause": "a retry writes twice"}
    absent = {"lens": "acceptance", "file": "src/a.py", "line": 1, "clause": "the error message names no field"}
    (review / "core.out.md").write_text(reply({"assessment": assessment, "findings": six, "read_beyond": ["src/caller.py"], "handoffs": [handoff, absent]}))
    (review / "attack.out.md").write_text(
        reply({"assessment": assessment, "findings": [{**finding("Anchorless", 4, "other"), "file": ""}, {**finding("Untitled", 4, "other"), "title": ""}]})
    )
    (review / "conventions.out.md").write_text(reply({"assessment": assessment, "findings": [], "read_beyond": []}))
    (review / "prompts.unanswered").write_text("invalid: from an earlier reply\n")
    unknown = {**finding("Cites a hunk nobody wrote", 4, "security"), "line": 1, "evidence": "src/a.py:1", "hunks": ["h99"]}
    (review / "prompts.out.md").write_text(
        reply({"assessment": assessment, "findings": [finding("B may be read twice", 2, "reliability"), unknown], "read_beyond": []})
    )
    first = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert first["ok"] and first["data"]["status"] == "probe" and "B may be read twice" in first["data"]["prompt"], first
    assert (review / "attack.unanswered").read_text() == f"invalid: {VIOLATIONS}\n" and first["data"]["unanswered"] == ["attack"]
    assert first["data"]["reasons"] == {"attack": f"invalid: {VIOLATIONS}"},"the answered lens's stale mark is gone: the resume check below globs them"
    assert '"claim": 1' in first["data"]["prompt"] and first["data"]["completed"] == [], "a probe completes no lens step"
    probe = {"results": [{"claim": 1, "command": "python -c 'print(2)'", "observed": "2", "outcome": "confirmed"}], "tree": "clean"}
    (review / "probe.out.md").write_text(reply(probe))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert done["ok"] and done["data"]["status"] == "done", done
    assert done["data"]["completed"] == ["conventions", "core", "prompts"], "only `done` names the finished lens steps"
    report = done["data"]["report"]
    reviewers = [line for line in report.split("### Reviewers", 1)[1].split("###", 1)[0].splitlines() if line.strip()]
    assert reviewers == [f"- unanswered: attack (invalid: {VIOLATIONS}); resume attack with these violations"], "only what weakens the review"
    record = (review / "details.md").read_text().split("## Run\n\n", 1)[1].splitlines()
    assert record[0].startswith("- prepare: self; ") and record[1:] == [
        "- lenses run: conventions, core, prompts",
        "- skipped: impact (not recommended for this change)",
        "- skipped: acceptance (not recommended for this change)",
        "- core read beyond the package: src/caller.py",
        "- read nothing beyond the package: conventions, prompts",
    ], "no count of a finding not emitted, as every one was emitted; each answered lens's reads"
    assert "### Handoffs\n\n- core → attack (no reply): `src/a.py:2` a retry writes twice\n" in report, "a handoff reaches the report finish writes"
    assert "[needs more info · 3] — Handoff to acceptance: the error message names no field" in report, "a handoff to an absent lens is a finding"
    assert not any(re.fullmatch(r"([\w-]+: )?[\d ]+", line) for line in text(done).splitlines()), "no unexplained numeric line"
    assert all(f"— {title}" in report for title in ("C is never closed", "D is unused")), report
    assert "[attention · 4] — Cites a hunk nobody wrote" in report, "an unknown hunk id is dropped, the finding kept"
    assert "[needs more info · 4] — Nothing changed here" in report and "Relabelled: refused: attention finding 'Nothing changed here' cites no hunk" in report
    assert "[needs more info · 4] — Verified with no sentence" in report, "the bad record is mended and kept, its lens answered"
    assert "[attention · 4] — B is upper case" in report and "[attention · 4] — B may be read twice" in report, report
    assert "A caller outside the diff breaks" in report and "Outside the diff" in report, "kept, never a refusal"
    assert "attack (unanswered)" in report and "Verdict: INCOMPLETE" in report and done["data"]["verdict"] == "INCOMPLETE", report
    finish_after_a_valid_resume(review, env, repo, assessment)


def finish_after_a_valid_resume(review: Path, env: dict, repo: Path, assessment: dict) -> None:
    """The refused lens replies again, validly: finish is no longer INCOMPLETE, names no lens and leaves no mark."""
    (review / "attack.out.md").write_text(reply({"assessment": assessment, "findings": []}))
    again = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert again["ok"] and again["data"]["verdict"] != "INCOMPLETE" and again["data"]["unanswered"] == [], again
    assert "unanswered" not in again["data"]["report"] and not list(review.glob("*.unanswered")), "no stale mark after a valid reply"


def test_prepare_carries_each_hunks_text_within_its_caps() -> None:
    """40 lines a hunk and 400 in all, the cut flagged: a large diff never floods the orchestrator's context."""
    from core.review.review_prepare import HUNK_LINES, HUNKS_LINES, hunk_records

    hunks = [{"id": f"h{n}", "header": "@@", "context": "", "lines": [{"t": "+", "s": str(i)} for i in range(50)]} for n in range(12)]
    records, cut = hunk_records({"files": [{"path": "a.py", "hunkIds": [h["id"] for h in hunks]}], "hunks": hunks})
    sizes = [len(r["text"].splitlines()) for r in records]
    assert cut and sizes[0] == HUNK_LINES and sum(sizes) == HUNKS_LINES and records[0]["file"] == "a.py", sizes


def test_every_label_has_a_disposition_and_the_caps_never_cut_a_blocking_or_attack_attention_finding(tmp: Path) -> None:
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
                "uncapped": lens == "attack",
            }
            for n, lens in enumerate(lenses, 1)
        ]

    def emitted_after_normalize(found: list[dict], pr: bool = False) -> list[str]:
        (tmp / "raw-candidates.json").write_text(json.dumps(found))
        draft(tmp)
        return [f.title for f in normalize_findings(read_findings(tmp / "candidates.json"), ["src/a.py"], pr=pr).findings if f.is_emitted()]

    found = lens_findings(["attack"] * (MAX_FINDINGS + 2) + ["impact"])
    found[0].update(file="src/b.py", evidence="src/b.py:10")  # PR mode relabels it `needs more info` after the cap
    cap(found)
    assert [f["disposition"] for f in found] == ["patch"] * (MAX_FINDINGS + 2) + ["dropped"]
    assert len(emitted_after_normalize(found, pr=True)) == MAX_FINDINGS + 2, "the strict cap emits every attack one"
    found = lens_findings(["impact"] * (MAX_FINDINGS + 1) + ["attack"])
    found[-1]["evidence"] = "src/a.py"  # refused, so relabelled `needs more info` before the cut
    cap(found)
    assert found[-1]["label"] == "needs more info" and found[-1]["disposition"] == "decide", found[-1]
    assert found[-1]["title"] in emitted_after_normalize(found), "a refused attack attention finding is never cut"
    # The lowest label goes first, whatever its score.
    found = [{**finding(f"t{n}", 3, "correctness"), "line": n, "disposition": "patch"} for n in range(MAX_FINDINGS)]
    found.append({**finding("Unsure", 4, "correctness"), "label": "needs more info", "disposition": "decide"})
    cap(found)
    assert [f["title"] for f in found if f["disposition"] == "dropped"] == ["Unsure"], "the lowest label goes first, whatever its score"
    # An attack attention finding the probe leaves unsettled becomes `needs more info`, yet stays `uncapped`: the
    # stamp is read before the probe relabels, so an impact finding is cut in its place.
    assessment = {"word": "approve", "clause": "the change does what its title says"}
    low = {**finding("Unsure race", 2, "reliability"), "line": 99, "evidence": "src/a.py:99"}
    others = [{**finding(f"t{n}", 4, "correctness"), "line": n, "evidence": f"src/a.py:{n}"} for n in range(1, MAX_FINDINGS + 1)]
    (tmp / "attack.out.md").write_text(reply({"assessment": assessment, "findings": [low]}))
    (tmp / "impact.out.md").write_text(reply({"assessment": assessment, "findings": others}))
    found, _ = candidates(tmp, ["attack", "impact"])
    settle([found[0]], None, "no-runtime: the probe cannot run here")
    cap(found)
    assert found[0]["label"] == "needs more info" and found[0]["uncapped"] is True and found[0]["disposition"] in EMITTED, found[0]
    assert sum(f["reason"] == OVER_CAP for f in found if "reason" in f) == 1


@pytest.mark.parametrize(
    ("change", "label", "kept", "refusal"),
    [
        ({"evidence": "src/a.py"}, "needs more info", "decide", "refused: unverified attention finding"),
        ({"label": "nit", "validation": None, "confidence_from": 2}, "nit", "patch", "refused: finding 'Refused' moves its confidence from 2"),
        ({"kind": "bogus"}, "attention", "dropped", "refused: finding 1 has invalid kind"),  # no field or label clears it
    ],
)
def test_a_record_the_gate_refuses_is_mended_and_kept(tmp: Path, change: dict, label: str, kept: str, refusal: str) -> None:
    found = [{**finding("Refused", 4, "correctness"), "disposition": "patch", "persona": "attack", **change}]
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
    ("excerpt", "where", "keeps"),
    [
        ("B = 1\nC = 2", "repo", True),
        ("B = 9", "repo", False),
        ("B = 1\nC = 2", "head", False),
    ],
    ids=["held-at-sha", "not-at-sha", "head-lacks-the-file"],
)
def test_a_reply_excerpt_is_optional_and_kept_only_when_it_holds(tmp: Path, excerpt: str, where: str, keeps: bool) -> None:
    """A finding verified at an `@sha` keeps its label with or without an `excerpt`; a pasted excerpt is kept when no
    PR head was fetched, and in a self or changes review (`repo`) only when whole lines the file holds near the cited
    line at that sha; a fetched head lacking the file keeps none."""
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
    (tmp / "attack.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "fine"}, "findings": [pasted]}))
    found, unanswered = candidates(tmp, ["attack"], str(repo) if checked else "")
    cap(found)
    kept = excerpt if keeps else ""
    assert unanswered == {} and found[0]["label"] == "blocking" and found[0].get("excerpt", "") == kept, found


def test_a_pr_excerpt_comes_from_evidence_not_the_comment_anchor(tmp: Path) -> None:
    """A changed caller can anchor the comment while the verified helper supplies the excerpt."""
    source = tmp / "head" / "files" / "src"
    source.mkdir(parents=True)
    (source / "helper.py").write_text("before\nhelper evidence\nnext\n", encoding="utf-8")
    record = {
        **finding("Caller uses helper unsafely", 4, "correctness"),
        "file": "src/caller.py",
        "line": 8,
        "evidence": "src/helper.py:2@abc1234",
        "excerpt": "pasted helper evidence",
    }
    (tmp / "attack.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "fine"}, "findings": [record]}))
    found, unanswered = candidates(tmp, ["attack"])
    assert unanswered == {} and found[0]["file"] == "src/caller.py"
    assert found[0]["excerpt"] == "before\nhelper evidence\nnext", found[0]


def test_a_lens_with_no_saved_reply_reads_no_reply_yet_and_writes_no_file(tmp: Path) -> None:
    """Only a refused reply leaves `.unanswered`; a lens with no `.out.md` is `no reply yet` in the result and the
    report, which then says nothing to resume."""
    assessment = {"word": "approve", "clause": "fine"}
    (tmp / "attack.out.md").write_text(reply({"assessment": assessment, "findings": []}))
    found, reasons = candidates(tmp, ["attack", "impact"])
    assert found == [] and reasons == {"impact": "no reply yet"} and not list(tmp.glob("*.unanswered")), reasons
    assert "- unanswered: impact (no reply yet)" in reviewer_lines(tmp, ["attack", "impact"], reasons, [])


@pytest.mark.parametrize(
    "env, recorded, stamped, dead",
    [("codex", "codex", "claude-code", True), ("codex", "codex", "codex", False)],
    ids=["another harness ran", "its own harness ran"],
)
def test_a_stale_dispatch_checks_its_own_harness_subagent_stop(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, env: str, recorded: str, stamped: str, dead: bool
) -> None:
    """`elcap tool` takes the dispatching harness from `ELCAP_HARNESS` (the elcap server's registration) and `.expect` records
    it: a stale dispatch is dead capture when that harness ran no subagent_stop since, whatever another harness ran."""
    from core.replies import DISPATCHER, expected, write_expect
    from lib.files import utc_stamp
    from lib.runtime import RuntimePaths
    from tools import elcap_tool

    home, review = tmp / "home", tmp / "review"
    review.mkdir()
    RuntimePaths.default(home).hooks_seen.parent.mkdir(parents=True)
    RuntimePaths.default(home).hooks_seen.write_text(json.dumps({stamped: {"subagent_stop": utc_stamp(time.time())}}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ELCAP_HARNESS", env)
    try:
        with pytest.raises(SystemExit):  # an `elcap tool` run in this environment; the invalid verb ends it after the harness is read
            elcap_tool.main(["no-such-verb"])
        write_expect(review, "attack")
    finally:
        DISPATCHER.set("")  # the next in-process test dispatches from no harness
    os.utime(review / "attack.expect", (STALE, STALE))
    why, hint = no_reply(review, ["attack"])
    assert expected(review, "attack")[1] == recorded, (review / "attack.expect").read_text()
    assert ("capture is not running (codex: " in why) == dead and ("skip the resume" in hint) == dead, (why, hint)


def test_one_defect_seen_from_its_cause_and_its_symptom_in_two_files_is_grouped(tmp: Path) -> None:
    """A finding whose evidence is a line another finding anchors in another file, with a claim word in common, joins
    that finding's group; one citing the same line about something else, or sharing a word without the citation, does
    not."""
    def raised(title: str, path: str, line: int, evidence: str) -> dict:
        return {**finding(title, 4, "correctness"), "file": path, "line": line, "evidence": evidence, "disposition": "patch"}

    found = [
        raised("Menu entries stay visible before setup finishes", "src/store.ts", 40, "src/store.ts:40"),
        raised("Entries visible until the settings page mounts", "src/page.tsx", 90, "src/store.ts:40"),
        raised("Loading state outlives the route change", "src/page.tsx", 120, "src/store.ts:40"),
        raised("Menu ordering differs from the design", "src/menu.ts", 5, "src/menu.ts:5"),
    ]
    (tmp / "raw-candidates.json").write_text(json.dumps(found))
    draft(tmp)
    grouped = json.loads((tmp / "candidates.json").read_text())
    assert [sorted(group["members"]) for group in grouped["groups"]] == [sorted([found[0]["title"], found[1]["title"]])], grouped["groups"]
    assert grouped["groups"][0]["lines"] == [40, 40], "the group's lines are its representative's file's"


@pytest.mark.parametrize("name", ["20261129191729596476.json"])
def test_a_replayed_review_loses_no_attention_finding(tmp: Path, name: str) -> None:
    """A real review's candidates, the old cap's cuts reset to each lens's own label: every attention finding not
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
    said = run_lines(tmp, [], [], found)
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
    with a fixed one, a deferred one elsewhere and a deferred one on `src/a.py`; and a later one, rejected on `src/a.py`."""
    decided(
        RuntimePaths.default(home).reviews / "origin" / "20200101000000000000",
        [
            ("f1", "src/a.py", "Retry loop never ends", "rejected", 5),
            ("f2", "src/a.py", "Fixed long ago", "fixed", 5),
            ("f3", "src/other.py", "Elsewhere", "deferred", 5),
            ("f4", "src/a.py", "Slow path left for later", "deferred", 4),
            ("f1", "src/a.py", "Retry loop never ends", "fixed", 1),
        ],
        "origin",
    )
    decided(RuntimePaths.default(home).reviews / "origin" / "20200102000000000000", [("f5", "src/a.py", "Timeout unbounded", "rejected", 2)], "origin")


def package_outcomes(package: str) -> list[str]:
    """The finding lines of a persona package's `## Prior outcomes` section."""
    return [line for line in package[package.index("\n## Prior outcomes\n") :].split("\n---", 1)[0].splitlines() if line.startswith("- [")]


def test_a_skill_whose_path_pattern_does_not_compile_is_skipped_with_one_line(tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from core.repo.guidance import declared_skills

    for name, pattern in (("good", "\\.py$"), ("bad", "(\\.py")):
        (tmp / "skills" / name).mkdir(parents=True)
        (tmp / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\nskill_paths: '{pattern}'\n---\n", encoding="utf-8")
    assert [name for name, (pattern, _) in declared_skills(tmp).items() if pattern is not None] == ["good"]
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and str(tmp / "skills" / "bad" / "SKILL.md") in err[0] and "(\\.py" in err[0], err


def test_prior_outcomes_keep_the_newest_recent_decisions_of_this_repository_outside_the_prior_round(tmp: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp))
    reviews = (RuntimePaths.default(tmp).reviews / "widgets").resolve()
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
    loose = RuntimePaths.default(tmp).reviews / "x"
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


def test_a_pr_review_lists_the_decisions_of_the_review_just_before_it(tmp: Path) -> None:
    """A self review repeats the newest earlier round in its package, so that round's decisions leave this list; a PR
    review repeats no round, and without them the rejection it just got would be raised again."""
    env = environment(tmp, {"src/a.py": "a\nnew\n"})
    pr = ["--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--json"]
    first = Path(json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tmp).stdout)["data"]["review_dir"])
    decided(first.parent / f"{first.name}1", [("f1", "src/a.py", "Lock held too long", "rejected", 0)], "acme/widgets")  # the round before the next
    second = Path(json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tmp).stdout)["data"]["review_dir"])
    assert (second / review_workspace.PRIOR_OUTCOMES_FILE).read_text() == "- [rejected] `src/a.py:2` Lock held too long: by design\n"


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
    assert "recommended: conventions core prompts" in line
    assert "questions" not in config and "selected" not in config and config["schema_version"] == 1
    whole = json.loads(cli(TOOL, "review-prepare", "--mode", "self", "--root", str(repo), "--json", env=env, cwd=repo).stdout)["data"]
    assert "src/parent.py" in whole["paths"] and whole["recommended"] == ["conventions", "core", "prompts"]
    assert any(h["file"] == "src/a.py" and "+B" in h["text"] for h in whole["hunks"]), whole["hunks"] and whole["spine"] is False and "memory" in whole
    assert Path(whole["review_dir"]).parent == RuntimePaths.default(tmp / "home").reviews / "widgets"
    asked = ["Does a question left unwritten stop assembly?", "Who reads src/a.py?"]
    wrong = {"attack": asked[:1], "impact": asked * 3, "explorer": asked}
    prepared = (review / "assemble.json").read_text()
    refused = cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", json.dumps(wrong), "--size-gate", "Size gate: spine", env=env)
    problems = (
        "explorer is not a lens",
        "core is required in self mode",
        "attack has 1 question(s)",
        "impact has 6 question(s)",
        "prepare wrote the size gate",
    )
    assert refused.returncode == 1 and all(problem in refused.stderr for problem in problems), refused.stderr
    assert not list(review.glob("*.in.md")) and (review / "assemble.json").read_text() == prepared, "refused before assembly"
    lenses = ["core", "conventions", "attack", "prompts"]  # attack not required, but any lens may be added
    sent = cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", json.dumps(dict.fromkeys(lenses, asked)), "--json", env=env)
    assert json.loads((review / "assemble.json").read_text())["selected"] == sorted(lenses), "finish reads the dispatched lenses"
    for persona in lenses:
        text = (review / f"{persona}.in.md").read_text()
        assert text[text.rindex("## Questions for this lens") :].endswith(f"1. {asked[0]}\n2. {asked[1]}\n"), persona
    data = json.loads(sent.stdout)["data"]
    assert list(data["prompts"]) == [f"reviewer-{lens}" for lens in lenses]
    for persona, prompt in zip(lenses, data["prompts"].values(), strict=True):  # under 1 KB beside its questions: it points at the package
        listed = f"\n1. {asked[0]}\n2. {asked[1]}\n"
        assert prompt.startswith(f"elcap-review-out: {review} {persona} ") and str(review / f"{persona}.in.md") in prompt
        assert listed in prompt, "the lens sees its questions before the evidence, as well as last in its package"
        assert prompt.index(listed) < prompt.index('"Your reply" section') and len(prompt.encode()) - len(listed.encode()) < 1024
        assert '"Your reply" section' in prompt and "`elcap-reply`" in prompt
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
    review, lenses = Path(prepared["review_dir"]), ["acceptance", "attack", "impact"]
    assert prepared["recommended"] == lenses and ("## Summary" if mode == "spec" else "Retry each") in prepared["source"], prepared
    asked = json.dumps(dict.fromkeys(lenses, ["What happens on a third failure?", "Who retries a non-idempotent call?"]))
    sent = json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=repo).stdout)
    package = (review / "attack.in.md").read_text()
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
    assert [layer["hunks"] for layer in layers] == [[h["id"] for h in runs[0]["hunks"]]], "prepare writes the map, so coverage stays enforced"
    asked = json.dumps(dict.fromkeys(runs[0]["recommended"], ["Who calls a?", "What if a is empty?"]))
    sent = cli(TOOL, "review-dispatch", "--review-dir", runs[0]["review_dir"], "--questions", asked, "--json", env=env, cwd=repo)
    assert json.loads(sent.stdout)["ok"], sent.stdout
    packages = {path.stem: package_outcomes(path.read_text()) for path in Path(runs[0]["review_dir"]).glob("*.in.md")}
    shown = ["- [rejected] `src/a.py:2` Timeout unbounded: by design", "- [deferred] `src/a.py:2` Slow path left for later: by design"]
    assert packages and all(found == shown for found in packages.values()), packages


def test_a_pr_review_without_a_local_checkout_says_why_guidance_is_withheld(tmp: Path) -> None:
    env = environment(tmp, {"src/a.py": "a\nnew\n"})
    pr = ["--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--json"]
    prepared = json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tmp).stdout)["data"]
    review, lenses = Path(prepared["review_dir"]), prepared["recommended"]
    asked = json.dumps(dict.fromkeys(lenses, ["Who calls a?", "What if a is empty?"]))  # exactly the recommended lenses
    sent = json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=tmp).stdout)
    assert sent["ok"], sent
    link_finding = {
        **finding("Changed line lacks a guard", 4, "correctness"),
        "line": 1,
        "evidence": "src/a.py:1@aaaaaaa",
        "excerpt": "a",
        "comment": "When this value is missing, the caller proceeds without a guard.",
    }
    for index, lens in enumerate(lenses):
        findings = [link_finding] if index == 0 else []
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "approve", "clause": "it holds"}, "findings": findings}))
    done = finish_pr(review, env, tmp)
    assert done["ok"] and done["data"]["status"] == "done", done
    withheld = json.loads((review / "run.json").read_text())["guidance_withheld"]
    assert withheld.startswith("no local checkout") and f"- guidance withheld: {withheld}" in done["data"]["report"], "run.json and the report say why"
    report = done["data"]["report"]
    assert "https://github.com/acme/widgets/blob/" + "a" * 40 + "/src/a.py#L1" in report


@pytest.mark.parametrize(
    ("changed", "why"),
    [
        (
            {"x-pack/platform/plugins/shared/streams/server/lib/di.ts": "    this.container.bind(StreamsClient).toSelf();"},
            "dependency-injection wiring: x-pack/platform/plugins/shared/streams/server/lib/di.ts",
        ),
        ({PR_CORE: "  version: number;\nexport interface DataStreamDefinition {"}, f"a cross-service contract: {PR_CORE}"),
        ({"x-pack/plugins/foo/common/types.ts": "export type Foo = string;"}, "public types: x-pack/plugins/foo/common/types.ts"),
        ({"x-pack/plugins/foo/server/a.ts": "    this.onClick = this.onClick.bind(this);"}, ""),
        ({PR_PLUGIN: "return {};", PR_CORE: "name: string;"}, "spans packages: src/core/packages/data-streams, x-pack/platform/plugins/shared/streams"),
    ],
)
def test_impact_is_recommended_from_the_paths_and_the_changed_lines(tmp: Path, changed: dict, why: str) -> None:
    """With the Kibana example setting of src/TOOLS.md, each signal selects impact alone; a bound handler
    does not. Without a setting, only the generic signals remain."""
    example = re.search(r"^`architecture: (.+?)`$", (ROOT / "src" / "TOOLS.md").read_text(), re.M)
    assert example, "src/TOOLS.md ships the Kibana example"
    (tmp / "AGENTS.md").write_text(f"architecture: {example.group(1)}\n")
    kibana, invalid = architecture_lines(tmp, tmp)
    assert structural(list(changed), changed, kibana) == why and not invalid
    assert structural(list(changed), changed, {}) == (why if why.startswith(("spans packages", "public types")) else "")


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
    """Every lens answers, core with one claim scored too low to act on; finish's data."""
    low = {**finding("A caller passes one argument", 2, "correctness"), "file": f"{PR_LIB}/client.ts", "line": 3, "evidence": f"{PR_LIB}/client.ts:3@aaaaaaa"}
    for lens in lenses:
        found = [low] if lens == "core" else []
        (review / f"{lens}.out.md").write_text(reply({"assessment": {"word": "comment", "clause": "a caller"}, "findings": found}))
    return finish_pr(review, env, cwd)["data"]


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
    assert json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=tree).stdout)["ok"]
    done = finish_with_an_unsettled_claim(review, prepared["recommended"], env, tree)
    assert done["status"] == "done" and f"- not probed: {run['probe_withheld']}" in done["report"], done


def test_a_pr_review_finds_its_checkout_and_prefetches_no_unchanged_file(tmp: Path, runs_ledger: Path) -> None:
    """A diff shaped like #308191 (plugin setup, DI, a Core data-stream contract), reviewed from a worktree's
    subdirectory whose `origin` is a fork: guidance comes from the checkout through `upstream`, impact is
    recommended, no unchanged file is searched for or fetched (a package says how a lens fetches one), and the
    owner's own PR is probed in a throwaway worktree at the PR head."""
    head = json.loads((PR_308191 / "head.json").read_text())
    env = environment(tmp, head["changed"], head["unchanged"], PR_308191 / "pr.diff")
    prepared, review, tree = pr_from_a_worktree(tmp, env, FORK, UPSTREAM)
    run = json.loads((review / "run.json").read_text())
    assert not [line for line in (tmp / "gh.log").read_text().splitlines() if "search/code" in line], "no code search runs at prepare"
    assert (Path(run["checkout"]), run["remote"], "guidance_withheld" in run) == (tree.resolve(), "upstream", False), run
    started = [json.loads(line) for line in runs_ledger.read_text().splitlines() if '"start"' in line]
    assert run["target"] == "acme/widgets#7" and [line["target"] for line in started] == ["acme/widgets#7"], (
        "a PR review from a checkout keeps the PR's key, so `elcap review close` finds it",
        run,
        started,
    )
    read = {"agent_type": "reviewer-attack", "cwd": str(tmp), "input": {"file_path": str(tree / "AGENTS.md")}}
    guard = pr_reads.verdict(read, str(runs_ledger))
    assert str(tree.resolve()) in guard, "the read guard denies the checkout prepare recorded"
    assert str(tree.resolve() / "AGENTS.md") in json.loads((review / "agent-context.json").read_text())["files"]
    assert prepared["recommended"] == ["conventions", "core", "impact"] and run["recommended"]["impact"].startswith("spans packages")
    assert not (review / "head" / "context").exists() and not any("unchanged" in line for line in prepared["head_files"]), prepared["head_files"]
    asked = json.dumps(dict.fromkeys(prepared["recommended"], ["Who calls createStreamsClient?", "What does initializeClient return?"]))
    sent = cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=tree)
    assert json.loads(sent.stdout)["ok"], sent.stdout
    package = (review / "impact.in.md").read_text()
    assert f'review_head_read(review_dir="{review}"' in package, "the package says how to fetch an unchanged file"
    assert f"under `{review}/head/`" in package and "## What a PR review reads" in package, "the package states the read rule the hook enforces"
    probe = finish_with_an_unsettled_claim(review, prepared["recommended"], env, tree)
    assert probe["status"] == "probe" and "fetch upstream pull/7/head" in probe["prompt"], probe
    assert f"--detach <a new temporary directory> {'a' * 40}" in probe["prompt"], "the probe runs in a throwaway worktree at the PR head"


def test_review_prepare_pr_fetches_every_head_file_in_one_gh_call(tmp: Path, monkeypatch) -> None:
    files = {"src/a.py": "a\nnew\n", "index.json": '{"own": true}\n', "img/logo.png": "<binary>", "gone.txt": None}
    env = environment(tmp, files)
    own_temp(tmp, monkeypatch)
    done = cli(TOOL, "review-prepare", "--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", env=env, cwd=tmp)
    assert done.returncode == 0, done.stderr
    review = Path(lines(done)[0])
    calls = [json.loads(line) for line in (tmp / "gh.log").read_text().splitlines()]
    assert [call[:2] for call in calls].count(["api", "graphql"]) == 1 and len(calls) == 4, calls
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


LIGHT, BASE = ["core"], ["conventions", "core"]
FULL = ["attack", "conventions", "core"]  # a full code review adds the `full` lenses to the base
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


def test_light_tier_selects_one_lens_for_a_small_no_task_diff(tmp: Path) -> None:
    """At the limits (5 files, 150 changed lines) one lens is selected, and its reason is the tier's."""
    repo, env = light_checkout(tmp)
    edit(repo, {f"src/new{number}.py": 30 for number in range(5)})
    found, why = prepared(repo, env), "light: 5 files, 150 changed lines"
    assert found["recommended"] == LIGHT and (found["config"]["light"], found["config"]["required"]) == (why, LIGHT), found["summary"]
    assert json.loads((Path(found["review_dir"]) / "run.json").read_text())["recommended"] == {"core": why}


def test_a_spec_on_a_small_code_review_adds_acceptance(tmp: Path) -> None:
    """The light tier would otherwise leave the change unchecked against the spec it was given."""
    repo, env = light_checkout(tmp)
    edit(repo, {"src/new.py": 3})
    (tmp / "SPEC.md").write_text("# Spec\n")

    assert set(prepared(repo, env, "--spec", str(tmp / "SPEC.md"))["recommended"]) == {"core", "conventions", "acceptance"}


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
        (4, "", {}, BASE, ""),
        (1, "^hooks/", {"hooks/guard/shell.sh": 2}, FULL, "full: full_review ^hooks/ matches hooks/guard/shell.sh"),
    ],
    ids=["six-files", "unstaged-full-review-path"],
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
    assert said in found["summary"] and ("light:" in found["summary"]) == said.startswith("light:"), found["summary"]


def test_a_changes_review_whose_branch_cannot_be_measured_runs_the_full_set(tmp: Path) -> None:
    """With no base ref to fork from, prepare still succeeds and does not go light."""
    repo, env = tmp / "fresh", environment(tmp)
    git(tmp, "init", "-q", "-b", "feat/fresh", str(repo))
    git(repo, "remote", "add", "origin", str(tmp / "origin.git"))
    edit(repo, {"README.md": 1})
    git(repo, "add", "-A")
    git(repo, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "only")
    edit(repo, {"src/staged.py": 1})
    git(repo, "add", "-A")
    found = prepared(repo, env, mode="changes")
    assert found["recommended"] == BASE and "not light: the branch's change could not be measured" in found["summary"], found["summary"]


def test_a_round_keeps_the_full_lenses_its_branch_needs(tmp: Path) -> None:
    """A fix round whose own change misses the `full_review` path the branch touched still gets the full lenses."""
    repo, env = light_checkout(tmp, "^hooks/")
    edit(repo, {"hooks/guard/shell.sh": 2, **{f"src/new{number}.py": 40 for number in range(6)}})
    first = prepared(repo, env)
    assert first["recommended"] == FULL, first["summary"]
    finish_round(first["review_dir"])
    edit(repo, {f"src/new{number}.py": 41 for number in range(6)})
    found = prepared(repo, env)
    assert found["recommended"] == sorted(found["config"]["required"]) == FULL, found["summary"]
    assert "full: full_review ^hooks/ matches hooks/guard/shell.sh" in found["summary"], found["summary"]


def finish_round(review: str) -> None:
    """Mark a prepared review finished, as `review-finish` does: its report exists."""
    (Path(review) / "REVIEW.md").write_text("Verdict: PASS\n")


@pytest.mark.parametrize(
    ("finished", "lenses", "said"),
    [(True, LIGHT, "light: 1 file, 3 changed lines since review "), (False, BASE, "")],
    ids=["fix-round", "first-review"],
)
def test_light_tier_measures_a_follow_up_round_since_the_last_finished_review(tmp: Path, finished: bool, lenses: list[str], said: str) -> None:
    """A branch over the limits gets every lens on its first review; a later round whose change since the last finished
    review is within the limits gets one."""
    repo, env = light_checkout(tmp)
    edit(repo, {f"src/new{number}.py": 40 for number in range(6)})
    first = prepared(repo, env)
    assert first["recommended"] == BASE, first["summary"]
    if finished:
        finish_round(first["review_dir"])
    edit(repo, {"src/new0.py": 3})
    found = prepared(repo, env)
    assert found["recommended"] == lenses, found["summary"]
    assert said in found["summary"] if said else "light:" not in found["summary"], found["summary"]


@pytest.mark.parametrize("rounds", [[(5, 10), (5, 10), (1, 10)], [(1, 150), (1, 150), (1, 1)]], ids=["files", "lines"])
def test_light_rounds_are_bounded_by_their_drift_from_the_last_full_review(tmp: Path, rounds: list[tuple[int, int]]) -> None:
    """Rounds that are each within the light limits stop being light once they add up to over twice the limits since
    the last review that did not run light: exactly at the bound is light, one over is not, and the not-light review
    becomes the new measuring point. Would catch drift measured from the last light round, so it never accumulates."""
    repo, env = light_checkout(tmp)
    edit(repo, {f"src/base{number}.py": 40 for number in range(6)})
    first = prepared(repo, env)
    assert first["recommended"] == BASE and not first["config"].get("light"), first["summary"]
    finish_round(first["review_dir"])
    seen = []
    for index, (count, size) in enumerate(rounds):
        edit(repo, {f"src/r{index}_{number}.py": size for number in range(count)})
        found = prepared(repo, env)
        seen.append(found)
        finish_round(found["review_dir"])
    assert [bool(found["config"].get("light")) for found in seen] == [True, True, False], [found["summary"] for found in seen]
    assert f"since last full review {Path(first['review_dir']).name}" in seen[2]["summary"], seen[2]["summary"]
    assert seen[2]["recommended"] == BASE
    edit(repo, {"src/after.py": 1})
    after = prepared(repo, env)
    assert f"light: 1 file, 1 changed line since review {Path(seen[2]['review_dir']).name}" in after["summary"], after["summary"]


def test_light_tier_yields_to_a_path_rule(tmp: Path) -> None:
    repo, env = light_checkout(tmp)
    edit(repo, {"skills/x/SKILL.md": 1})
    assert prepared(repo, env)["recommended"] == ["conventions", "core", "prompts"]


@pytest.mark.parametrize(
    ("setting", "change", "said"),
    [
        ("^hooks/", lambda repo: move(repo, "hooks/guard/shell.sh", "scripts/shell.sh"), "full: full_review ^hooks/ matches hooks/guard/shell.sh"),
        ("^hooks/(", lambda repo: edit(repo, {"src/new.py": 1}), "AGENTS.md `full_review:` is invalid"),
        ("", lambda repo: edit(repo, {"AGENTS.md": 1}), "full: AGENTS.md changed"),
    ],
    ids=["renamed-away", "invalid-setting", "agents-md"],
)
def test_light_tier_yields_to_full_review_paths_and_agents_md(tmp: Path, setting: str, change, said: str) -> None:
    """A `full_review` path adds the full lenses under its old name too, an invalid setting adds them and is named, and
    a change to the root AGENTS.md cannot take its own `full_review` line away."""
    repo, env = light_checkout(tmp, setting)
    change(repo)
    found = prepared(repo, env)
    assert found["recommended"] == FULL and found["summary"].count(said) == 1, found["summary"]


def light_review(tmp: Path) -> tuple[Path, dict, Path]:
    """A prepared light review of a one-line change."""
    repo, env = light_checkout(tmp)
    edit(repo, {"src/new.py": 1})
    return repo, env, Path(prepared(repo, env)["review_dir"])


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


def test_light_dispatch_takes_one_lens_and_a_full_one_needs_the_full_lenses(tmp: Path) -> None:
    """Dispatch requires the lenses prepare recorded: the one light lens, the full lenses too for a full review, and
    the mode's base lenses for a run config written without `required`."""
    repo, env, review = light_review(tmp)
    before = json.loads((review / "assemble.json").read_text())
    older = {key: value for key, value in before.items() if key not in ("required", "light")}
    (review / "assemble.json").write_text(json.dumps(older))
    refused = dispatched(review, ["prompts"], env, repo)
    assert not refused["ok"] and "core is required in self mode" in refused["error"]["message"], refused
    (review / "assemble.json").write_text(json.dumps(before))
    sent = dispatched(review, LIGHT, env, repo)
    assert sent["ok"] and list(sent["data"]["prompts"]) == ["reviewer-core"], sent
    # `--full` yields no light tier, and dispatch then needs the full lenses.
    found = prepared(repo, env, "--full")
    assert found["recommended"] == sorted(found["config"]["required"]) == FULL and "light" not in found["config"], found["summary"]
    refused = dispatched(Path(found["review_dir"]), LIGHT, env, repo)
    assert not refused["ok"] and "attack is required in self mode" in refused["error"]["message"], refused
    # A lens added to a light run makes it a full review, which needs the base lenses.
    report = finished(Path(prepared(repo, env)["review_dir"]), ["conventions", "core", "prompts"], env, repo)
    assert "### Reviewers" not in report, "every lens answered a full review: nothing to warn about"


def nit(title: str, file: str, line: int) -> dict:
    return {**finding(title, 4, "other"), "label": "nit", "file": file, "line": line, "evidence": f"{file}:{line}", "comment": "The rule says so."}


def test_a_large_diff_gives_a_split_lens_several_reviewers_and_one_report(tmp: Path) -> None:
    """Each reviewer of the split lens sees its own files, all of them together every file, and core still the whole
    diff; one rule broken in both parts is one nit naming both places, and a part nobody answered is named."""
    repo, env = light_checkout(tmp)
    files = {f"src/new{number}.py": 300 for number in range(3)}
    edit(repo, files)
    found = prepared(repo, env)
    review, lenses = Path(found["review_dir"]), found["recommended"]
    sent = dispatched(review, lenses, env, repo)
    assert sent["ok"], sent
    prompts, parts = sent["data"]["prompts"], ["conventions", "conventions-2", "conventions-3"]
    assert set(prompts) == {"reviewer-core", "reviewer-conventions", "reviewer-conventions#2", "reviewer-conventions#3"}
    assert prompts["reviewer-conventions#2"].startswith(f"elcap-review-out: {review} conventions-2 ")
    shown = [[path for path in files if f"diff --git a/{path}" in (review / f"{part}.in.md").read_text()] for part in parts]
    assert shown == [[path] for path in files], "every file with exactly one of them"
    assert all(f"diff --git a/{path}" in (review / "core.in.md").read_text() for path in files)
    held = {"word": "comment", "clause": "two names differ"}
    (review / "core.out.md").write_text(reply({"assessment": {**held, "word": "approve"}, "findings": []}))
    first, second = nit("Unit in the name", "src/new0.py", 7), nit("Unit in the name", "src/new1.py", 9)
    (review / "conventions.out.md").write_text(reply({"assessment": held, "findings": [first, {**first, "line": 8, "evidence": "src/new0.py:8"}]}))
    (review / "conventions-2.out.md").write_text(reply({"assessment": held, "findings": [second]}))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=repo).stdout)
    assert done["ok"] and done["data"]["unanswered"] == ["conventions-3"], done
    kept = json.loads((review / "consolidation.json").read_text())["findings"]
    assert [(one["file"], one["line"], one["disposition"]) for one in kept] == [
        ("src/new0.py", 7, "patch"),
        ("src/new0.py", 8, "merged"),
        ("src/new1.py", 9, "merged"),
    ], kept
    assert "Also at `src/new0.py:8`, `src/new1.py:9`." in kept[0]["comment"], kept


@pytest.mark.parametrize(("mode", "lens", "cut"), [("self", "conventions", 0), ("pr", "conventions", 3), ("self", "core", 3)])
def test_a_self_review_reports_every_conventions_nit(tmp: Path, mode: str, lens: str, cut: int) -> None:
    """The author fixes them before the PR opens. They take no slot from the severity findings, whose own cap holds."""
    held = {"word": "comment", "clause": "names differ"}
    nits = [nit(f"Rule {number}", "src/a.py", 10 * number) for number in range(1, MAX_NITS + 4)]
    severe = [{**finding(f"t{n}", 4, "correctness"), "line": 500 + 10 * n, "evidence": f"src/a.py:{500 + 10 * n}"} for n in range(MAX_FINDINGS + 1)]
    (tmp / f"{lens}.out.md").write_text(reply({"assessment": held, "findings": nits}))
    (tmp / "impact.out.md").write_text(reply({"assessment": held, "findings": severe}))
    found, _ = candidates(tmp, [lens, "impact"], mode=mode)
    cap(found)
    past = [f["label"] for f in found if f.get("reason") == OVER_CAP]
    assert (past.count("nit"), past.count("attention")) == (cut, 1), past
    (tmp / "raw-candidates.json").write_text(json.dumps(found))
    draft(tmp)
    kept = [f for f in normalize_findings(read_findings(tmp / "candidates.json"), ["src/a.py"]).findings if f.is_emitted()]
    assert len(kept) == len(nits) - cut + MAX_FINDINGS, "the strict check accepts what the cut kept"


def test_the_light_lens_gets_the_line_checks_a_conventions_reviewer_would(tmp: Path) -> None:
    repo, env = light_checkout(tmp)
    (repo / "src" / "a.test.ts").write_text("describe(readRows, () => {\n  run();\n});\n")
    found = prepared(repo, env)
    assert found["recommended"] == LIGHT and dispatched(Path(found["review_dir"]), LIGHT, env, repo)["ok"]
    package = (Path(found["review_dir"]) / "core.in.md").read_text()
    assert "## Line checks" in package and "`src/a.test.ts:1`" in package


def test_what_changed_since_the_last_review_is_told_per_branch(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Content, not commits, decides: committing what was reviewed changes nothing, an edit after it does. Another
    branch of the same checkout has no review, and neither has one whose review never finished."""
    from core.repo.api import repo_facts

    repo, env = light_checkout(tmp)
    monkeypatch.setenv("HOME", env["HOME"])

    def unreviewed() -> list[str] | None:
        return repo_facts(str(repo), "unreviewed").unreviewed

    edit(repo, {"src/one.py": 2, "src/two.py": 2})
    review = prepared(repo, env)["review_dir"]
    edit(repo, {"src/two.py": 3})
    git(repo, "add", "-A")
    assert unreviewed() == [], "a review that never finished read nothing for anyone"
    finish_round(review)
    assert unreviewed() == ["src/two.py"]
    git(repo, "commit", "-qm", "both")
    edit(repo, {"src/three.py": 1})
    git(repo, "add", "-A")
    assert unreviewed() == ["src/three.py", "src/two.py"]
    git(repo, "switch", "-qc", "feat/other")
    assert unreviewed() == []


@pytest.mark.parametrize("base", ["feat/parent", "HEAD~1"])
def test_a_stacked_branch_is_counted_from_the_base_its_review_was_given(tmp: Path, monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    """The parent's file is never listed, and a base relative to HEAD still means the same commit after the next one."""
    from core.repo.api import repo_facts

    repo, env = light_checkout(tmp)
    monkeypatch.setenv("HOME", env["HOME"])
    git(repo, "switch", "-qc", "feat/parent")
    for branch, path in (("feat/parent", "src/parent.py"), ("feat/child", "src/one.py")):
        git(repo, "switch", "-q", *([] if branch == "feat/parent" else ["-c"]), branch)
        edit(repo, {path: 2})
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", path)
    finish_round(prepared(repo, env, "--base", base)["review_dir"])
    assert repo_facts(str(repo), "unreviewed").unreviewed == []
    edit(repo, {"src/one.py": 3})
    for path in ("src/one.py", "src/two.py"):
        edit(repo, {path: 3})
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", f"edit {path}")
    assert repo_facts(str(repo), "unreviewed").unreviewed == ["src/one.py", "src/two.py"]


def test_a_staged_review_reads_the_index_and_leaves_the_branch_review_standing(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from core.repo.api import repo_facts

    repo, env = light_checkout(tmp)
    monkeypatch.setenv("HOME", env["HOME"])
    edit(repo, {"src/one.py": 2, "src/two.py": 2})
    git(repo, "add", "-A")
    finish_round(prepared(repo, env)["review_dir"])
    git(repo, "commit", "-qm", "both")
    edit(repo, {"src/two.py": 3})
    git(repo, "add", "-A")
    edit(repo, {"src/two.py": 4})
    finish_round(prepared(repo, env, mode="changes")["review_dir"])
    assert repo_facts(str(repo), "unreviewed").unreviewed == ["src/two.py"], "the edit after staging was in no diff"
    git(repo, "checkout", "-q", "--", "src/two.py")
    assert repo_facts(str(repo), "unreviewed").unreviewed == []


def test_a_reviewed_symlink_and_submodule_are_reviewed(tmp: Path) -> None:
    from core.review.review_workspace import manifest

    repo, _ = light_checkout(tmp)
    (repo / "link").symlink_to("src")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(repo), "sub")
    git(repo, "add", "-A")
    paths = ["link", "sub"]
    assert manifest(repo, paths) == manifest(repo, paths, staged=True) and len(manifest(repo, paths)["files"]) == 2


def test_a_repeated_nit_outlives_the_verifier_refuting_the_place_that_led_it(tmp: Path) -> None:
    """The best scored place leads; when the verifier refutes it, the others are decided on their own, each with its own
    comment, and the one that stays names only the places that hold."""
    from core.replies import Settled
    from core.review.review_consolidate import name_places
    from core.review.review_verify import apply, numbered

    places = [{**nit("Unit in the name", "src/a.py", line), "persona": "conventions", "disposition": "patch"} for line in (1, 20, 40)]
    places[1]["confidence"] = 5
    cap(places)
    assert [f["disposition"] for f in places] == ["merged", "patch", "merged"]
    (tmp / "raw-candidates.json").write_text(json.dumps(places))
    draft(tmp)
    drafted = json.loads((tmp / "candidates.json").read_text())
    findings, groups = drafted["findings"], drafted["groups"]
    assert (order := numbered(findings)) == [1, 0, 2]
    kept = Settled(finding=2, result="confirmed", reason="r", evidence="src/a.py:1@aaaaaaa", label="nit", fix="rename it", ran="not run: read only")
    refuted = Settled(finding=1, result="dropped", reason="it has the unit", evidence="src/a.py:20@aaaaaaa")
    apply(tmp, findings, groups, order, [refuted, kept, Settled(finding=3, result="merged", into=2, reason="one rule")])
    (tmp / "candidates.json").write_text(json.dumps(findings))
    settled = normalize_findings(name_places(read_findings(tmp / "candidates.json")), []).findings
    assert [(f.line, f.disposition) for f in settled] == [(1, "patch"), (20, "dropped"), (40, "merged")]
    assert settled[0].text("comment") == "The rule says so. Also at `src/a.py:40`."


VERIFY_FINDINGS = {  # title: label; all anchored to src/a.py:1, the one line the stub diff shows, and no two sharing a claim word but the nits
    "Classic view cannot reach the sections": "needs more info",
    "Flag is not checked before the link shows": "attention",
    "Hidden entries depend on the page mounting": "attention",
    "Visibility waits for the first visit": "attention",
    "Typo in the guard name": "nit",
    "Guard name typo repeats in the test": "nit",
}


def verified_pr_review(tmp: Path, first_line: int = 1) -> tuple[Path, dict]:
    """A PR review of acme/widgets#7, no local checkout, whose one lens raised `VERIFY_FINDINGS`, the first anchored at
    `first_line`: the review directory and the environment, ready for finish."""
    env = environment(tmp, {"src/a.py": "a\nnew\n"}, {"server/route.ts": "export const route = () => {\n  if (!flagEnabled) return notFound();\n};\n"})
    pr = ["--mode", "pr", "--root", str(tmp), "--pr", "7", "--repo", "acme/widgets", "--json"]
    prepared = json.loads(cli(TOOL, "review-prepare", *pr, env=env, cwd=tmp).stdout)["data"]
    review, lenses = Path(prepared["review_dir"]), prepared["recommended"]
    asked = json.dumps(dict.fromkeys(lenses, ["Who calls a?", "What if a is empty?"]))
    assert json.loads(cli(TOOL, "review-dispatch", "--review-dir", str(review), "--questions", asked, "--json", env=env, cwd=tmp).stdout)["ok"]
    raised = [
        {**finding(title, 4, "correctness"), "label": label, "line": 1, "evidence": "src/a.py:1@aaaaaaa", "comment": f"{title}: also rename the test."}
        for title, label in VERIFY_FINDINGS.items()
    ]
    raised[0]["line"] = first_line
    for index, lens in enumerate(lenses):
        said = {"assessment": {"word": "comment", "clause": "open questions"}, "findings": raised if index == 0 else []}
        (review / f"{lens}.out.md").write_text(reply(said))
    return review, env


def test_a_pr_review_verifies_every_finding_at_the_head_before_it_reports(tmp: Path) -> None:
    """Finish holds a PR review for reviewer-verifier, then reports its results: a question confirmed as blocking sets
    BLOCK, a finding the head disproves is dropped with its line, a merged one keeps its text under Not posted, the nit
    grouping folded by place is parted when the verifier decides it alone, and comments.md puts the blocking comment
    first, says the fix was not run, and needs a body only for the confirmed findings. The package carries the PR's own
    description."""
    review, env = verified_pr_review(tmp)
    assert "## PR contract" in (review / "core.in.md").read_text() and "only Overview until the space is set up" in (review / "core.in.md").read_text()
    held = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=tmp).stdout)["data"]
    assert held["status"] == "verify" and "reviewer-verifier" in held["next"], held
    rows = {row["title"]: row for row in json.loads(held["prompt"].split("```json\n", 1)[1].split("\n```", 1)[0])}
    number = {title: row["finding"] for title, row in rows.items()}
    assert len(rows) == 6 and rows["Guard name typo repeats in the test"]["grouped_into"] == number["Typo in the guard name"], rows
    read = ["review-head-read", "--review-dir", str(review), "--paths", "server/route.ts", "--reason", "flag check", "--json"]
    fetched = json.loads(cli(TOOL, *read, env=env, cwd=tmp).stdout)
    assert fetched["ok"] and "(3 lines)" in fetched["data"]["files"]["server/route.ts"], fetched
    assert f'"e0={"a" * 40}:server/route.ts"' in (tmp / "gh.log").read_text().replace("', '", '", "'), "the head read asks for the reviewed SHA"
    results = {
        "Classic view cannot reach the sections": {"result": "confirmed", "reason": "no classic entry", "evidence": "src/a.py:1@aaaaaaa", "label": "blocking",
                                                   "fix": "register the sections in the classic nav", "ran": "not run: read only; open the classic view"},
        "Flag is not checked before the link shows": {"result": "dropped", "reason": "the route checks the flag", "evidence": "server/route.ts:2@aaaaaaa"},
        "Hidden entries depend on the page mounting": {"result": "merged", "into": number["Classic view cannot reach the sections"], "reason": "one cause"},
        "Visibility waits for the first visit": {"result": "unresolved", "reason": "the nav renderer is not in the head", "missing": "src/nav.ts"},
        "Typo in the guard name": {"result": "confirmed", "reason": "misspelt", "evidence": "src/a.py:1@aaaaaaa", "label": "nit", "fix": "rename it",
                                   "suggestion": "a", "ran": "not run: read only; rerun the test"},
        "Guard name typo repeats in the test": {"result": "confirmed", "reason": "a second spelling", "evidence": "src/a.py:1@aaaaaaa", "label": "nit",
                                                "fix": "rename it in the test", "ran": "not run: read only; rerun the test"},
    }
    (review / "verifier.out.md").write_text(reply({"results": [{"finding": number[title], **result} for title, result in results.items()]}))
    done = json.loads(cli(TOOL, "review-finish", "--review-dir", str(review), "--json", env=env, cwd=tmp).stdout)["data"]
    assert done["status"] == "done" and done["verdict"] == "BLOCK", done
    report = done["report"]
    assert "- verified at the PR head: 3 confirmed, 1 dropped, 1 merged, 1 unresolved" in (review / "details.md").read_text(), report
    assert "verifier: the route checks the flag (`server/route.ts:2@aaaaaaa`)" in report, report
    assert json.loads((review / "head" / "context.json").read_text())["files"]["server/route.ts"]["why"] == "verify: flag check"
    kept = [f for f in json.loads((review / "consolidation.json").read_text())["findings"] if f.get("result") == "confirmed"]
    bodies = json.dumps({f["fingerprint"]: f"I think {f['title'].lower()}." for f in kept})
    wrote = json.loads(cli(TOOL, "review-comments", "--review-dir", str(review), "--bodies", bodies, "--json", env=env, cwd=tmp).stdout)
    assert wrote["ok"] and wrote["data"]["drafted"] == 3, wrote
    posted, _, left = (review / "comments.md").read_text().partition("# Not posted")
    assert posted.index("Classic view cannot reach") < posted.index("Typo in the guard name"), "blocking first"
    assert "Fix not run: read only; open the classic view" in posted, posted
    assert "guard name typo repeats in the test" in posted, "a finding grouping folded by place alone, decided on its own, posts"
    assert "Dropped: the route checks the flag" in left and "Unresolved, missing: src/nav.ts" in left, left
    assert "Merged into comment 1: one cause" in left and "Hidden entries depend on the page mounting: also rename the test." in left, left


@pytest.mark.parametrize(
    ("change", "line", "says"),
    [
        ({"finding": 0}, 1, "finding 1 has no result"),
        ({"fix": ""}, 1, "needs a fix"),
        ({"evidence": "server/route.ts:2@aaaaaaa"}, 1, "does not hold at the head"),
        ({"evidence": "src/a.py:1@bbbbbbb"}, 1, "not the reviewed head"),
        ({"result": "merged", "into": 1}, 1, "not another confirmed finding"),
        ({"result": "unresolved", "missing": "the flag check"}, 1, "the repository path"),
        ({"result": "unresolved", "missing": "server/route.ts"}, 1, "which the run now holds"),
        ({"suggestion": "x"}, 2, "not a line the diff shows"),
        ({"suggestion": "x"}, 1, ""),
    ],
)
def test_finish_refuses_a_verifier_reply_that_breaks_the_schema(tmp: Path, change: dict, line: int, says: str) -> None:
    """Each broken result is refused by name and nothing persists; a suggestion on a line the diff shows passes."""
    review, env = verified_pr_review(tmp, line)
    good = {"result": "confirmed", "reason": "read", "evidence": "src/a.py:1@aaaaaaa", "label": "attention", "fix": "guard it", "ran": "not run: read only"}
    done = finish_pr(review, env, tmp, decide=lambda row: {"finding": row["finding"], **good, **(change if row["finding"] == 1 else {})})
    if not says:
        assert done["ok"] and done["data"]["status"] == "done", done
        return
    assert not done["ok"] and says in done["error"]["message"] and "resume reviewer-verifier" in done["error"]["hint"], done
    assert not (review / "REVIEW.md").exists(), "a refused reply persists nothing"
