"""What a reviewer package leaves out because the reviewer already has it."""

from __future__ import annotations

from crew.core.review.review_flow import span_text


def test_an_excerpt_keeps_every_line_the_diff_does_not_show_with_its_number() -> None:
    lines = [f"line {n}" for n in range(1, 8)]

    assert span_text(lines, 1, 7, {3, 4, 5}) == "1: line 1\n2: line 2\n3-5: [in the diff above]\n6: line 6\n7: line 7"
    assert span_text(lines, 2, 3, {3}) == "2: line 2\n3: line 3"  # a single repeated line is not worth a marker
