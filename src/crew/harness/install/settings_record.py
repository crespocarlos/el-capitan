"""The install record of a Claude settings merge: what a merge added (`added`), recorded in the install manifest under
the destination's config dir, and how uninstall takes back only that (`unmerge`) or a later install drops a rule the
template has since lost (`retire_rules`). A rule or hook the destination held before is the user's and is never recorded.
"""

from __future__ import annotations

from pathlib import Path

from crew.harness.install import install_blocks
from crew.harness.install.install_blocks import write_json
from crew.lib.files import REAL, Writes

# Written by install, not carried in the template: install turns auto-memory off in a config dir only once
# that dir's Claude memory entries are imported, and a template key would turn it off before any migration.
AUTO_MEMORY_OFF = {"autoMemoryEnabled": False}
SANDBOX = {"sandbox": {"enabled": True}}


def same_rule(rule):
    """A rule in one spelling: the legacy `Bash(X:*)` is the template's `Bash(X *)`."""
    if isinstance(rule, str) and rule.startswith("Bash(") and rule.endswith(":*)"):
        return f"{rule[:-3]} *)"
    return rule


def retire_rules(dest, recorded, src, fs: Writes = REAL):
    """Drop from `dest` the rules an earlier install added (`recorded`) that the template does not carry now.

    A rule the user held before that install was never recorded, so it stays; a list install created
    goes once empty. Returns {list: [rule, ...]} of what was dropped, for the manifest to forget.
    """
    permissions = dest.get("permissions")
    template = src.get("permissions", {})
    dropped = {}
    if not isinstance(permissions, dict) or not isinstance(recorded, dict):
        return dropped
    for name, rules in (recorded.get("rules") or {}).items():
        current = permissions.get(name)
        if not isinstance(current, list) or not isinstance(rules, list):
            continue
        gone = [rule for rule in rules if rule in current and rule not in template.get(name, [])]
        if not gone:
            continue
        permissions[name] = [rule for rule in current if rule not in gone]
        dropped[name] = gone
        for rule in gone:
            print(f"  permissions: {'would retire' if fs.dry else 'retired'} {name} rule {rule}")
        if not permissions[name] and name in recorded.get("lists", []):
            del permissions[name]
    return dropped


def retire_recorded(manifest_home, dest_path, dest, src, fs: Writes = REAL):
    """(manifest section, rules dropped) for a merge recorded under `manifest_home`; (None, {}) without one."""
    if not manifest_home:
        return None, {}
    section = install_blocks.settings_section(Path(manifest_home), Path(dest_path).parent)
    recorded = (install_blocks.load_manifest(Path(manifest_home)) or {}).get(section)
    return section, retire_rules(dest, recorded, src, fs)


def forget(home: Path, section: str, dropped: dict, fs: Writes = REAL) -> None:
    """Remove the retired rules from the manifest's record, so a later rule of the user's spelled the same is theirs."""
    manifest = install_blocks.load_manifest(home)
    recorded = (manifest or {}).get(section)
    if not dropped or not isinstance(recorded, dict) or not isinstance(recorded.get("rules"), dict):
        return
    for name, gone in dropped.items():
        kept = [rule for rule in recorded["rules"].get(name, []) if rule not in gone]
        if kept:
            recorded["rules"][name] = kept
        else:
            recorded["rules"].pop(name, None)
    write_json(manifest, home / install_blocks.MANIFEST, fs)


def hook_dicts(hooks):
    """{(event, command): hook} of every registration in a `hooks` object (first wins), odd shapes skipped."""
    found = {}
    for event, entries in hooks.items() if isinstance(hooks, dict) else []:
        for entry in entries if isinstance(entries, list) else []:
            inner = entry.get("hooks") if isinstance(entry, dict) else None
            for hook in inner if isinstance(inner, list) else []:
                if isinstance(hook, dict):
                    found.setdefault((event, hook.get("command")), hook)
    return found


def hook_ids(hooks):
    """(event, command) of every registration in a `hooks` object, skipping shapes the merge never writes."""
    return set(hook_dicts(hooks))


def held_rules(data):
    """Every rule string in any permission list of a settings document."""
    permissions = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
    return {rule for rules in permissions.values() if isinstance(rules, list) for rule in rules if isinstance(rule, str)}


def added(before, src, created):
    """What a merge of `src` into `before` adds that `before` lacked.

    A rule the destination held in any list, or a hook it registered under the same event, is the
    user's even when the template has it too, so it is never recorded and an uninstall keeps it; a key
    the template's copy of such a hook adds (`onFailure`) is recorded in `hook_keys` and taken back.
    """
    permissions = before.get("permissions") if isinstance(before.get("permissions"), dict) else {}
    held = {same_rule(rule) for rule in held_rules(before)}
    template_rules = src.get("permissions", {})
    hooks, theirs, ours = before.get("hooks"), hook_dicts(before.get("hooks")), hook_dicts(src.get("hooks", {}))
    keys = [
        [event, command, key] for (event, command), hook in ours.items() if (event, command) in theirs for key in hook if key not in theirs[(event, command)]
    ]
    return {
        "created": created,
        "keys": [key for key in src if key not in before],
        "lists": [name for name in template_rules if name not in permissions],
        "events": [event for event in src.get("hooks", {}) if not isinstance(hooks, dict) or event not in hooks],
        "rules": {
            name: [r for r in rules if same_rule(r) not in held] for name, rules in template_rules.items() if any(same_rule(r) not in held for r in rules)
        },
        "hooks": sorted([list(pair) for pair in set(ours) - set(theirs)]),
        "hook_keys": sorted(keys),
    }


def unmerge(dest, recorded, src, warn):
    """`dest` without what install recorded as added (`added`); every other entry is the user's and stays.

    A key goes only while it still equals the template's value; a list, event or key install created goes
    once empty. A shape the merge never writes is skipped with a `warn` line, never an error.
    """
    drop_hooks(dest.get("hooks"), recorded, warn)
    template = hook_dicts(src.get("hooks", {}))
    for (event, command), hook in hook_dicts(dest.get("hooks")).items():
        for _, _, key in [k for k in recorded.get("hook_keys", []) if (k[0], k[1]) == (event, command)]:
            if key in hook and hook[key] == template.get((event, command), {}).get(key):
                del hook[key]
    permissions = dest.get("permissions")
    for name, rules in recorded.get("rules", {}).items():
        current = permissions.get(name) if isinstance(permissions, dict) else None
        if current is None:
            continue
        if not isinstance(current, list):
            warn(f"permissions.{name} is not a list; left as it is")
            continue
        permissions[name] = [rule for rule in current if rule not in rules]
        if not permissions[name] and name in recorded.get("lists", []):
            del permissions[name]
    for key in recorded.get("keys", []):
        if key in ("hooks", "permissions"):
            if dest.get(key) in ({}, None):
                dest.pop(key, None)
        elif key in dest and dest[key] == {**AUTO_MEMORY_OFF, **SANDBOX, **src}.get(key):
            del dest[key]
    return dest


def drop_hooks(hooks, recorded, warn):
    """Remove the recorded (event, command) registrations from a `hooks` object in place."""
    ours = {tuple(pair) for pair in recorded.get("hooks", [])}
    for event in list(hooks) if isinstance(hooks, dict) else []:
        if not any(event == e for e, _ in ours):
            continue
        entries = hooks[event]
        if not isinstance(entries, list):
            warn(f"hooks.{event} is not a list; left as it is")
            continue
        kept = []
        for entry in entries:
            inner = entry.get("hooks") if isinstance(entry, dict) else None
            if not isinstance(inner, list):
                warn(f"an entry of hooks.{event} is not an object with a hooks list; left as it is")
                kept.append(entry)
                continue
            left = [h for h in inner if not (isinstance(h, dict) and (event, h.get("command")) in ours)]
            if left or not inner:
                kept.append(entry if len(left) == len(inner) else {**entry, "hooks": left})
        hooks[event] = kept
        if not kept and event in recorded.get("events", []):
            del hooks[event]
