"""The two spec migrations `crew-task.py` runs over `~/.agent/tasks`: `migrate-specs` and `normalize-status`.

`migrate-specs` moves the `## Type:`, `## Branch:`, `## Base:`, `Issue:`, `## Status` and `## Tests` Command lines of a
heading-format spec into its frontmatter, keeping a `SPEC.md.bak`; install runs it, and it is deleted in the PR after
it has run. `normalize-status` rewrites only a legacy status token (`done` to `DONE`), keeping any suffix. Each reports
every file, and a second run changes nothing.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import TextIO

from crew.core.task.spec_meta import FIELDS, TEXT_FIELDS, SpecMetaError, mapping, runnable, spec_meta, validated
from crew.core.task.task_progress import ISSUE_REF, ISSUE_URL
from crew.core.task.task_status import LEGACY_STATUS, StatusError, canonical, front_lines, read_status, status_of, with_status
from crew.lib.files import atomic_write
from crew.lib.markdown import blank_fences, frontmatter_block, with_frontmatter

BACKUP = "SPEC.md.bak"
LEGACY_FIELD = re.compile(r"^## (Type|Branch|Base):[ \t]*(.*?)[ \t]*$")
LEGACY_TOKEN = re.compile(r"^`?([^`\s]+)`?$")  # the one-token value the heading reader took for a branch
LEGACY_ISSUE = re.compile(r"^[#>*\s-]*Issue\**:\**[ \t]*(.*?)[ \t]*$")  # `## Issue:`, `**Issue:**`, `> Issue:`, a list item
LEGACY_TESTS = re.compile(r"^## Tests")
LEGACY_SECTION = re.compile(r"^## [^#\s]")
LEGACY_LAYER = re.compile(r"^### +(\S*)")
LEGACY_COMMAND = re.compile(r"^\s*-?\s*(?:\*\*Command\*\*|Command):\s*(.+)$", re.IGNORECASE)


def legacy_fields(lines: list[str], drop: set[int], kept: list[str]) -> dict[str, str]:
    """The first `## Type:`, `## Branch:`, `## Base:` and `## Status` value each, as the heading readers took it; a
    Branch or Base those readers ignored (not one token) stays in the body and is named in `kept`."""
    found: dict[str, str] = {}
    for index, line in enumerate(lines):
        match = LEGACY_FIELD.match(line)
        name = match.group(1).lower() if match else ""
        if match and name not in found:
            raw = match.group(2)
            one = LEGACY_TOKEN.match(raw)
            value = (one.group(1) if one else "") if name in ("branch", "base") else raw
            if raw and not raw.startswith("[") and not value:
                kept.append(line)
                continue
            found[name] = "" if value.startswith("[") else value
            drop.add(index)
        elif LEGACY_STATUS.match(line) and "status" not in found:
            after = lines[index + 1] if index + 1 < len(lines) else ""
            filled = bool(after) and not after.startswith("#")
            found["status"] = after.strip() if filled else ""
            drop.update({index, index + 1} if filled else {index})
    return {key: value for key, value in found.items() if value}


def legacy_issue(lines: list[str], drop: set[int]) -> str:
    """The first `Issue:` line outside fences that names an issue, dropped: its URL, else its `owner/repo#n` or `#n`
    ref, which `issue_url` resolves through the task's repo. A `## Issue:` heading naming none is dropped too, its
    value kept unless it is a `[...]` placeholder."""
    for index, line in enumerate(blank_fences("\n".join(lines)).split("\n")):
        match = LEGACY_ISSUE.match(line)
        value = match.group(1) if match else ""
        named = ISSUE_URL.search(value) or ISSUE_REF.search(value)
        if named or (match and line.startswith("## Issue:")):
            drop.add(index)
            return named.group(0) if named else "" if value.startswith("[") else value
    return ""


def legacy_tests(lines: list[str], drop: set[int]) -> dict[str, list[str]]:
    """The `## Tests` Command lines by layer (the `###` heading's first word, lowercased), runnable ones only; every
    Command line is dropped. A Command outside a layer heading is a `SpecMetaError`."""
    start = next((index for index, line in enumerate(lines) if LEGACY_TESTS.match(line)), None)
    found: dict[str, list[str]] = {}
    if start is None:
        return found
    layer = None
    for index in range(start + 1, len(lines)):
        if LEGACY_SECTION.match(lines[index]):
            break
        heading, command = LEGACY_LAYER.match(lines[index]), LEGACY_COMMAND.match(lines[index])
        if heading:
            layer = heading.group(1).lower()
        elif command:
            if layer is None:
                raise SpecMetaError(f"line {index + 1}: a Command outside a ### layer heading")
            drop.add(index)
            value = command.group(1).strip().strip("`").strip()
            if runnable(value):
                found.setdefault(layer, []).append(value)
    return found


def emptied(lines: list[str], drop: set[int]) -> set[int]:
    """The `###` headings between `## Tests` and the next `## ` section, and `## Tests` itself, that the dropped Command
    lines leave with nothing under them; a heading anywhere else stays."""
    keep = [index for index in range(len(lines)) if index not in drop]
    start = next((position for position, index in enumerate(keep) if LEGACY_TESTS.match(lines[index])), None)
    if start is None:
        return set()
    end = next((position for position in range(start + 1, len(keep)) if LEGACY_SECTION.match(lines[keep[position]])), len(keep))
    section, gone = keep[start + 1 : end], set()
    for position, index in enumerate(section):
        rest = section[position + 1 :]
        under = next((at for at, later in enumerate(rest) if lines[later].startswith(("## ", "### "))), len(rest))
        if lines[index].startswith("### ") and not "".join(lines[later] for later in rest[:under]).strip():
            gone.add(index)
    if not "".join(lines[index] for index in section if index not in gone).strip():
        gone.add(keep[start])
    return gone


def without(lines: list[str], drop: set[int]) -> str:
    """The lines not in `drop`, a blank line left beside a removed one only once."""
    out: list[str] = []
    for index, line in enumerate(lines):
        if index in drop:
            continue
        if not line.strip() and out and not out[-1].strip() and (index - 1 in drop or index + 1 in drop):
            continue
        out.append(line)
    return "\n".join(out)


def migrated(text: str) -> tuple[str, list[str]]:
    """`(new text, kept lines)` for a spec in the heading format, or `("", [])` when it has no heading field left.

    Keys a frontmatter already holds win over the headings. The new text must read back (`spec_meta`) as the
    values written, with the status the heading reader read, or this raises `SpecMetaError`.
    """
    _, body = front_lines(text)
    drop: set[int] = set()
    kept: list[str] = []
    found: dict[str, object] = dict(legacy_fields(body, drop, kept))
    issue = legacy_issue(body, drop)
    tests = legacy_tests(body, drop)
    if not drop:
        return "", kept
    drop |= emptied(body, drop)
    found.update({"issue": issue} if issue else {})
    if tests:
        found["tests"] = {layer: commands[0] if len(commands) == 1 else commands for layer, commands in tests.items()}
    existing = mapping(text)
    fields = {key: value for key in FIELDS if (value := existing.get(key, found.get(key))) is not None}
    fields.update({key: value for key, value in existing.items() if key not in fields})
    content = without(body, drop).strip()
    result = with_frontmatter(frontmatter_block(fields), f"\n{content}\n" if content else "")
    if spec_meta(result) != validated(fields) or status_of(result) != (fields.get("status") or ""):
        raise SpecMetaError("the frontmatter does not read back as written")
    return result, kept


def summary(text: str) -> str:
    """`key=value` for each frontmatter key of a migrated spec, `tests` as its layers."""
    meta = spec_meta(text)
    pairs = [f"{key}={getattr(meta, key)}" for key in TEXT_FIELDS if getattr(meta, key)]
    return " ".join([*pairs, *([f"tests={','.join(meta.tests)}"] if meta.tests else [])]) or "no keys"


def migrate_all(tasks_dir: Path, apply: bool, out: TextIO | None = None) -> int:
    """`crew-task.py migrate-specs`: one line per task, and with `apply` each spec rewritten after its `SPEC.md.bak`
    (an existing backup is kept). Returns the specs migrated (or, in a dry run, to migrate), -1 when any failed."""
    sink = out or sys.stdout
    specs = sorted(tasks_dir.glob("*/SPEC.md"))
    changed = failed = 0
    for spec in specs:
        try:
            text = spec.read_text(encoding="utf-8")
            new, kept = migrated(text)
            if not new:
                print(f"unchanged: {spec.parent.name}: no heading field", file=sink)
                continue
            if apply:
                backup = spec.with_name(BACKUP)
                if not backup.exists():
                    atomic_write(backup, text)
                atomic_write(spec, new)
        except (OSError, SpecMetaError) as error:
            failed += 1
            print(f"error: {spec.parent.name}: {error}", file=sys.stderr)
            continue
        changed += 1
        print(f"{'migrated' if apply else 'would migrate'}: {spec.parent.name}: {summary(new)}", file=sink)
        for line in kept:
            print(f"  kept in the body (not one token): {line}", file=sink)
    print(f"{'migrated' if apply else 'would migrate'} {changed} of {len(specs)} spec(s)" + (f"; {failed} failed" if failed else ""), file=sink)
    return -1 if failed else changed


def rewritten(path: Path) -> str:
    """The SPEC.md text with a canonical status, or "" when the file needs no change.

    Returns "" for an unreadable file, an unset status, an already-canonical value, and an unknown
    token: a migration reports what it cannot fix rather than guessing a state for it.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    value = status_of(text)
    try:
        if not value or canonical(value) == value:
            return ""
        return with_status(text, canonical(value))
    except StatusError:
        return ""


def unknown_status(path: Path) -> str:
    """The status value of a spec that cannot be normalized because its token is not in the set."""
    value = read_status(path)
    if not value:
        return ""
    try:
        canonical(value)
    except StatusError as error:
        return str(error)
    return ""


def normalize_all(tasks_dir: Path, apply: bool, out: TextIO | None = None) -> int:
    """Report, and with `apply` rewrite, every spec whose status is not canonical.

    The return value counts the files changed (or, in a dry run, would change), so a caller can
    assert idempotence: the second run returns 0 and prints the same "already canonical" summary.
    """
    sink = out or sys.stdout
    changed = 0
    failed = 0
    specs = sorted(tasks_dir.glob("*/SPEC.md"))
    for spec in specs:
        problem = unknown_status(spec)
        if problem:
            print(f"skip: {spec.parent.name}: {problem}", file=sys.stderr)
            continue
        updated = rewritten(spec)
        if not updated:
            continue
        before = read_status(spec) or ""
        if apply:
            try:
                atomic_write(spec, updated)
            except OSError as error:
                failed += 1
                print(f"error: {spec}: {error}", file=sys.stderr)
                continue
        changed += 1
        print(f"{'normalized' if apply else 'would normalize'}: {spec}: {before} -> {canonical(before)}", file=sink)
    verb = "normalized" if apply else "would normalize"
    print(f"{verb} {changed} of {len(specs)} spec(s)" + ("" if changed else ": already canonical"), file=sink)
    if failed:
        print(f"error: {failed} spec(s) not written", file=sys.stderr)
        return -1
    return changed
