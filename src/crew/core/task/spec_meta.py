"""A SPEC.md's YAML frontmatter as a typed `SpecMeta`: the one reader of its keys, and Gate 1's `tests` rule.

The block is parsed by `lib.markdown.frontmatter`, the frontmatter owner (python-frontmatter, loaded on the first
parse, never at import). The `status:` line is `task_status`'s, read and written by line; `spec_meta` refuses a status
the two readers read differently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from crew.core.task.task_status import StatusError, closing, front_lines, spec_text, status_of, token
from crew.lib.markdown import frontmatter, sections

TEXT_FIELDS = ("type", "branch", "base", "issue", "status")
FIELDS = (*TEXT_FIELDS, "tests", "post_pr")
NOT_RUNNABLE = ("none", '"none"')
POST_PR_CRITERION = re.compile(r"^- \[ \] \[post-pr\](?:\s|$)")
# A standalone `<words>` or `[words]` token: not `[ -f x ]`, `.[test]`, `t[json]`, `[a-z]*` or a `<file` redirect.
PLACEHOLDER = re.compile(r"(?<!\S)<[A-Za-z][\w -]*>(?!\S)|(?<![\w.:])\[[A-Za-z][\w -]*\](?!\S)")
WRITES = re.compile(r"(?<!\S)--(?:fix|write)(?![\w-])")


class SpecMetaError(ValueError):
    """A frontmatter block the `SpecMeta` record refuses; the message names the key."""


@dataclass(frozen=True)
class SpecMeta:
    """The spec's metadata: empty strings for unset keys and `[...]` template placeholders; `tests` maps a layer to its
    commands, in the order written; `post_pr` is the informational external-check labels. `problem` is the
    `SpecMetaError` a lenient read set aside, "" for a valid block."""

    type: str = ""
    branch: str = ""
    base: str = ""
    issue: str = ""
    status: str = ""
    tests: dict[str, tuple[str, ...]] = field(default_factory=dict)
    post_pr: tuple[str, ...] = ()
    problem: str = ""


def runnable(command: str) -> bool:
    return bool(command) and command.lower() not in NOT_RUNNABLE and not PLACEHOLDER.fullmatch(command)


def command_problem(command: str) -> str:
    """Why Gate 1 refuses a `tests` command, "" when none: a placeholder token (`<files>`, `[command]`) in it, or a
    flag that writes files (`--fix`, `--write`). `tests:` is frozen past DRAFTING, so it is caught here."""
    if PLACEHOLDER.search(command):
        return "holds a placeholder"
    return "writes files" if WRITES.search(command) else ""


def text_value(key: str, value: object) -> str:
    """A text key's value: "" for null or a `[...]` placeholder; a number or a list is refused, so `8.10` is quoted."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SpecMetaError(f"`{key}` must be a string; quote it ({key}: '{value}')")
    return "" if value.strip().startswith("[") else value.strip()


def layers(value: object) -> dict[str, tuple[str, ...]]:
    """`tests`: a non-empty map of layer to a command or a list of commands."""
    if not isinstance(value, dict) or not value:
        raise SpecMetaError("`tests` must map each layer to its command (unit: <command>)")
    found = {}
    for layer, commands in value.items():
        listed = [commands] if isinstance(commands, str) else commands
        if not isinstance(layer, str) or not isinstance(listed, list) or not all(isinstance(each, str) for each in listed):
            raise SpecMetaError(f"`tests.{layer}` must be a command or a list of commands")
        found[layer] = tuple(each.strip() for each in listed)
    return found


def post_pr_labels(value: object) -> tuple[str, ...]:
    """`post_pr`: non-empty, distinct informational labels for checks that exist after a PR opens."""
    if not isinstance(value, list) or not value:
        raise SpecMetaError("`post_pr` must be a non-empty list of labels")
    if not all(isinstance(label, str) for label in value):
        raise SpecMetaError("`post_pr` entries must be non-empty strings")
    labels = tuple(label.strip() for label in value)
    if any(not label or PLACEHOLDER.fullmatch(label) for label in labels):
        raise SpecMetaError("`post_pr` entries must be non-empty, non-placeholder strings")
    if len(set(labels)) != len(labels):
        raise SpecMetaError("`post_pr` entries must be unique")
    return labels


def validated(fields: dict) -> SpecMeta:
    """The `SpecMeta` of a parsed frontmatter map, refusing an unknown key, a wrong type or an unknown status token."""
    unknown = sorted(str(key) for key in fields if key not in FIELDS)
    if unknown:
        raise SpecMetaError(f"unknown frontmatter key {', '.join(unknown)}; a spec's keys are {', '.join(FIELDS)}")
    values = {key: text_value(key, fields.get(key)) for key in TEXT_FIELDS}
    try:
        token(values["status"])
    except StatusError as error:
        raise SpecMetaError(str(error)) from error
    tests = layers(fields["tests"]) if fields.get("tests") is not None else {}
    post_pr = post_pr_labels(fields["post_pr"]) if fields.get("post_pr") is not None else ()
    return SpecMeta(**values, tests=tests, post_pr=post_pr)


def mapping(text: str) -> dict:
    """The spec's frontmatter as a map (`lib.markdown.frontmatter`), {} when the spec opens none; a block that is no
    YAML map is a `SpecMetaError`."""
    text = spec_text(text)
    if front_lines(text)[0] is None:
        return {}
    fields, why = frontmatter(text)
    if fields is None:
        raise SpecMetaError(why)
    return fields


def post_pr_criterion_problem(text: str) -> str:
    """Why an unchecked post-PR marker in acceptance criteria is invalid, "" when absent."""
    body = next((part.body for part in sections(text) if part.heading.strip() == "## Acceptance criteria"), "")
    if any(POST_PR_CRITERION.match(line) for line in body.splitlines()):
        return "`post_pr` must be a non-empty list of labels; do not use unchecked `[post-pr]` acceptance criteria"
    return ""


def spec_meta(text: str) -> SpecMeta:
    """The one reader of a spec's metadata; a spec with no frontmatter has none."""
    if problem := post_pr_criterion_problem(text):
        raise SpecMetaError(problem)
    meta = validated(mapping(text))
    if meta.status != status_of(text):
        raise SpecMetaError(f"`status` reads as {meta.status!r} to YAML and {status_of(text)!r} to the guard; write it on one line")
    return meta


def lenient_meta(text: str) -> SpecMeta:
    """`spec_meta`, or for an invalid frontmatter each text key that is valid on its own, with the error as `problem`:
    a listing renders a malformed task and names why, and the gates read `spec_meta` and refuse it."""
    try:
        return spec_meta(text)
    except SpecMetaError as error:
        problem = str(error)
    try:
        fields = mapping(text)
    except SpecMetaError:
        fields = {}
    values = {}
    for key in TEXT_FIELDS[:-1]:  # `status` is `status_of`'s
        try:
            values[key] = text_value(key, fields.get(key))
        except SpecMetaError:
            continue
    return SpecMeta(**values, problem=problem)


def tests_problem(text: str) -> str:
    """Gate 1's check: the `[fail]` message when the frontmatter is invalid, a `tests` layer has no runnable command, or
    a `tests` command holds a placeholder or writes files (`command_problem`), else "". A spec with no `tests` passes."""
    try:
        meta = spec_meta(text)
    except SpecMetaError as error:
        return f"[fail] spec-frontmatter: {error}"
    empty = next((layer for layer, commands in meta.tests.items() if not any(map(runnable, commands))), None)
    if empty is not None:
        return f"[fail] spec-typed-tests: tests.{empty} has no runnable command"
    named = ((layer, command, command_problem(command)) for layer, commands in meta.tests.items() for command in commands)
    found = next(((layer, command, why) for layer, command, why in named if why), None)
    return f"[fail] spec-typed-tests: tests.{found[0]} `{found[1]}` {found[2]}" if found else ""


def with_tests(text: str, tests: dict[str, list[str]]) -> str:
    """The spec text with its frontmatter's top-level `tests:` block (the key line and the lines indented under it, a
    column-0 `#` comment among them included) replaced by `tests`, or added before the closing `---`; every other line
    stays as written."""
    import yaml  # only an amend writes YAML; a read never loads it here

    lines = spec_text(text).split("\n")
    end = closing(lines)
    if end is None:
        raise SpecMetaError("SPEC.md has no frontmatter")
    start = next((index for index in range(1, end) if re.match(r"tests\s*:", lines[index])), end)
    key = (index for index in range(start + 1, end) if lines[index] and not lines[index][0].isspace() and not lines[index].startswith("#"))
    stop = next(key, end) if start < end else end
    block = yaml.safe_dump({"tests": tests}, sort_keys=False, default_flow_style=False, width=1 << 16).rstrip("\n").split("\n")
    return "\n".join(lines[:start] + block + lines[stop:])
