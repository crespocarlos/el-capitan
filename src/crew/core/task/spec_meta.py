"""A SPEC.md's YAML frontmatter as a typed `SpecMeta`: the one reader of its keys, and Gate 1's `tests` rule.

The block is parsed by `lib.markdown.frontmatter`, the frontmatter owner (python-frontmatter, loaded on the first
parse, never at import). The `status:` line is `task_status`'s, read and written by line; `spec_meta` refuses a status
the two readers read differently. `spec_migrate.py` moves a heading-format spec into this format.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from crew.core.task.task_status import StatusError, front_lines, spec_text, status_of, token
from crew.lib.markdown import frontmatter

TEXT_FIELDS = ("type", "branch", "base", "issue", "status")
FIELDS = (*TEXT_FIELDS, "tests")
NOT_RUNNABLE = ("none", '"none"')


class SpecMetaError(ValueError):
    """A frontmatter block the `SpecMeta` record refuses; the message names the key."""


@dataclass(frozen=True)
class SpecMeta:
    """The spec's metadata: empty strings for unset keys and `[...]` template placeholders; `tests` maps a layer to its
    commands, in the order written. `problem` is the `SpecMetaError` a lenient read set aside, "" for a valid block."""

    type: str = ""
    branch: str = ""
    base: str = ""
    issue: str = ""
    status: str = ""
    tests: dict[str, tuple[str, ...]] = field(default_factory=dict)
    problem: str = ""

    @property
    def test_commands(self) -> list[str]:
        """Every runnable command, layer by layer: what `crew-task.py ship` runs."""
        return [command for commands in self.tests.values() for command in commands if runnable(command)]


def runnable(command: str) -> bool:
    return bool(command) and command.lower() not in NOT_RUNNABLE and command[0] not in "[<"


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
    return SpecMeta(**values, tests=tests)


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


def spec_meta(text: str) -> SpecMeta:
    """The one reader of a spec's metadata; a spec with no frontmatter has none."""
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
    """Gate 1's check: the `[fail]` message when the frontmatter is invalid or a `tests` layer has no runnable command,
    else "". A spec with no `tests` passes: it has no commands to run."""
    try:
        meta = spec_meta(text)
    except SpecMetaError as error:
        return f"[fail] spec-frontmatter: {error}"
    empty = next((layer for layer, commands in meta.tests.items() if not any(map(runnable, commands))), None)
    return f"[fail] spec-typed-tests: tests.{empty} has no runnable command" if empty is not None else ""
