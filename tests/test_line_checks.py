"""What a script reads for the conventions reviewers: the likely breaches it lists, and how it cuts a large diff."""

from __future__ import annotations

import pytest

from core.review.line_checks import BRACES, DESCRIBE, TERNARY, line_hits
from core.review.review_pieces import MAX_PIECES, pieces


def diff(path: str, body: str) -> str:
    """One hunk; a body line without `+` or `-` is context."""
    rows = [row if row[:1] in "+-" else f" {row}" for row in body.strip("\n").split("\n")]
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,{len(rows)} +1,{len(rows)} @@\n" + "\n".join(rows) + "\n"


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("+if (done) return;", [(1, BRACES)]),
        ("+if (a(b) && [c].some((d) => d))\n+  return;", [(1, BRACES)]),
        ("+if (done) {\n+  stop();\n+} else stop();", [(3, BRACES)]),
        ("+if (done) {\n+  stop();\n+} else if (late) {\n+  wait();\n+} else {\n+  go();\n+}", []),
        ("+for (const row of rows) use(row);", [(1, BRACES)]),
        ("+do {\n+  go();\n+} while (busy());", []),
        ("if (old) return;\n+const next = 1;", []),  # an unchanged line is not this change's
        ("+// if (x) return;\n+const text = 'if (x) return';", []),
        ("+if (first &&", []),  # the hunk ends inside the condition: nothing to say
        ("+const size = a ? 1 : b ? 2 : 3;", [(1, TERNARY)]),
        ("+const size = a\n+  ? 1\n+  : b\n+  ? 2\n+  : 3;", [(4, TERNARY)]),
        ("+const one = a ? 1 : 2;\n+const two = b ? 1 : 2;", []),
        ("+const one = a ? f(b ? 1 : 2) : 3;", []),  # its own expression, inside brackets
        ("+const one = a?.b ?? (c ? 1 : 2);\n+type Row = { id?: string; at?: Date };", []),
        ("+type Of<T> = T extends A ? 1 : T extends B ? 2 : 3;", []),  # no other way to write it
        ("+describe(readRows, () => {\n+});", [(1, DESCRIBE)]),
        ("+describe('readRows', () => {\n+});\n+describe(`read ${name}`, () => {\n+});", []),
    ],
)
def test_each_rule_finds_its_breach_on_added_lines_and_nothing_else(body: str, found: list[tuple[int, str]]) -> None:
    assert [(hit.line, hit.rule) for hit in line_hits(diff("src/a.test.ts", body))] == found


def test_only_javascript_and_typescript_files_are_read() -> None:
    body = "+if (done) return;"
    assert [hit.file for hit in line_hits(diff("a.java", body) + diff("a.tsx", body) + diff("a.md", body))] == ["a.tsx"]


def test_a_diff_is_cut_between_files_and_never_into_more_than_the_cap() -> None:
    def sized(*sizes: int) -> dict[str, str]:
        return {f"f{number}": "+++ b/f\n" + "+x\n" * size for number, size in enumerate(sizes)}

    assert pieces(sized(100, 300), 400) == [["f0", "f1"]], "exactly at the size is one part"
    assert pieces(sized(100, 301, 900, 5), 400) == [["f0"], ["f1"], ["f2"], ["f3"]], "a file over the size is not cut"
    many = pieces(sized(*[390] * 40), 400)
    assert len(many) <= MAX_PIECES and [path for part in many for path in part] == list(sized(*[1] * 40)), "every file once, in order"
