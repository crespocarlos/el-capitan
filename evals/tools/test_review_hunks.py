#!/usr/bin/env python3
"""Contract checks for the hunk artifacts `prepare` writes (`review_hunks`): hunk ids, statuses, and package shape.

The parser owns the ids every layer map and coverage gate refers to, so these tests pin the
exact shapes: one id per textual hunk in diff order, plus one synthetic id for a file with no
textual change. That is what keeps a crew review and any other consumer citing the same `h1`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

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
            "md": (out / "hunks.md").read_text()}


def test_every_changed_file_gets_at_least_one_hunk(tmp: Path) -> None:
    """A file with no textual hunk must still be placeable in a layer, or coverage cannot pass."""
    parsed = parse(MIXED, tmp)["json"]
    assert [h["id"] for h in parsed["hunks"]] == ["h1", "h2", "h3", "h4", "h5"]
    files = {f["path"]: f for f in parsed["files"]}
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


def test_the_package_diff_shows_each_rows_file_line_in_its_gutter() -> None:
    """An anchor cites the line a row's gutter shows: an added or context row's new-file line, a removed row's blank;
    a header, a binary note and a `\\ No newline` line take none, and two hunks of a file number independently."""
    assert numbered(MIXED) == (RENDERED / "numbered.diff").read_text()


def test_package_diff_collapses_generated_files_only(tmp: Path) -> None:
    """A lockfile's lines cost every persona and carry no intent; a source file must survive intact."""
    result = parse(SIMPLE + GENERATED, tmp)
    parsed = result["json"]
    assert [entry["path"] for entry in parsed["files"] if entry["byName"]] == ["package-lock.json"]
    assert parsed["files"][1]["generated"] is True and "likely-generated" in result["md"]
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
    # A deleted lockfile gets the deletion note once, not a generated note as well.
    parse(DELETED.replace("removed.txt", "package-lock.json"), tmp)
    package = (tmp / "out" / "package.diff").read_text()
    assert package.count("# package-lock.json: deleted") == 1 and "likely generated" not in package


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


def test_prepare_summarizes_only_files_generated_by_name() -> None:
    """A snapshot is one summary line, never a prompt."""
    from crew.core.review.review_prepare import hunk_records
    from crew.core.review.review_vocabulary import is_prompt_path, selected

    path = "evals/tools/__snapshots__/test_tui/test_snapshot_per_tab[plan].svg"
    lines = "".join(f"+<svg>{'x' * 3000}{n}</svg>\n" for n in range(3))
    parsed = check_diff(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1,3 @@\n{lines}", "x.diff")
    (record,), _ = hunk_records(parsed)
    assert record["text"] == "(generated: 3 changed lines, not shown)", record["text"][:80]
    assert not is_prompt_path(path) and "prompt-quality" not in selected("self", [path], False, False)
    assert is_prompt_path("skills/crew-e2e/SKILL.md"), "a skill is still a prompt"
    assert not is_prompt_path("evals/tools/test_prepare.py"), "an eval's code is never read whole as prompt text"


def test_package_diff_keeps_source_files_the_content_heuristic_flags(tmp: Path) -> None:
    """Long-lined prompts and TS constants trip the content heuristic; a review must still read them."""
    long_line = "x" * 3000
    diff = ("diff --git a/src/constants.ts b/src/constants.ts\n--- a/src/constants.ts\n"
            f"+++ b/src/constants.ts\n@@ -1 +1 @@\n-old\n+{long_line}\n")
    (entry,) = parse(diff, tmp)["json"]["files"]
    assert entry["generated"] and not entry["byName"], entry
    assert (tmp / "out" / "package.diff").read_text() == diff


@pytest.mark.parametrize(("text", "says"), [("just some prose\n", "not a unified diff")])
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
