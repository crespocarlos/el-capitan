"""What a review's records say: the verdict word and the directory `run.json` names. Stdlib only."""

from __future__ import annotations

import json
import re
from pathlib import Path

REVIEW_FILE = "REVIEW.md"  # a review's report, in its own review directory
# The one reader of a review's `Verdict:` word: `##` and bold allowed, any case. The word is the whole token after
# it, so `pass-with-nits` is no code verdict.
VERDICT_LINE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?Verdict:(?:\*\*)?[ \t]*([\w-]*)", re.M | re.I)


def verdict_word(text: str) -> str | None:
    """The word of the last `Verdict:` line that has one, as written, or None."""
    words = [word for word in VERDICT_LINE.findall(text) if word]
    return words[-1] if words else None


def recorded_review_dir(task: Path) -> Path | None:
    """The review directory `run.json` in `task` names, when that directory still exists."""
    try:
        record = json.loads((task / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = record.get("review_dir") if isinstance(record, dict) else None
    directory = Path(value) if isinstance(value, str) and value else None
    return directory if directory and directory.is_dir() else None
