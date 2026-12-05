"""The hunk artifacts of a review: `hunks.json`, `hunks.md`, `hunks.index.md` and `package.diff`.

`check_diff` refuses an empty or non-unified diff and one with no hunk; `write_hunks` writes the four files;
`changed_text` is a parsed diff's changed lines by path, what the lens selection reads.
`prepare` writes through here. Parsing: `review_parse`. `numbered` is the diff a package embeds: each row behind
its new-file line, the line an anchor cites.
"""

from __future__ import annotations

import json
from pathlib import Path

from crew.core.review.deletion_notes import deletion_note, removed_count
from crew.core.review.review_parse import HUNK_HEADER, parse
from crew.lib.markdown import Section, fence, render_section, render_spaced

HUNKS_HEADING = "# Hunks"
GENERATED_TASTE = 60
GENERATED_NOTE = "# {path}: likely generated, +{added}/-{removed} lines omitted ({ids}); read it only if it matters"  # a diff line, not a heading
GUTTER = "│"


def numbered(diff: str) -> str:
    """The diff with each hunk row behind the `n` `parse` gives it in `hunks.json` (`722│+ code`): a removed row's
    gutter blank, a `\\ No newline` line and every line outside a hunk without one. A file's `index`, `---` and
    `+++` lines are left out: its `diff --git` line already names it."""
    hunks = parse(diff)["hunks"]
    width = len(str(max((row.get("n", 0) for hunk in hunks for row in hunk["lines"]), default=0)))
    lines, out = diff.split("\n"), []
    opened, rows, in_file = iter(hunks), None, False
    for index, line in enumerate(lines):
        if line.startswith("diff --git "):
            in_file, rows = True, None
        elif in_file and HUNK_HEADER.match(line):
            rows = iter(next(opened)["lines"])
        elif in_file and rows is None and line.startswith(("index ", "--- ", "+++ ")):
            continue
        elif rows is not None and (line[:1] in " +-\\" or (line == "" and index < len(lines) - 1)):  # the rows parse keeps
            row = next(rows, {})
            if row.get("t") in {"+", " ", "-"}:
                line = f"{row.get('n', ''):>{width}}{GUTTER}{line}"
        out.append(line)
    return "\n".join(out)


def index_markdown(parsed: dict) -> str:
    """The hunk index alone: each file's hunk ids with their new-file start line and size, and its flags."""
    return render_section(index_section(parsed))


def index_section(parsed: dict) -> Section:
    """The hunk index's heading and its lines, one per file."""
    by_id = {hunk["id"]: hunk for hunk in parsed["hunks"]}
    out = []
    for entry in parsed["files"]:
        flags = [
            entry["status"] if entry["status"] != "modified" else "",
            "likely-generated" if entry["generated"] else "",
            "diff-too-large" if entry.get("suppressed") else "",
        ]
        ids = ", ".join(
            f"{hunk_id} @{by_id[hunk_id]['newStart']}(+{by_id[hunk_id]['additions']}/-{by_id[hunk_id]['deletions']})" for hunk_id in entry["hunkIds"]
        )
        label = f" [{', '.join(f for f in flags if f)}]" if any(flags) else ""
        out.append(f"- `{entry['path']}`{label}: {ids}")
    title = f"# Hunk index ({len(parsed['hunks'])} hunks in {len(parsed['files'])} files)"
    return Section(title, "\n".join(out))


def hunk_lines(entry: dict, hunk: dict) -> list[str]:
    """One hunk's body lines: its diff (a generated file's first `GENERATED_TASTE`), or why it is left out."""
    if hunk.get("suppressed"):
        note = ", almost certainly generated" if entry["generated"] else ""
        return [f"(+{hunk['additions']}/-{hunk['deletions']}: diff too large to include{note}. Read it only if it matters.)"]
    if not hunk["lines"]:
        return []
    shown = hunk["lines"][:GENERATED_TASTE] if entry["generated"] else hunk["lines"]
    body = [f"{line['t']}{line['s']}" + (f" …({line['cut'] - len(line['s'])} more chars)" if line.get("cut") else "") for line in shown]
    omitted = [f"({len(hunk['lines']) - len(shown)} more lines of a likely generated file omitted)"] if len(shown) < len(hunk["lines"]) else []
    return [*fence("\n".join(body), "diff").split("\n"), *omitted]


def markdown(parsed: dict) -> str:
    """Hunk index plus bodies, in the shape the layer-mapping pass reads: one section per heading, each body running
    to the next heading: the index, a blank line, then `# Hunks` and each file two blank lines apart, a file's heading
    and its hunks one apart."""
    by_id = {hunk["id"]: hunk for hunk in parsed["hunks"]}
    files = [Section(HUNKS_HEADING, "")]
    for entry in (entry for entry in parsed["files"] if entry["hunkIds"]):
        suffix = f" (renamed from {entry['oldPath']})" if entry["status"] == "renamed" else ""
        if entry["status"] not in {"modified", "renamed"}:
            suffix = f" ({entry['status']})"
        hunks = [Section(f"## FILE {entry['path']}{suffix}", "")]
        for hunk_id in entry["hunkIds"]:
            hunk = by_id[hunk_id]
            context = f" {hunk['context']}" if hunk["context"] else ""
            hunks.append(Section(f"### {hunk_id} — {hunk['header']}{context}", "\n".join(hunk_lines(entry, hunk))))
        files.append(Section("", render_spaced(hunks)))
    return render_spaced([Section("", index_markdown(parsed)), Section("", render_spaced(files, blank_lines=2))])


def package_diff(diff: str, parsed: dict) -> str:
    """The diff a persona package embeds, collapsing generated and deleted file bodies to notes."""
    by_id = {hunk["id"]: hunk for hunk in parsed["hunks"]}
    out: list[str] = []
    file_index = -1
    skipping = False
    deleted_note_pending = False
    lines = diff.split("\n")
    for line in lines:
        if line.startswith("diff --git "):
            if deleted_note_pending:
                entry = parsed["files"][file_index]
                out.append(_deleted_note(entry, by_id))
            file_index += 1
            skipping = False
            deleted_note_pending = 0 <= file_index < len(parsed["files"]) and parsed["files"][file_index]["status"] == "deleted"
        elif deleted_note_pending and HUNK_HEADER.match(line):
            out.append(_deleted_note(parsed["files"][file_index], by_id))
            deleted_note_pending = False
            skipping = True
        elif not skipping and 0 <= file_index < len(parsed["files"]) and parsed["files"][file_index]["byName"] and HUNK_HEADER.match(line):
            entry = parsed["files"][file_index]
            added = sum(by_id[i]["additions"] for i in entry["hunkIds"])
            removed = sum(by_id[i]["deletions"] for i in entry["hunkIds"])
            out.append(GENERATED_NOTE.format(path=entry["path"], added=added, removed=removed, ids=", ".join(entry["hunkIds"])))
            skipping = True
        if not skipping:
            out.append(line)
    if deleted_note_pending:
        out.append(_deleted_note(parsed["files"][file_index], by_id))
    return "\n".join(out)


def _deleted_note(entry: dict, by_id: dict[str, dict]) -> str:
    """Render the package-level identity note for one deleted file."""
    removed, ids = removed_count(entry["path"], entry.get("hunkIds"), by_id)
    return deletion_note(entry["path"], removed, ids)


def check_diff(text: str, origin: str) -> dict:
    """The parsed diff, or ValueError naming why there is nothing to map."""
    if not text.strip():
        raise ValueError(f"{origin} is empty; there is no diff to map")
    if "diff --git " not in text and not HUNK_HEADER.search(text.split("\n")[0]):
        raise ValueError(f"{origin} is not a unified diff (no `diff --git` line)")
    parsed = parse(text)
    if not parsed["hunks"]:
        raise ValueError(f"{origin} contains no hunks")
    return parsed


def changed_text(parsed: dict) -> dict[str, str]:
    """Each changed path's added and removed lines, what the lens selection reads beside the paths."""
    text: dict[str, list[str]] = {}
    for hunk in parsed["hunks"]:
        text.setdefault(hunk["file"], []).extend(row["s"] for row in hunk.get("lines") or [] if row["t"] in "+-")
    return {path: "\n".join(lines) for path, lines in text.items()}


def write_hunks(parsed: dict, out: Path, package: str) -> None:
    """Write the four hunk artifacts to `out`; `package` is the diff personas embed."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "hunks.json").write_text(json.dumps(parsed, indent=2) + "\n", encoding="utf-8")
    (out / "hunks.md").write_text(markdown(parsed), encoding="utf-8")
    (out / "hunks.index.md").write_text(index_markdown(parsed) + "\n", encoding="utf-8")
    (out / "package.diff").write_text(package, encoding="utf-8")
