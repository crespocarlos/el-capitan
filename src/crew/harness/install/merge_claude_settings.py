"""Merge the claude-code adapter's settings fragment into a Claude config dir's settings.json, idempotently.

Usage: python -m crew.harness.install.merge_claude_settings <src> <dest> [--manifest <home>] [--auto-memory-off] [--sandbox]
[--dry-run]. A template hook takes the place of the destination's hook with its command, every other hook and rule is
kept, and a registration of a retired script (`hooks_retirement.retired`) is dropped; with `--manifest`, what the merge added is
recorded (`settings_record.added`). `--dry-run` prints each write instead of making it (`crew.lib.files.Writes`).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from crew.harness.install import install_blocks
from crew.harness.install.hooks_retirement import retired
from crew.harness.install.install_blocks import write_json
from crew.harness.install.settings_record import AUTO_MEMORY_OFF, SANDBOX, added, forget, retire_recorded, same_rule
from crew.lib.files import REAL, Writes


def template_commands(entries):
    return {hook.get("command") for entry in entries for hook in entry.get("hooks", [])}


def merge_event(existing, incoming):
    """The destination's entries of one event without the template's commands and the retired ones, then the
    template's entries. Matcher is not a unique key, so entries are never replaced wholesale."""
    ours = template_commands(incoming)
    kept = []
    for entry in existing:
        remaining = []
        for hook in entry.get("hooks", []):
            if hook.get("command") in ours:
                continue
            if retired(hook.get("command")):
                print(f"  Retiring hook registration: {hook.get('command')}")
                continue
            remaining.append(hook)
        if remaining:
            kept.append({**entry, "hooks": remaining})
    seen, appended = set(), []
    for entry in incoming:
        # The template may list one command under several matchers; register it once.
        unique = [h for h in entry.get("hooks", []) if h.get("command") not in seen]
        if unique:
            seen.update(h.get("command") for h in unique)
            appended.append({**entry, "hooks": unique})
    return kept + appended


def rule_command(rule):
    """The command a `Bash(...)` rule names, or None for a rule of another tool.

    A rule is `Bash(<command> *)`, and the command may contain spaces, so the prefix is everything
    before the trailing wildcard. This identity decides whether the template owns a rule: the same
    command must not end up in both `allow` and `ask`, which is the collision that makes a permission
    decision depend on evaluation order.
    """
    if not isinstance(rule, str) or not rule.startswith("Bash(") or not rule.endswith(")"):
        return None
    body = rule[len("Bash(") : -1]
    return body[:-2] if body.endswith(" *") else body.rstrip(":*")


def rule_scope(rule):
    """(tool, glob) for a path-scoped rule such as `Write(~/.agent/tasks/**)`, else None."""
    if not isinstance(rule, str) or "(" not in rule or not rule.endswith(")"):
        return None
    tool, _, scope = rule[:-1].partition("(")
    if tool.startswith("Bash") or not scope:
        return None
    return tool, scope


def superseded(existing, incoming):
    """True when `incoming` narrows `existing`: same tool, and a scope inside the same glob prefix.

    Narrowing retires the broader rule: merged additively, `**` beside `*/SPEC.md` still matches
    everything, so the narrower rule would change nothing.

    The comparison strips the wildcard portion rather than taking the parent directory: `tasks/**`
    and `tasks/*/SPEC.md` have different parents (`tasks` and `tasks/*`) but share the prefix
    `tasks/`, which is what makes one a narrowing of the other.
    """
    old, new = rule_scope(existing), rule_scope(incoming)
    if not old or not new or old[0] != new[0]:
        return False
    if not old[1].endswith("/**") or new[1].endswith("/**"):
        return False
    shared = old[1][: -len("/**")]
    return new[1].startswith(shared + "/")


def merge_permissions(dest, src):
    """Reconcile the three permission lists, template rules winning for the commands it names.

    `allow` and `ask` are merged rather than replaced so a user's own rules survive; a template rule
    for a command the destination lists elsewhere is moved to the template's list, so no two lists
    claim one command. `deny` is additive: nothing is ever un-denied by an install.
    `additionalDirectories` is additive too, and `added` records only the directories the destination
    lacked, so an uninstall keeps the user's own.
    """
    dest_perm = dest.setdefault("permissions", {})
    src_perm = src.get("permissions", {})
    changed = []
    for name in ("allow", "ask"):
        template = src_perm.get(name, [])
        spelled = {same_rule(rule) for rule in template}
        held = {same_rule(rule) for rule in dest_perm.get(name, [])}
        # A rule the user already holds in another spelling keeps the user's spelling, and is not added twice.
        incoming = [rule for rule in template if same_rule(rule) not in held]
        owned = {rule_command(rule) for rule in template} - {None}
        existing = [rule for rule in dest_perm.get(name, []) if rule_command(rule) not in owned or same_rule(rule) in spelled]
        narrowed = [rule for rule in existing if any(superseded(rule, new) for new in incoming)]
        if narrowed:
            existing = [rule for rule in existing if rule not in narrowed]
            for rule in narrowed:
                replacement = next(new for new in incoming if superseded(rule, new))
                print(f"  permissions: {rule} -> {replacement}")
        for other in ("allow", "ask"):
            if other == name:
                continue
            before = dest_perm.get(other, [])
            after = [rule for rule in before if rule_command(rule) not in owned]
            if len(after) != len(before):
                dest_perm[other] = after
                changed.extend(f"moved from {other}: {rule}" for rule in before if rule not in after)
        merged = list(dict.fromkeys(existing + incoming))
        if merged != dest_perm.get(name, []):
            dest_perm[name] = merged
    for name in ("deny", "additionalDirectories"):
        for rule in src_perm.get(name, []):
            if rule not in dest_perm.setdefault(name, []):
                dest_perm[name].append(rule)
    for note in changed:
        print(f"  permissions: {note}")
    return dest


def expand_dirs(src, home):
    """`src` with each `~/` entry of `permissions.additionalDirectories` written as an absolute path under `home`.

    Claude Code's docs do not say that `~` is expanded in that key, so install writes the path itself; the
    manifest records the expanded string, and uninstall expands the template the same way to match it.
    """
    permissions = src.get("permissions") if isinstance(src, dict) else None
    if not isinstance(permissions, dict) or not isinstance(permissions.get("additionalDirectories"), list):
        return src
    expanded = [f"{home}/{d[2:]}" if isinstance(d, str) and d.startswith("~/") else d for d in permissions["additionalDirectories"]]
    return {**src, "permissions": {**permissions, "additionalDirectories": expanded}}


def read_template(src_path: str, opt_in: dict) -> dict:
    """The template, plus the `opt_in` keys (`AUTO_MEMORY_OFF` once no Claude memory entry is left to import, `SANDBOX`), with its
    directories expanded under $HOME (`expand_dirs`)."""
    with open(src_path, encoding="utf-8") as f:
        src = json.load(f)
    if isinstance(src, dict):
        src = {**opt_in, **src}
    return expand_dirs(src, os.path.expanduser("~"))


class MergeError(Exception):
    """A merge that cannot proceed; its message is the one stderr line, and the exit is 2."""


def parse_arguments(argv: list[str]) -> tuple[str, str, str | None, dict, Writes]:
    """(src, dest, manifest home or None, the opt-in keys, the write sink) from the command line, or MergeError with
    the usage."""
    flags = {"--auto-memory-off": AUTO_MEMORY_OFF, "--sandbox": SANDBOX}
    opt_in = {key: value for flag, keys in flags.items() if flag in argv for key, value in keys.items()}
    arguments = [argument for argument in argv if argument not in flags and argument != "--dry-run"]
    usage = MergeError(
        "usage: python -m crew.harness.install.merge_claude_settings <src> <dest> [--manifest <home>] [--auto-memory-off] [--sandbox] [--dry-run]"
    )
    try:
        src, dest, *manifest = arguments
    except ValueError:
        raise usage from None
    manifest_home = manifest[-1] if manifest else None
    if manifest not in ([], ["--manifest", manifest_home]):
        raise usage
    return src, dest, manifest_home, opt_in, Writes(dry="--dry-run" in argv)


def read_destination(dest_path: str) -> tuple[dict, str]:
    """The destination object and its original text, ({}, "") when the file does not exist."""
    if not os.path.exists(dest_path):
        return {}, ""
    try:
        with open(dest_path, encoding="utf-8") as f:
            original = f.read()
        dest = json.loads(original)
    except (OSError, json.JSONDecodeError) as error:
        raise MergeError(f"merge_claude_settings: cannot read {dest_path}: {error}") from error
    if not isinstance(dest, dict):
        raise MergeError(f"merge_claude_settings: {dest_path} is not a JSON object")
    return dest, original


def merge_hooks(dest: dict, src: dict) -> None:
    """Merge each template event into `dest`. An event the template dropped can still hold a retired registration,
    so it is merged against nothing; one left empty goes."""
    dest_hooks = dest.setdefault("hooks", {})
    for event_type, entries in src.get("hooks", {}).items():
        dest_hooks[event_type] = merge_event(dest_hooks.get(event_type, []), entries)
    for event_type in [e for e in dest_hooks if e not in src.get("hooks", {})]:
        dest_hooks[event_type] = merge_event(dest_hooks[event_type], [])
        if not dest_hooks[event_type]:
            del dest_hooks[event_type]


def write_merged(dest: dict, src: dict, dest_path: str, original: str, manifest_home: str | None, recorded: dict, fs: Writes = REAL) -> None:
    """Back up and write the merged file, then record in the install manifest what the merge added."""
    try:
        # Before anything is written: an unreadable manifest stops the merge with the file unchanged.
        section, dropped = retire_recorded(manifest_home, dest_path, dest, src, fs)
        if original:
            install_blocks.backup(Path(dest_path), original, fs)
        write_json(dest, Path(dest_path), fs)
        if section and manifest_home:
            forget(Path(manifest_home), section, dropped, fs)
            install_blocks.record(Path(manifest_home), section, recorded, fs)
    except (OSError, install_blocks.ManifestError) as error:
        raise MergeError(f"merge_claude_settings: cannot write {dest_path} or its install record: {error}") from error


def merge(argv: list[str]) -> str:
    """Run one merge from its command line; its summary line, or MergeError."""
    src_path, dest_path, manifest_home, opt_in, fs = parse_arguments(argv)
    try:
        src = read_template(src_path, opt_in)
    except (OSError, json.JSONDecodeError) as error:
        raise MergeError(f"merge_claude_settings: cannot read template: {error}") from error
    dest, original = read_destination(dest_path)
    recorded = added(json.loads(original) if original else {}, src, not os.path.exists(dest_path))
    merge_hooks(dest, src)
    merge_permissions(dest, src)
    for key, value in src.items():
        if key not in ("hooks", "permissions") and key not in dest:
            dest[key] = value
    write_merged(dest, src, dest_path, original, manifest_home, recorded, fs)
    return f"  {'Would merge' if fs.dry else 'Merged'} {dest_path}"


def main() -> int:
    try:
        summary = merge(sys.argv[1:])
    except MergeError as error:
        print(error, file=sys.stderr)
        return 2
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
