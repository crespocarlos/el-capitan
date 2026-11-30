"""What a task's records say: the spec's `status:` key, its title line, and the review location. Stdlib only (py39).

Usage: task_status.py [--head] <SPEC.md>. The status is the `status:` line of the frontmatter that opens the spec (the
block `lib.markdown` accepts; a plain or quoted one-line scalar), read and written by line, without PyYAML, so the py39
guard and the hook paths share it; `spec_meta` refuses a status this reader reads differently. The review is
`REVIEW.md` beside the task or the directory `run.json` records.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REVIEWED_AT = re.compile(r"^Reviewed at:\s*([0-9a-f]{7,40})\s*$", re.M)
REVIEW_FILE = "REVIEW.md"  # a review's report, in its task and in its own review directory
# The one reader of a review's `Verdict:` word: `##` and bold allowed, any case. The word is the whole token after
# it, so `pass-with-nits` is no code verdict.
VERDICT_LINE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?Verdict:(?:\*\*)?[ \t]*([\w-]*)", re.M | re.I)
FENCE = "---"  # a frontmatter boundary line, exactly: the first line of the text, then the first such line after it
LEGACY_STATUS = re.compile(r"^## Status[ \t]*$", re.M)  # the heading format `migrate-specs` moves into the frontmatter
MIGRATE = "run crew-task.py migrate-specs --apply"
STATUS_KEY = re.compile(r"^status:(?:[ \t]+(.*?))?[ \t]*$")
NULLS = ("", "~", "null", "Null", "NULL")
SINGLE_QUOTED = re.compile(r"'((?:[^']|'')*)'(?:[ \t]+#.*)?$")
DOUBLE_QUOTED = re.compile(r'("(?:[^"\\]|\\.)*")(?:[ \t]+#.*)?$')
STATES = ("DRAFTING", "APPROVED", "IMPLEMENTING", "ON-HOLD", "DONE")
# A user-only side state from the orchestrator rules: it is not a transition, but it is a value the
# store legitimately holds, so a rewrite reports it rather than rejecting the task outright.
SIDE_STATES = ("ABANDONED",)
ACCEPTED = STATES + SIDE_STATES


def verdict_word(text: str) -> str | None:
    """The word of the last `Verdict:` line that has one, as written, or None."""
    words = [word for word in VERDICT_LINE.findall(text) if word]
    return words[-1] if words else None


def named_review_dir(task: Path) -> Path | None:
    """The review directory `run.json` in the task names, whether or not it still exists."""
    try:
        record = json.loads((task / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = record.get("review_dir") if isinstance(record, dict) else None
    return Path(value) if isinstance(value, str) and value else None


def recorded_review_dir(task: Path) -> Path | None:
    """The review directory `run.json` in the task names, when that directory still exists."""
    directory = named_review_dir(task)
    return directory if directory and directory.is_dir() else None


def review_file(task: Path) -> Path | None:
    """The review the gates read, or None when this task has no readable review anywhere.

    The task's own copy wins: it is what a person reads beside the spec, and it is the only file a
    `crew review address` rewrites. The recorded directory is the fallback a PR-mode review needs.
    """
    local = task / REVIEW_FILE
    if local.is_file():
        return local
    directory = recorded_review_dir(task)
    candidate = directory / REVIEW_FILE if directory is not None else None
    return candidate if candidate is not None and candidate.is_file() else None


def reviewed_at(review: Path | None) -> str:
    """The `Reviewed at:` commit in a review's footer, or "" when it carries none.

    Only the footer is read: the lines from the last `> Next:` onward, or the last five non-empty
    lines when the file has no trailer. A finding may quote the line verbatim — the contract requires
    quoting — and a quote anywhere above the footer is not a claim about which tree was reviewed.
    Reading the whole file let such a quote satisfy the gate that proves a review covers HEAD.

    A fixed line count failed open instead: anything appended below the footer pushed the commit out
    of the window, and `task_gates` then treats a missing commit as warning-grade. Starting at the
    trailer keeps an addendum from silently disabling the check.
    """
    if review is None:
        return ""
    lines = [line for line in review.read_text(encoding="utf-8").splitlines() if line.strip()]
    start = next((index for index in range(len(lines) - 1, -1, -1) if lines[index].startswith("> Next:")), max(len(lines) - 5, 0))
    matches = REVIEWED_AT.findall("\n".join(lines[start:]))
    return matches[-1] if matches else ""


class StatusError(ValueError):
    """A status value outside the contract; the message names every allowed token."""


def spec_text(text: str) -> str:
    """`text` as a spec reader sees it: universal newlines, so a lone `\\r` or `\\r\\n` is a `\\n`.

    `Path.read_text` does the same on disk; the Status guard (`hooks/lib/spec_guard.py`) applies
    it to the text a write would leave, so both read one Status.
    """
    return text.replace("\r\n", "\n").replace("\r", "\n")


def closing(lines: list[str]) -> int | None:
    """The index of the frontmatter's closing `---` line, or None when the lines open no closed block: the boundary
    `lib.markdown.FRONTMATTER` accepts (a first line of exactly `---`, nothing before it, no `----` or trailing space)."""
    if lines[0] != FENCE:
        return None
    return next((index for index in range(1, len(lines)) if lines[index] == FENCE), None)


def front_lines(text: str) -> tuple[list[str] | None, list[str]]:
    """`(frontmatter lines, body lines)`, or `(None, every line)` when the text opens no closed frontmatter block."""
    lines = spec_text(text).split("\n")
    end = closing(lines)
    return (None, lines) if end is None else (lines[1:end], lines[end + 1 :])


def unmigrated(text: str) -> bool:
    """A spec in the heading format: no frontmatter, and a `## Status` heading (`MIGRATE` moves it)."""
    return front_lines(text)[0] is None and bool(LEGACY_STATUS.search(spec_text(text)))


def with_status(text: str, value: str) -> str:
    """The spec text with its one top-level `status:` line set to `value` (a canonical token plain, anything else
    single-quoted), or the line added after the frontmatter's last key; every other line stays as written. Raises
    `StatusError` for a text with no frontmatter or with more than one `status:` line."""
    lines = spec_text(text).split("\n")
    end = closing(lines)
    if end is None:
        raise StatusError(f"SPEC.md has no frontmatter; {MIGRATE}" if unmigrated(text) else "SPEC.md has no frontmatter")
    found = [index for index in range(1, end) if STATUS_KEY.match(lines[index])]
    if len(found) > 1:
        raise StatusError(f"SPEC.md has {len(found)} status: lines; a spec has one")
    quoted = "'" + value.replace("'", "''") + "'"
    line = f"status: {value if value in ACCEPTED else quoted}"
    if found:
        lines[found[0]] = line
    else:
        last = max((index for index in range(1, end) if lines[index].strip() and not lines[index].lstrip().startswith("#")), default=0)
        lines.insert(last + 1, line)
    return "\n".join(lines)


def scalar(raw: str) -> str:
    """A one-line YAML scalar as a string: single-quoted (`''` is a quote), double-quoted, or plain, a ` #` comment cut;
    a quote left open is returned as written."""
    single, double = SINGLE_QUOTED.match(raw), DOUBLE_QUOTED.match(raw)
    if single:
        return single.group(1).replace("''", "'").strip()
    if double:
        try:
            return json.loads(double.group(1)).strip()
        except ValueError:  # a YAML escape JSON lacks: as written, which `spec_meta` then refuses
            return raw
    if raw[:1] in "'\"" and raw:
        return raw
    plain = re.split(r"[ \t]#", raw, maxsplit=1)[0].strip()
    return "" if plain in NULLS else plain


def status_lines(text: str) -> list[str]:
    """Each top-level `status:` value of the opening frontmatter, in order (YAML keeps the last)."""
    block, _ = front_lines(text)
    return [scalar((found.group(1) or "").strip()) for line in block or [] if (found := STATUS_KEY.match(line))]


def status_of(text: str) -> str:
    """The status value of a spec's text, "" when unset."""
    values = status_lines(text)
    return values[-1] if values else ""


def title_line(text: str) -> str:
    """The spec's `# ` title: the first non-blank line after its frontmatter, "" when that is no level-1 heading."""
    _, body = front_lines(text)
    first = next((line for line in body if line.strip()), "")
    return first if first.startswith("# ") else ""


def title_slug(title: str) -> str:
    """A task slug from a spec title: lowercase, each run of other characters one hyphen, trimmed, then cut at 50."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50]


def read_status(path: Path | str) -> str | None:
    """Return the status value, "" when unset, or None when the file is unreadable."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    return status_of(text)


def head(value: str | None) -> str:
    """Normalized state token: `IMPLEMENTING`, `ON-HOLD`, `DONE`, or "".

    Trailing punctuation is not part of the state: a status written as a sentence (`DONE.`) and one
    written as a label are the same value, and a query that compared the raw text missed it.
    """
    return value.split()[0].upper().rstrip("(:.,;") if value else ""


def token(value: str | None) -> str:
    """The contract token of a status value, raising `StatusError` for anything unknown.

    The reader stays lenient — a listing must render a malformed task instead of dying on it — but
    a value that becomes authoritative is checked, so a typo fails where it is written rather than
    silently matching no transition rule.
    """
    candidate = head(value)
    if candidate and candidate not in ACCEPTED:
        raise StatusError(f"status {value.strip()!r} is not one of {', '.join(ACCEPTED)}")
    return candidate


def canonical(value: str | None) -> str:
    """The value with its token in the one allowed spelling and any suffix kept verbatim."""
    stripped = (value or "").strip()
    if not stripped:
        return ""
    word, _, rest = stripped.partition(" ")
    token(value)
    return word.upper().rstrip("(:.,;") + (f" {rest}" if rest else "")


def main(argv: list[str]) -> int:
    args = list(argv)
    normalized = False
    if args[:1] == ["--head"]:
        normalized, args = True, args[1:]
    if not args or args[0] in {"-h", "--help"}:
        print(__doc__.strip())
        return 0 if args else 2
    value = read_status(args[0])
    if value is None:
        print(f"task_status: cannot read {args[0]}", file=sys.stderr)
        return 2
    print(head(value) if normalized else value)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
