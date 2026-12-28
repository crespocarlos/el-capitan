"""What `elcap review close` reads and records: the reviews it reports, found by their `run.json`, and `closes.jsonl`
beside the repository's PR reviews (`repo_reviews`), which `elcap gc` never prunes. A close is the lines of one `id`,
merged in file order: `replied` and `reported` add up, any other field is the last written. A close depends on every
write it makes here, so a failed one raises."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, fields
from pathlib import Path

from core.review.review_models import to_finding
from core.review.review_records import decisions, identity, ids
from core.review.review_render import label_with_score
from core.review.review_vocabulary import PUSHED, Mode, Outcome
from core.review.review_workspace import claimed, repo_reviews
from lib.cli import ToolError
from lib.files import read_json_object, utc_stamp
from lib.markdown import Section, render_spaced

CLOSES = "closes.jsonl"
COMMIT_MARK = "{commit}"  # in a reply's body or the summary: replaced by the fix commit's short SHA
OPEN = "open"  # the summary's group of findings not settled as fixed, unchanged or rejected
DONE, ABANDONED = "done", "abandoned"  # a close's end mark: it finished, or another close replaced it unfinished
ADDED = ("replied", "reported")  # the list fields that add up across a close's lines


@dataclass(frozen=True)
class CloseRecord:
    """One close of `target` (`repo#pr`): the replies it was given (`replies_hash`), the commit its bodies name and its
    push state, the threads it replied to, the fingerprints of the settled findings its summary reported, its end mark,
    and when its last line was written."""

    id: str
    target: str
    mode: str
    replies_hash: str
    commit: str = ""
    push: str = ""
    replied: tuple[str, ...] = ()
    reported: tuple[str, ...] = ()
    end: str = ""
    at: str = ""

    @property
    def pushed(self) -> bool:
        return self.push == PUSHED


def closes_file(repo: str) -> Path:
    return repo_reviews(repo) / CLOSES


def read_closes(repo: str, target: str) -> list[CloseRecord]:
    """The closes of `target`, oldest first; a damaged line is skipped, an unreadable file refuses."""
    path, merged = closes_file(repo), {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError as error:
        raise ToolError(
            "failed", f"{path} could not be read: {error}; nothing was posted", "record", hint="fix or remove the file, then close again"
        ) from error
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("id") and record.get("target") == target:
            into = merged.setdefault(record["id"], dict.fromkeys(ADDED, ()))
            added = {key: (*into[key], *(each for each in ids(record.pop(key, [])) if each not in into[key])) for key in ADDED}
            into.update(record, **added)
    names = {item.name for item in fields(CloseRecord)}
    return [CloseRecord(**{key: value for key, value in record.items() if key in names}) for record in merged.values()]


def write_close(repo: str, close: CloseRecord, **values: str | list[str]) -> None:
    """Append one line of `close`; a failed write refuses before the close's next post."""
    path = closes_file(repo)
    line = json.dumps({"at": utc_stamp(), "id": close.id, "target": close.target, **values}, separators=(",", ":"))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError as error:
        fix = "make it writable, then check the PR before closing again: the next post was not made"
        raise ToolError("failed", f"{path} could not record the close: {error}", "record", fix) from error


def replies_hash(replies: dict[str, dict]) -> str:
    return hashlib.sha256(json.dumps(replies, sort_keys=True).encode()).hexdigest()[:16]


def resumable(closes: list[CloseRecord], digest: str, mode: str) -> CloseRecord | None:
    """The last unfinished close when it was given the same replies in the same mode, else None."""
    unfinished = [close for close in closes if not close.end]
    last = unfinished[-1] if unfinished else None
    return last if last is not None and (last.replies_hash, last.mode) == (digest, mode) else None


def begin(repo: str, target: str, closes: list[CloseRecord], resumed: CloseRecord | None, digest: str, mode: str) -> CloseRecord:
    """`resumed`, else a new close of `target`, recorded; every other unfinished close is ended `abandoned` first."""
    for close in closes:
        if not close.end and close is not resumed:
            write_close(repo, close, end=ABANDONED)
    if resumed is not None:
        return resumed
    close = CloseRecord(f"close {target}@{utc_stamp()}-{secrets.token_hex(3)}", target, mode, digest)
    write_close(repo, close, mode=mode, replies_hash=digest)
    return close


def reviews(repo: str, pr: int, target: str, tree: Path, review_dir: Path | None) -> list[Path]:
    """The PR review (`review_dir`, else the newest whose `run.json` is a `pr` review of `target`) and the self-review
    rounds in `tree` created after it; [] with no PR review."""
    found = claimed(target, Mode.PR)
    first = review_dir.resolve() if review_dir is not None else (found[-1] if found else None)
    if first is None:
        return []
    rounds = [directory for directory in claimed(str(tree), Mode.SELF) if directory.name > first.name]
    return [first, *rounds]


def review_findings(review_dirs: list[Path]) -> list[tuple[Path, list[dict]]]:
    """Each review's consolidated findings; a round with no `consolidation.json` is skipped, any other unreadable one refuses."""
    loaded = []
    for index, review_dir in enumerate(review_dirs):
        path = review_dir / "consolidation.json"
        if index and not path.exists():
            continue
        try:
            loaded.append((review_dir, read_json_object(path, "findings")["findings"]))
        except ValueError as error:
            raise ToolError("review", f"{error}; nothing was posted", "summary", "review the changes again", 2) from error
    return loaded


def summary_comment(loaded: list[tuple[Path, list[dict]]], reported: set[str]) -> tuple[str, list[str], list[str]]:
    """The PR comment on the emitted findings (the settled ones no finished close `reported`: fixed, then those that needed
    no change and the rejected ones with their reason; then the open ones), the open lines, and the fingerprints of the
    settled ones it reports."""
    titles = {Outcome.FIXED: f"**Fixed in {COMMIT_MARK}**", Outcome.UNCHANGED: "**No change needed**", Outcome.REJECTED: "**Rejected**", OPEN: "**Open**"}
    groups: dict[str, list[str]] = {key: [] for key in titles}
    reports = []
    for review_dir, items in loaded:
        decided = decisions(review_dir)
        for finding in (f for f in (to_finding(item, n) for n, item in enumerate(items, 1)) if f.is_emitted()):
            record = decided.get(finding.fingerprint, {})
            line, outcome = f"- {label_with_score(finding)} {identity(finding)}", record.get("outcome", "")
            if outcome in (Outcome.FIXED, Outcome.UNCHANGED, Outcome.REJECTED):
                if finding.fingerprint in reported:
                    continue
                reports.append(finding.fingerprint)
                groups[outcome].append(line if outcome == Outcome.FIXED else f"{line}: {record.get('reason', '')}")
            else:
                groups[OPEN].append(f"{line} ({outcome or 'no decision'}{': ' + record['reason'] if record.get('reason') else ''})")
    unchanged = f"{len(groups[Outcome.UNCHANGED])} needed no change, " if groups[Outcome.UNCHANGED] else ""
    counts = f"{len(groups[Outcome.FIXED])} fixed, {unchanged}{len(groups[Outcome.REJECTED])} rejected, {len(groups[OPEN])} open"
    parts = [Section("", f"El-capitan review findings: {counts}.")] + [
        Section("", f"{titles[key]}\n\n" + "\n".join(lines)) for key, lines in groups.items() if lines
    ]
    return render_spaced(parts), groups[OPEN], reports
