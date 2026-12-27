"""`elcap hook <harness> <event>`: the one entry point every hook registration runs. The adapter normalises the
payload, each canonical event it serves runs its `contract.json` rules from ~/.agent/hooks (the event on stdin), and
the adapter encodes the first deny, else the first followup, else the context. A `fail: closed` rule that is missing,
fails or times out denies; an open one is skipped with one stderr line; an internal error denies an event with a
closed rule and allows the rest. Each served event is first stamped in the heartbeat that `elcap doctor` and
`capture_stalled` read. `--record <dir>|off` saves each payload's structure, values replaced, for the owner's probe.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

from harness.runtime import mcp_roles
from harness.targets import adapters
from lib.files import atomic_write, checkout, parse_stamp, read_json_object, utc_now, utc_stamp
from lib.runtime import RuntimePaths

Runner = Callable[..., subprocess.CompletedProcess]

FRESH = 60.0  # seconds: a stamp this young is not rewritten, so most hook calls skip the write
USAGE = "usage: elcap hook <harness> <event> < payload | elcap hook --record <dir>|off"


def redacted(value: object) -> object:
    """The same shape with every value replaced: a string by its kind, a number by 0, a list by its first item."""
    if isinstance(value, dict):
        return {key: redacted(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redacted(value[0])] if value else []
    if isinstance(value, bool) or value is None:
        return value
    return 0 if isinstance(value, (int, float)) else "<string>"


def record(harness: str, native: str, payload: dict) -> None:
    """While recording is on, the payload's structure for this event and tool, once; a failure never reaches dispatch."""
    try:
        target = Path(RuntimePaths.default().hook_record.read_text(encoding="utf-8").strip())
        tool = str(payload.get("tool_name") or "")
        path = target / harness / (f"{native}-{tool}.json" if tool else f"{native}.json")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(redacted(payload), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, TypeError, ValueError):
        return


def outcome(stdout: str) -> dict:
    """A rule's answer: a JSON object with `deny`, `followup` or `context`, else its text as context."""
    text = stdout.strip()
    if text.startswith("{"):
        try:
            found = json.loads(text)
        except ValueError:
            found = None
        if isinstance(found, dict):
            return {key: found[key] for key in ("deny", "followup", "context") if isinstance(found.get(key), str) and found[key]}
    return {"context": text} if text else {}


def run_module(rule: dict, hooks: Path, event: dict, errors: list[str], env: Mapping[str, str]) -> tuple[str, dict]:
    """A rule named by `python`, run in this process on a thread the rule's timeout bounds: the reason it could not
    answer (empty when it did) and its answer."""
    found: dict = {}
    failed: list[BaseException] = []

    def call() -> None:
        try:
            found.update(importlib.import_module(rule["python"]).run(event, env, hooks, errors))
        except BaseException as error:
            failed.append(error)

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(rule["timeout"])
    if worker.is_alive():
        return "did not finish: TimeoutExpired", {}
    return (f"did not finish: {type(failed[0]).__name__}" if failed else ""), found


def run_rule(rule: dict, hooks: Path, event: dict, errors: list[str], run: Runner = subprocess.run, env: Mapping[str, str] | None = None) -> dict:
    """The rule's answer; when it cannot give one, a deny for a closed rule and nothing (one stderr line) for an open one.
    `run` starts a script rule's process (a test passes one bound to its own environment); `env` is what a module rule reads."""
    if "python" in rule:
        why, answer = run_module(rule, hooks, event, errors, os.environ if env is None else env)
        return refusal(rule, why, errors) if why else answer
    why, said, script = "", "", hooks / rule["run"]
    cwd = event["cwd"] if event["cwd"] and Path(event["cwd"]).is_dir() else None
    try:
        if not script.is_file():
            why = f"{script} is missing"
        else:
            done = run(["bash", str(script)], input=json.dumps(event), capture_output=True, text=True, timeout=rule["timeout"], cwd=cwd)
            errors.extend(line for line in done.stderr.splitlines() if line.strip())
            why, said = (f"exit {done.returncode}" if done.returncode else ""), done.stdout
    except (OSError, subprocess.TimeoutExpired) as error:
        why = f"did not finish: {type(error).__name__}"
    return outcome(said) if not why else refusal(rule, why, errors)


def refusal(rule: dict, why: str, errors: list[str]) -> dict:
    """A rule that could not answer: a deny for a closed rule, nothing (one stderr line) for an open one."""
    if rule["fail"] == "closed":
        return {"deny": f"{rule['name']} could not judge this call ({why}); run elcap doctor"}
    errors.append(f"elcap hook: rule {rule['name']} skipped ({why})")
    return {}


def repository(cwd: str) -> Path | None:
    """The checkout holding `cwd`: the nearest directory with a `.git`, else `cwd` itself; None without a directory."""
    if not cwd or not Path(cwd).is_dir():
        return None
    here = Path(cwd).resolve()
    return next((place for place in (here, *here.parents) if (place / ".git").exists()), here)


def with_code_search(event: dict) -> dict:
    """A subagent's search or tool event with `code_search`, the repository's code-search servers, and `checkout`, its
    root, for the skill gate's code-search lookup: the repository's AGENTS.md `mcp:` line decides, as it does for a
    dispatched package."""
    if not event.get("agent_type") or not {"pre_shell", "pre_read", "post_tool"} & set(event["events"]):
        return event
    root = repository(event.get("cwd") or "")
    try:
        roles = mcp_roles.repo_roles(root, Path.home())[0]
    except (OSError, ValueError):  # an unreadable map gates nothing: the lookup gate fails open
        return event
    return {**event, "code_search": roles.get("code_search", []), "checkout": str(root or "")}


def dispatch(event: dict, hooks: Path, errors: list[str], run: Runner = subprocess.run, env: Mapping[str, str] | None = None) -> dict:
    """Every rule of every canonical event the call serves, in contract order, until one denies. A contract stamped with
    another version than this `elcap hook`'s denies for its closed rules: install wrote them together. `run` and `env` are
    what a test binds the rules to: the process starter of a script rule, and the environment a module rule reads."""
    contract = adapters.contract(hooks)
    event = with_code_search(event)
    followups: list[str] = []
    contexts: list[str] = []
    for canonical in event["events"]:
        for rule in (rule for rule in contract["rules"] if rule["event"] == canonical):
            if contract.get("version") != adapters.VERSION:
                answer = {"deny": f"the hook rules are version {contract.get('version')}, elcap hook {adapters.VERSION}: re-run install.sh"}
                answer = answer if rule["fail"] == "closed" else {}
            else:
                answer = run_rule(rule, hooks, {**event, "event": canonical, "v": adapters.VERSION}, errors, run, env)
            if answer.get("deny"):
                return {"deny": answer["deny"]}
            followups += [answer["followup"]] if answer.get("followup") else []
            contexts += [answer["context"]] if answer.get("context") else []
    return {"followup": followups[0] if followups else "", "context": "\n".join(contexts)}


def guarded(harness: str, native: str) -> bool:
    """Whether a closed rule serves this native event; without a readable contract, every `pre_*` event counts."""
    spec = adapters.manifest(harness)
    try:
        closed = {rule["event"] for rule in adapters.contract(adapters.hooks_dir())["rules"] if rule["fail"] == "closed"}
    except (OSError, ValueError, KeyError, TypeError):
        closed = {event for event in spec["events"] if event.startswith("pre_")}
    return any(native in adapters.natives(spec["events"][event]) for event in closed if event in spec["events"])


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    match args:
        case ["--record", "off"]:
            RuntimePaths.default().hook_record.unlink(missing_ok=True)
            return 0
        case ["--record", target]:
            record_file = RuntimePaths.default().hook_record
            record_file.parent.mkdir(parents=True, exist_ok=True)
            record_file.write_text(f"{Path(target).resolve()}\n", encoding="utf-8")
            return 0
        case [harness, native] if harness in adapters.IDS:
            adapter, errors = adapters.adapter(harness), []
        case _:
            print(USAGE, file=sys.stderr)
            return 0
    result: dict = {}
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        payload = payload if isinstance(payload, dict) else {}
        record(harness, native, payload)
        event = adapter.normalize(native, payload)
        if event is not None:
            heartbeat(Path.home(), event.get("ran_in") or harness, event["events"])
            result = dispatch(event, adapters.hooks_dir(), errors)
            if "session_start" in event["events"] and not result.get("deny"):
                result["context"] = "\n\n".join(part for part in (result.get("context", ""), adapters.questionnaire_context(harness)) if part)
    except Exception as error:  # the harness must get an answer whatever failed here
        result = {"deny": f"elcap hook could not judge this {native} call ({error}); run elcap doctor"} if guarded(harness, native) else {}
        errors.append(f"elcap hook: internal error on {native}: {error}")
    stdout, stderr, code = answer(harness, native, result, errors)
    sys.stdout.write(stdout)
    sys.stderr.write(stderr)
    return code


def answer(harness: str, native: str, result: dict, errors: list[str]) -> tuple[str, str, int]:
    """What the launcher writes for a dispatched answer: the adapter's encoding, and its stderr, else the dispatch errors."""
    stdout, stderr, code = adapters.adapter(harness).encode(native, result)
    return stdout, stderr or "".join(line + "\n" for line in errors), code


def hooks_seen(home: Path) -> dict:
    """The heartbeat, per harness and canonical event the UTC time `elcap hook` last ran for it (`utc_stamp`), else {}
    when it is missing or unreadable."""
    try:
        return read_json_object(RuntimePaths.default(home).hooks_seen)
    except ValueError:
        return {}


def stamped_at(stamp: object) -> float | None:
    """A heartbeat stamp as epoch seconds, else None."""
    when = parse_stamp(stamp) if isinstance(stamp, str) else None
    return when.timestamp() if when else None


def heartbeat(home: Path, harness: str, events: list[str]) -> None:
    """Stamp each event this call serves as seen now, unless all were stamped under FRESH seconds ago; never raises."""
    try:
        seen, now = hooks_seen(home), utc_now()
        stamped = known if isinstance(known := seen.get(harness), dict) else {}
        if all((when := stamped_at(stamped.get(event))) is not None and now.timestamp() - when < FRESH for event in events):
            return
        seen[harness] = {**stamped, **dict.fromkeys(events, utc_stamp(now))}
        atomic_write(RuntimePaths.default(home).hooks_seen, json.dumps(seen, indent=2, sort_keys=True) + "\n")
    except Exception:  # a heartbeat is evidence, never a reason to deny or skip a rule
        return


def seen_since(home: Path, since: float) -> dict[str, list[str]]:
    """Per harness, the canonical events the heartbeat stamped at or after `since` (epoch seconds)."""
    found: dict[str, list[str]] = {}
    for harness, events in hooks_seen(home).items():
        if not isinstance(events, dict):
            continue
        if ran := [event for event, stamp in events.items() if (when := stamped_at(stamp)) is not None and when >= since]:
            found[harness] = ran
    return found


def commands(value: object) -> list[object]:
    """Every `command` value anywhere in a parsed hooks file."""
    if isinstance(value, dict):
        return [found for key, item in value.items() for found in ([item] if key == "command" else commands(item))]
    return [found for item in value for found in commands(item)] if isinstance(value, list) else []


def hooks_registered(root: Path, home: Path) -> dict[str, Path]:
    """Each harness one of whose installed hooks files (`adapters.hook_files`) registers el-capitan's launcher for it,
    and the first such file."""
    found = {}
    for harness in adapters.IDS:
        for path in adapters.hook_files(harness, root, home):
            try:
                registered = any(adapters.ours(command, harness) for command in commands(read_json_object(path)))
            except ValueError:
                continue
            if registered:
                found[harness] = path
                break
    return found


def capture_status(harness: str) -> str:
    """A line naming this harness's `subagent_stop` (what saves a dispatched agent's reply) verified live, unverified
    or a fallback."""
    spec = adapters.manifest(harness)
    event, tested = spec["events"].get("subagent_stop") or {}, spec["tested"]
    if "fallback" in event:
        return f"{harness}: subagent_stop is a fallback ({event['fallback']})"
    if not tested.get("version"):
        return f"{harness}: subagent_stop is unverified (never tested live)"
    return f"{harness}: subagent_stop verified live on {tested['on']} ({tested['version']})"


def capture_note(root: Path, home: Path) -> str:
    """The subagent_stop status of every harness registered under HOME."""
    return (
        "; ".join(capture_status(harness) for harness in hooks_registered(root, home))
        or "no harness registers el-capitan's hooks under HOME (re-run install.sh)"
    )


def silent(harness: str, home: Path) -> str:
    """Why `harness` saved no reply: no hooks registered, a fallback, never ran (and `hooks_silent_until`), or not since."""
    spec = adapters.manifest(harness)
    if harness not in hooks_registered(checkout(), home):
        return f"{harness}: no el-capitan hooks are registered for it under HOME (re-run install.sh)"
    if "fallback" in (spec["events"].get("subagent_stop") or {}):
        return capture_status(harness)
    stamps = hooks_seen(home).get(harness)
    if isinstance(stamps, dict) and "subagent_stop" in stamps:
        return f"{harness}: its subagent_stop has not run since the dispatch"
    until = spec.get("hooks_silent_until")
    return f"{harness}: its subagent_stop has never run" + (f"; {until}" if until else "")


def capture_stalled(since: float, harness: str = "") -> str:
    """Empty when `harness` (the one that dispatched; any harness here when unknown) ran subagent_stop at or after
    `since`, else why that harness did not (`silent`; each registered harness's capture status when unknown)."""
    home = Path.home()
    seen = seen_since(home, since)
    if harness in adapters.IDS:
        return "" if "subagent_stop" in seen.get(harness, []) else silent(harness, home)
    if any("subagent_stop" in events for events in seen.values()):
        return ""
    return capture_note(checkout(), home)


if __name__ == "__main__":
    sys.exit(main())
