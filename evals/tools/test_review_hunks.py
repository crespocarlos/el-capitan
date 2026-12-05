#!/usr/bin/env python3
"""Contract checks for the hunk artifacts `prepare` writes (`review_hunks`): hunk ids, statuses, and markdown shape.

The parser owns the ids every layer map and coverage gate refers to, so these tests pin the
exact shapes: one id per textual hunk in diff order, plus one synthetic id for a file with no
textual change. That is what keeps a crew review and any other consumer citing the same `h1`.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from crew.core.review.deletion_notes import parse_deletion_note
from crew.core.review.review_hunks import check_diff, numbered, package_diff, write_hunks

RENDERED = Path(__file__).resolve().parent / "fixtures" / "render"  # outputs pinned byte for byte

SIMPLE = """diff --git a/src/a.ts b/src/a.ts
index 1111111..2222222 100644
--- a/src/a.ts
+++ b/src/a.ts
@@ -10,3 +10,4 @@ function demo() {
 const a = 1;
-const b = 2;
+const b = 3;
+const c = 4;
 export { a, b, c };
"""

# Every non-textual case at once: a second file with two hunks keeps ids in diff order, and a
# binary, a pure rename, and an added file each get their own synthetic id.
MIXED = SIMPLE + """@@ -40,2 +41,2 @@ function other() {
-return 1;
+return 2;
diff --git a/img/logo.png b/img/logo.png
new file mode 100644
index 0000000..3333333
Binary files /dev/null and b/img/logo.png differ
diff --git a/old/name.ts b/new/name.ts
similarity index 100%
rename from old/name.ts
rename to new/name.ts
diff --git a/src/new.ts b/src/new.ts
new file mode 100644
index 0000000..4444444
--- /dev/null
+++ b/src/new.ts
@@ -0,0 +1,2 @@
+export const x = 1;
+export const y = 2;
\\ No newline at end of file
"""

GENERATED = """diff --git a/package-lock.json b/package-lock.json
new file mode 100644
--- /dev/null
+++ b/package-lock.json
@@ -0,0 +1,2 @@
+{"name": "x"}
+{"lock": true}
"""

DELETED = """diff --git a/removed.txt b/removed.txt
deleted file mode 100644
index 1111111..0000000
--- a/removed.txt
+++ /dev/null
@@ -1,2 +0,0 @@
-one
-two
diff --git a/old/name.ts b/new/name.ts
similarity index 100%
rename from old/name.ts
rename to new/name.ts
"""


def parse(diff: str, tmp: Path) -> dict:
    out = tmp / "out"
    parsed = check_diff(diff, "x.diff")
    write_hunks(parsed, out, package_diff(diff, parsed))
    return {"json": json.loads((out / "hunks.json").read_text()),
            "md": (out / "hunks.md").read_text(),
            "index": (out / "hunks.index.md").read_text()}


def test_numbered_ids_in_diff_order(tmp: Path) -> None:
    result = parse(MIXED, tmp)
    assert [h["id"] for h in result["json"]["hunks"]] == ["h1", "h2", "h3", "h4", "h5"]


def test_every_changed_file_gets_at_least_one_hunk(tmp: Path) -> None:
    """A file with no textual hunk must still be placeable in a layer, or coverage cannot pass."""
    files = {f["path"]: f for f in parse(MIXED, tmp)["json"]["files"]}
    assert set(files) == {"src/a.ts", "img/logo.png", "new/name.ts", "src/new.ts"}
    assert files["img/logo.png"]["status"] == "binary" and files["img/logo.png"]["hunkIds"] == ["h4"]
    assert files["new/name.ts"]["status"] == "renamed" and files["new/name.ts"]["hunkIds"] == ["h5"]
    assert files["new/name.ts"]["oldPath"] == "old/name.ts"
    assert files["src/new.ts"]["status"] == "added" and files["src/new.ts"]["hunkIds"] == ["h3"]
    assert files["src/a.ts"]["hunkIds"] == ["h1", "h2"]


def test_hunk_bodies_carry_line_numbers_and_order(tmp: Path) -> None:
    first = parse(SIMPLE, tmp)["json"]["hunks"][0]
    assert (first["additions"], first["deletions"]) == (2, 1)
    assert first["newStart"] == 10 and first["context"] == "function demo() {"
    assert [(line["t"], line["s"]) for line in first["lines"]] == [
        (" ", "const a = 1;"), ("-", "const b = 2;"), ("+", "const b = 3;"),
        ("+", "const c = 4;"), (" ", "export { a, b, c };"),
    ]
    assert first["lines"][1]["o"] == 11 and first["lines"][3]["n"] == 12


def test_markdown_indexes_every_hunk_byte_for_byte(tmp: Path) -> None:
    """`hunks.md` as committed: every hunk indexed and headed, a binary file called out by status, and the gaps the
    layer-mapping pass reads (one blank line between a file's hunks, two before each file)."""
    assert parse(MIXED + GENERATED, tmp)["md"] == (RENDERED / "hunks.md").read_text()


def test_the_package_diff_shows_each_rows_file_line_in_its_gutter() -> None:
    """An anchor cites the line a row's gutter shows: an added or context row's new-file line, a removed row's blank;
    a header, a binary note and a `\\ No newline` line take none, and two hunks of a file number independently."""
    assert numbered(MIXED) == (RENDERED / "numbered.diff").read_text()


def test_a_row_that_looks_numbered_keeps_the_line_hunks_json_gives_it(tmp: Path) -> None:
    """A context row whose text starts with spaces then `│` is a row, and a `│` line no row: never read as a gutter."""
    diff = "diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -1,3 +1,3 @@\n   │-x\n│x\n+y\n z\n"
    rows = parse(diff, tmp)["json"]["hunks"][0]["lines"]
    shown = numbered(diff)
    gutters = [int(line.split("│")[0]) for line in shown.split("\n") if line.split("│")[0].strip().isdigit()]
    assert gutters == [row["n"] for row in rows] == [1, 2, 3]
    assert "\n│x\n" in shown


def test_generated_file_is_flagged(tmp: Path) -> None:
    entry = parse(GENERATED, tmp)["json"]["files"][0]
    assert entry["generated"] is True
    assert "likely-generated" in parse(GENERATED, tmp)["md"]


def test_package_diff_collapses_generated_files_only(tmp: Path) -> None:
    """A lockfile's lines cost every persona and carry no intent; a source file must survive intact."""
    parsed = parse(SIMPLE + GENERATED, tmp)["json"]
    assert [entry["path"] for entry in parsed["files"] if entry["byName"]] == ["package-lock.json"]
    package = (tmp / "out" / "package.diff").read_text()
    assert package.startswith(SIMPLE), "a non-generated file must be embedded byte for byte"
    assert "diff --git a/package-lock.json b/package-lock.json" in package
    assert "# package-lock.json: likely generated, +2/-0 lines omitted (h2)" in package
    assert '+{"lock": true}' not in package and "@@ -0,0 +1,2 @@" not in package


def test_package_diff_collapses_deleted_files_but_keeps_renames(tmp: Path) -> None:
    parse(DELETED, tmp)
    package = (tmp / "out" / "package.diff").read_text()
    assert "# removed.txt: deleted, -2 lines omitted (h1); read it only if it matters" in package
    assert "-one" not in package and "-two" not in package
    assert "rename from old/name.ts" in package
    assert "# old/name.ts: deleted" not in package


def test_deleted_generated_file_is_not_collapsed_as_generated_twice(tmp: Path) -> None:
    diff = DELETED.replace("removed.txt", "package-lock.json")
    result = parse(diff, tmp)
    package = (tmp / "out" / "package.diff").read_text()
    assert package.count("# package-lock.json: deleted") == 1
    assert "likely generated" not in package
    assert result["json"]["files"][0]["status"] == "deleted"


def test_package_diff_rejects_dangling_deleted_hunk_reference() -> None:
    parsed = check_diff(DELETED, "x.diff")
    parsed["files"][0]["hunkIds"] = ["missing"]
    with pytest.raises(ValueError, match="deleted file removed\\.txt references missing hunk IDs: missing"):
        package_diff(DELETED, parsed)


@pytest.mark.parametrize("hunk_ids", [[], ["h1", "h1"]])
def test_package_diff_rejects_empty_and_duplicate_deleted_hunk_ids(hunk_ids: list[str]) -> None:
    parsed = check_diff(DELETED, "x.diff")
    parsed["files"][0]["hunkIds"] = hunk_ids
    with pytest.raises(ValueError, match="deleted file removed\\.txt has empty or duplicate hunkIds"):
        package_diff(DELETED, parsed)


def test_package_diff_reports_a_hunk_with_no_deletions_count() -> None:
    parsed = check_diff(DELETED, "x.diff")
    del parsed["hunks"][0]["deletions"]
    with pytest.raises(ValueError, match="non-integer deletions: h1"):
        package_diff(DELETED, parsed)


def test_deletion_notes_quote_paths_with_control_characters(tmp: Path) -> None:
    diff = (
        'diff --git "a/line\\nname.txt" "b/line\\nname.txt"\n'
        'deleted file mode 100644\n--- "a/line\\nname.txt"\n+++ /dev/null\n'
        '@@ -1 +0,0 @@\n-old\n'
    )
    parse(diff, tmp)
    package = (tmp / "out" / "package.diff").read_text()
    assert '# "line\\nname.txt": deleted, -1 lines omitted (h1); read it only if it matters' in package
    assert package.count("deleted,") == 1
    assert "\nname.txt" not in package


def test_synthetic_and_empty_deletions_flush_one_note_each(tmp: Path) -> None:
    diff = (
        "diff --git a/empty.txt b/empty.txt\n"
        "deleted file mode 100644\n"
        "diff --git a/last.txt b/last.txt\n"
        "deleted file mode 100644\n"
    )
    result = parse(diff, tmp)
    package = (tmp / "out" / "package.diff").read_text()
    assert [hunk["id"] for hunk in result["json"]["hunks"]] == ["h1", "h2"]
    assert package.count("deleted,") == 2
    assert "# empty.txt: deleted, -0 lines omitted (h1)" in package
    assert "# last.txt: deleted, -0 lines omitted (h2)" in package


def test_deletion_notes_reject_empty_hunk_id_fields() -> None:
    assert parse_deletion_note(
        "# removed.txt: deleted, -2 lines omitted (h1,,h2); read it only if it matters"
    ) is None


@pytest.mark.parametrize(("path", "summarized"), [("evals/tools/__snapshots__/test_tui/test_snapshot_per_tab[plan].svg", True), ("docs/diagram.svg", False)],
                         ids=["a snapshot is one summary line, never a prompt", "a hand-written svg stays visible"])
def test_prepare_summarizes_only_files_generated_by_name(path: str, summarized: bool) -> None:
    from crew.core.review.review_prepare import hunk_records
    from crew.core.review.review_vocabulary import is_prompt_path, selected

    lines = "".join(f"+<svg>{'x' * 3000}{n}</svg>\n" for n in range(3))
    parsed = check_diff(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1,3 @@\n{lines}", "x.diff")
    (record,), _ = hunk_records(parsed)
    assert (record["text"] == "(generated: 3 changed lines, not shown)") is summarized, record["text"][:80]
    assert not is_prompt_path(path) and "prompt-quality" not in selected("self", [path], False, False)
    assert is_prompt_path("skills/crew-e2e/SKILL.md"), "a skill is still a prompt"
    assert not is_prompt_path("evals/tools/test_prepare.py"), "an eval's code is never read whole as prompt text"


def test_a_diff_touching_only_templates_selects_prompt_quality() -> None:
    from crew.core.review.review_vocabulary import selected

    assert "prompt-quality" in selected("self", ["src/crew/core/task/prompts/builder.md"], False, False)


def test_package_diff_keeps_source_files_the_content_heuristic_flags(tmp: Path) -> None:
    """Long-lined prompts and TS constants trip the content heuristic; a review must still read them."""
    long_line = "x" * 3000
    diff = ("diff --git a/src/constants.ts b/src/constants.ts\n--- a/src/constants.ts\n"
            f"+++ b/src/constants.ts\n@@ -1 +1 @@\n-old\n+{long_line}\n")
    (entry,) = parse(diff, tmp)["json"]["files"]
    assert entry["generated"] and not entry["byName"], entry
    assert (tmp / "out" / "package.diff").read_text() == diff


def test_index_is_the_hunk_list_without_diff_bodies(tmp: Path) -> None:
    """A persona package already holds the diff; re-quoting it doubles the package for no gain."""
    result = parse(MIXED, tmp)
    index = result["index"]
    # Identity, not containment: the standalone index must be exactly the head of hunks.md, so the
    # two renderers cannot drift while a length heuristic still holds.
    assert index.rstrip("\n") == result["md"].split("\n# Hunks\n")[0].rstrip("\n")
    assert index.startswith("# Hunk index (5 hunks in 4 files)")
    # ...and it carries no hunk bodies and none of the diff's own lines.
    assert "```diff" not in index
    assert "### h" not in index
    assert "+const b = 3;" not in index
    assert "-const b = 2;" not in index


@pytest.mark.parametrize(("text", "says"), [("", "empty"), ("just some prose\n", "not a unified diff")])
def test_rejects_an_empty_or_non_diff_input(text: str, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        check_diff(text, "x.diff")


def test_quoted_paths_are_decoded(tmp: Path) -> None:
    """git quotes non-ASCII and control characters; an empty path would merge unrelated files."""
    diff = (
        'diff --git "a/caf\\303\\251.md" "b/caf\\303\\251.md"\n'
        "--- \"a/caf\\303\\251.md\"\n+++ \"b/caf\\303\\251.md\"\n"
        "@@ -1 +1 @@\n-a\n+b\n"
        'diff --git "a/old\\tname.md" "b/new\\"name.md"\n'
        'similarity index 100%\nrename from "old\\tname.md"\nrename to "new\\"name.md"\n'
    )
    files = parse(diff, tmp)["json"]["files"]
    assert [(f["path"], f["oldPath"], f["status"]) for f in files] == [
        ("café.md", "café.md", "modified"),
        ('new"name.md', "old\tname.md", "renamed"),
    ]


def test_python_parser_matches_nightshift_when_available(tmp: Path) -> None:
    """Optional parity check: ids, statuses, and lines must match nightshift's parseDiff.

    Reported as a skip, never a pass, when no checkout is installed: the parser must not
    require one, and the point of the test is to catch drift for whoever has nightshift locally.
    """
    root = Path("~/Documents/dev/nightshift-pr-helper").expanduser()
    if not (root / "lib" / "diff.ts").is_file() or not (root / "node_modules" / "tsx").is_dir():
        pytest.skip("no nightshift checkout")
    if shutil.which("node") is None:
        pytest.skip("no node on PATH")
    source = tmp / "parity.diff"
    source.write_text(MIXED)
    theirs = tmp / "theirs"
    theirs.mkdir()
    script = (
        "import fs from 'node:fs';"
        "import { parseDiff } from './lib/diff.ts';"
        f"const d = parseDiff(fs.readFileSync({json.dumps(str(source))}, 'utf8'));"
        f"fs.writeFileSync({json.dumps(str(theirs / 'hunks.json'))}, JSON.stringify(d));"
    )
    result = subprocess.run(["node", "--import", "tsx/esm", "--eval", script],
                            capture_output=True, text=True, cwd=root)
    if result.returncode:
        pytest.skip(f"nightshift parser unavailable: {result.stderr.strip().splitlines()[-1:]}")
    ours = parse(MIXED, tmp)["json"]
    night = json.loads((theirs / "hunks.json").read_text())
    shape = lambda parsed: [  # noqa: E731
        (h["id"], h["file"], h["additions"], h["deletions"],
         [(line["t"], line["s"]) for line in h["lines"]])
        for h in parsed["hunks"]
    ]
    assert shape(ours) == shape(night), "hunk ids or bodies drifted from nightshift's parseDiff"
    assert [(f["path"], f["status"], f["hunkIds"]) for f in ours["files"]] == [
        (f["path"], f["status"], f["hunkIds"]) for f in night["files"]]
