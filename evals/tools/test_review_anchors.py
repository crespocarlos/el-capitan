#!/usr/bin/env python3
"""`check_anchors`, the finish gate that keeps a finding's `line` a line of its file, never of the package.

A new file: the replay needs a package laid out line for line, which no finish-flow test in `test_prepare.py`
builds. The replay is a real PR review whose personas cited package
lines: `review-anchors.json` keeps its packages' diff section as a skeleton (headers, then one marker per line) and
each finding's `expected` line, the head-file line holding the code its package line quoted.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from crew.core.review.review_consolidate import check_anchors, remap
from crew.core.review.review_hunks import numbered
from crew.core.review.review_parse import parse

REPLAY = json.loads((Path(__file__).resolve().parent / "fixtures" / "review-anchors.json").read_text(encoding="utf-8"))
MARKS = {".": " ", "#": "index"}  # a context row, and a line between `diff --git` and its first `@@`


def replayed(tmp: Path) -> tuple[Path, list[dict]]:
    """A PR review directory holding the replay's packages, their diff numbered as assemble embeds it, and head files,
    and its hunks as `hunks.json` records."""
    diff: list[str] = []
    for entry in REPLAY["diff"]:
        diff += [entry] if entry.startswith(("diff --git ", "@@")) else [MARKS.get(mark, mark) for mark in entry]
    package = "\n".join([*["(shared head)"] * (REPLAY["start"] - 1), numbered("\n".join(diff)), "```", "(persona tail)"])
    for persona in ("adversarial", "code-quality"):
        (tmp / f"{persona}.in.md").write_text(package, encoding="utf-8")
    for path, length in REPLAY["lengths"].items():
        (tmp / "head" / "files" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp / "head" / "files" / path).write_text("code\n" * length, encoding="utf-8")
    return tmp, parse("\n".join(diff))["hunks"]


def test_a_replayed_review_maps_each_package_line_to_the_file_line_it_quoted(tmp: Path) -> None:
    """Five anchors past the end of their files move to the line their package line showed, the report's
    `anchor_from` naming the package line; the one already inside its file's hunks stays."""
    review, hunks = replayed(tmp)
    found = [{key: value for key, value in finding.items() if key != "expected"} for finding in REPLAY["findings"]]
    check_anchors(review, found, hunks, repo="", pr=True)
    assert [(f["line"], f.get("anchor_from")) for f in found] == [
        (finding["expected"], finding["line"] if finding["expected"] != finding["line"] else None) for finding in REPLAY["findings"]
    ]
    assert all(f["line"] <= REPLAY["lengths"][f["file"]] and f["label"] == finding["label"] for f, finding in zip(found, REPLAY["findings"], strict=True))


def test_an_in_file_anchor_outside_the_hunks_keeps_its_line_unless_the_finding_quotes_the_row(tmp: Path) -> None:
    """Package line 310 is README row 59, but README line 310 is a real line outside every hunk: the finding quotes no
    code of that row, so its line stands."""
    review, hunks = replayed(tmp)
    (review / "head" / "files" / "README.md").write_text("text\n" * 400, encoding="utf-8")
    finding = {"title": "t", "label": "needs more info", "file": "README.md", "line": 310, "persona": "adversarial", "disposition": "decide"}
    check_anchors(review, [finding], hunks, repo="", pr=True)
    assert finding["line"] == 310 and "anchor_from" not in finding


@pytest.mark.parametrize("line", [200, 302], ids=["outside-the-diff", "a-row-of-another-file"])
def test_an_anchor_past_its_file_on_no_row_of_it_loses_its_line_and_keeps_its_label(tmp: Path, line: int) -> None:
    """Package line 200 precedes the diff, and 302 is README row 52: neither can place a comment in activity_log.ts."""
    review, hunks = replayed(tmp)
    finding = {"title": "t", "label": "nit", "file": "server/lib/activity/activity_log.ts", "line": line, "line_end": line + 1,
               "persona": "adversarial", "disposition": "patch"}
    check_anchors(review, [finding], hunks, repo="", pr=True)
    assert (finding["label"], finding["disposition"]) == ("nit", "patch") and "line" not in finding and "line_end" not in finding
    assert finding["reason"].startswith("line dropped:")


@pytest.mark.parametrize(
    ("head", "excerpt"),
    [("a\nb\nc\nd\n", "b\nc\nd"), (None, "pasted"), ("", None)],
    ids=["fetched-head", "no-head", "head-lacks-the-file"],
)
def test_a_moved_anchor_rereads_its_excerpt_only_from_a_fetched_head(tmp: Path, head: str | None, excerpt: str | None) -> None:
    """A remapped anchor takes the fetched head's lines around its new line; with no head fetched, the excerpt the
    reply pasted stays; a fetched head lacking the file keeps none, so the finding is relabelled."""
    if head is not None:
        (tmp / "head" / "files").mkdir(parents=True)
    if head:
        (tmp / "head" / "files" / "a.py").write_text(head, encoding="utf-8")
    finding = {"file": "a.py", "line": 9, "evidence": "a.py:9@abc1234", "excerpt": "pasted"}
    remap(tmp, finding, 9, 3, [None] * 8 + [("a.py", 3, "c")])
    assert (finding["line"], finding["evidence"], finding.get("excerpt")) == (3, "a.py:3@abc1234", excerpt)


def test_remapping_a_caller_anchor_preserves_distinct_evidence(tmp: Path) -> None:
    """Anchor line adjustment must not rewrite a helper's line or replace its evidence excerpt."""
    finding = {"file": "caller.py", "line": 9, "evidence": "helper.py:9@abc1234", "excerpt": "helper code"}
    remap(tmp, finding, 9, 3, [None] * 8 + [("caller.py", 3, "call()")])
    assert (finding["line"], finding["evidence"], finding["excerpt"]) == (3, "helper.py:9@abc1234", "helper code")
