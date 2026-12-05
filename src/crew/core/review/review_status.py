"""What a review's report says: its file name and verdict word. Stdlib only."""

from __future__ import annotations

import re

REVIEW_FILE = "REVIEW.md"  # a review's report, in its own review directory
# The one reader of a review's `Verdict:` word: `##` and bold allowed, any case. The word is the whole token after
# it, so `pass-with-nits` is no code verdict.
VERDICT_LINE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?Verdict:(?:\*\*)?[ \t]*([\w-]*)", re.M | re.I)


def verdict_word(text: str) -> str | None:
    """The word of the last `Verdict:` line that has one, as written, or None."""
    words = [word for word in VERDICT_LINE.findall(text) if word]
    return words[-1] if words else None
