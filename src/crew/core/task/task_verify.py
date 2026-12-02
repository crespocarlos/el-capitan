"""`crew-verify.py`: run the repository's CI the way CI runs it, and record one exit code per gate.

The mirror runs each base-branch workflow `run:` step under the pinned Node, `CI=true` and the workflow
env (`task_verify_sources`).
Prints `<name> exit=<N>` lines and a JSON result (`schema_version: 1`); `--background`/`--wait <json>`
detach. Exit codes: 0 pass, 1 failed gate, 2 or 3 NOT VERIFIED, 4 still running, 5 fast gates passed (not a full pass).
`--tier fast` runs only the gates the base `AGENTS.md` declares `tier fast:` (`gates.fast.json`); any other run writes `gates.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from crew.core.task.spec_meta import lenient_meta, runnable
from crew.core.task.task_verify_env import (
    EXIT_NOT_VERIFIED,
    FAST_FILE,
    RESULT_FILE,
    cache_get,
    cache_key,
    cache_put,
    gate_line,
    is_partial,
    kinds,
    log_of,
    node_env,
    not_ci,
    partial_exit,
    partial_line,
    run_argv,
    tree_key,
    write_failed,
    write_result,
)
from crew.core.task.task_verify_scope import scope_gates
from crew.core.task.task_verify_sources import resolve, slug, unique
from crew.lib.cli import EXIT_INVALID, ToolError, ran
from crew.lib.files import atomic_write, utc_iso
from crew.lib.git import GitError, base_ref, head_sha, toplevel

RUNNER_DEFAULTS = {"CI": "true", "GITHUB_ACTIONS": "true"}
Verdict = Literal["pass", "failed", "not_verified", "running", "fast_pass", "error"]
VERDICTS: dict[int, Verdict] = {0: "pass", 1: "failed", 2: "not_verified", 3: "not_verified", 4: "running", 5: "fast_pass"}  # by exit code
NO_PID_GRACE = 30  # seconds a payload may go without a recorded pid before --wait calls the run failed
EXIT_STILL_RUNNING = 4
EXIT_FAST_ONLY = 5  # every gate of a `tier fast` run passed; the build tier has not run
SANDBOX_DENIAL = "Operation not permitted"
NO_GATES = "verify: NOT VERIFIED: no gates declared (CI workflow, AGENTS.md gates block, .agent/gates.json, the spec's tests). This is not a pass."


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@dataclass
class Verified:
    """A verify run: its verdict, exit code, and the `<name> exit=<N>` and `NOT VERIFIED` lines it printed."""

    verdict: Verdict
    exit: int
    lines: list[str]
    result_path: str = ""


def task_verify(repo: str, task_dir: str = "", only: str = "", tier: str = "", action: Literal["start", "wait"] = "start", wait_timeout: int = 30) -> Verified:
    """Start or boundedly poll task-owned CI, writing `gates.fast.json` for a declared fast tier.

    Args:
        repo: the checkout to verify
        task_dir: the task whose result file the run writes
        only: comma-separated gate names to run
        tier: `fast` runs only the fast gates; `build` or empty runs every gate
        action: start a task-owned background run, or wait on its result
        wait_timeout: positive seconds to wait for `wait` before returning `running`
    """
    if not Path(repo).is_dir():
        raise ToolError("not_a_repo", f"no checkout at {repo}", "repo", "pass the worktree's path", 2)
    if wait_timeout <= 0:
        raise ToolError("usage", "wait_timeout must be positive", "wait_timeout", "pass a bounded number of seconds", 2)
    out = Path(task_dir) / (FAST_FILE if tier == "fast" else RESULT_FILE) if task_dir else None
    if action == "wait":
        if out is None:
            raise ToolError("usage", "wait needs a task_dir with its result file", "task_dir", exit=2)
        argv = ["--wait", str(out), "--wait-timeout", str(wait_timeout)]
    else:
        argv = [
            "--repo",
            repo,
            *(["--task-dir", task_dir] if task_dir else []),
            *(["--only", only] if only else []),
            *(["--tier", tier] if tier else []),
            *(["--background"] if action == "start" else []),
        ]
        if action == "start" and out is not None:
            current = read(out)
            if current.get("state") in {"starting", "running"} and alive(current.get("pid")):
                return Verified("running", EXIT_STILL_RUNNING, [f"running out={out}"], str(out))
    done = ran(lambda: main(argv), "verify", refuse=False)
    if action == "start" and done.exit == 0:
        return Verified("running", EXIT_STILL_RUNNING, done.lines, str(out) if out else "")
    return Verified(VERDICTS.get(done.exit, "error"), done.exit, done.lines, str(out) if out else "")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="crew-verify.py",
        description=__doc__.split("\n\n")[0],
        epilog="crew-verify.py report-check REPORT.md [--gates JSON] checks a builder report against a run (its own --help).",
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="the tree to verify (default: cwd)")
    parser.add_argument(
        "--task-dir",
        type=lambda value: Path(value) if value else None,
        default=None,
        help="writes <task-dir>/gates.json (gates.fast.json for --tier fast); the report check follows gates.fast.json when it exists, else gates.json",
    )
    parser.add_argument("--out", type=Path, default=None, help="the JSON result file")
    parser.add_argument("--base", default=None, help="the ref whose declaration is read (default: origin's default)")
    parser.add_argument("--only", default="", help="comma-separated gate names to run")
    parser.add_argument("--tier", choices=("fast", "build"), default="", help="fast: only the gates declared `tier fast:` (ignored when none is declared)")
    parser.add_argument("--timeout", type=int, default=1800, help="seconds per gate")
    parser.add_argument("--no-cache", action="store_true", help="re-run even a cached pass")
    parser.add_argument("--strict", action="store_true", help="exit 2 (not 3) for a partial run or only prose checks")
    parser.add_argument("--list", action="store_true", help="print the gates and their source; run nothing")
    parser.add_argument("--background", action="store_true", help="run detached; poll with --wait")
    parser.add_argument("--wait", type=Path, default=None, metavar="JSON", help="wait for a background run")
    parser.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)  # the --background child
    parser.add_argument(
        "--wait-timeout",
        type=int,
        default=None,
        metavar="SECONDS",
        help="with --wait: give up after this long, exit 4 (default: no limit while the run's pid is alive)",
    )
    return parser.parse_args(argv)


def task_of(args: argparse.Namespace) -> Path | None:
    return args.task_dir or (Path(os.environ["CREW_TASK_DIR"]) if os.environ.get("CREW_TASK_DIR") else None)


def out_path(args: argparse.Namespace, tiers: dict[str, str]) -> Path | None:
    """`--out`, else the task's `gates.fast.json` for a fast run that a declared tier (`tiers`) applies to, else its `gates.json`."""
    directory = task_of(args)
    if args.out or not directory:
        return args.out
    return directory / (FAST_FILE if args.tier == "fast" and tiers else RESULT_FILE)


def spec_gates(task_dir: Path | None) -> list[dict]:
    """The task's SPEC.md `tests` commands as gates named by layer (`unit`, `unit-2`), or none without a readable spec."""
    try:
        meta = lenient_meta((task_dir / "SPEC.md").read_text(encoding="utf-8")) if task_dir else None
    except OSError:
        return []
    layers = meta.tests.items() if meta else []
    named = [(layer, command) for layer, commands in layers for command in commands if runnable(command)]
    return unique([{"name": slug(layer), "job": "", "command": command, "cwd": "", "env": {}} for layer, command in named])


def run_command(gate: dict, root: Path, env: dict, timeout: int, log: Path) -> tuple[int, float]:
    shell = ["bash", "-e", "-o", "pipefail", "-c"] if shutil.which("bash") else ["sh", "-e", "-c"]
    return run_argv([*shell, gate["command"]], root / gate["cwd"], env, timeout, log)


def run_gate(gate: dict, root: Path, tree: str, node: dict, path: str, args: argparse.Namespace, log_dir: Path) -> dict:
    """One gate's record; a cached pass is reused unless `--no-cache`."""
    mirrored = {**RUNNER_DEFAULTS, **gate["env"]}
    key = cache_key(tree, gate["command"], mirrored, node["used"])
    record = {"name": gate["name"], "command": gate["command"], "env": mirrored, "node_version": node["used"], "exit": 0, "duration_s": 0.0, "cached": False}
    hit = None if args.no_cache else cache_get(root, key)
    if hit and hit.get("exit") == 0:
        return {**record, "duration_s": hit.get("duration_s", 0.0), "cached": True}
    code, seconds = run_command(gate, root, {**os.environ, "PATH": path, **mirrored}, args.timeout, log_dir / f"{gate['name']}.log")
    if code == 0:
        cache_put(root, key, {"exit": 0, "duration_s": seconds})
    return {**record, "exit": code, "duration_s": seconds}


def load(args: argparse.Namespace) -> tuple[Path, str, dict]:
    """`(root, base, declared)` from the base ref; raises GitError when the repository or its base cannot be read."""
    root = toplevel(args.repo)
    base = args.base or base_ref(root)
    return root, base, resolve(root, None if base == "HEAD~1" else base, spec_gates(task_of(args)))


def declaration(args: argparse.Namespace) -> tuple[Path, str, dict] | None:
    """`(root, base, declared)` with the notes and source printed, or None when nothing is declared.

    `declared["tier"]` is `fast` or `build` when a tier is declared (else ''), and for a fast run the build gates
    are in `declared["not_run"]`, not in `declared["gates"]`."""
    try:
        root, base, declared = load(args)
    except GitError as error:
        print(f"verify: {error}", file=sys.stderr)
        return None
    wanted = {n for n in args.only.split(",") if n}
    declared["gates"] = [g for g in declared["gates"] if not wanted or g["name"] in wanted]
    declared["tier"] = (args.tier or "build") if declared["tiers"] else ""
    declared["not_run"] = [{"name": g["name"], "tier": g["tier"]} for g in declared["gates"] if g["tier"] != "fast"] if declared["tier"] == "fast" else []
    if declared["tier"] == "fast":
        declared["gates"] = [g for g in declared["gates"] if g["tier"] == "fast"]
    declared["gates"], declared["scoped_out"], unresolvable = scope_gates(declared["gates"], declared["projects"], root, base)
    declared["skipped"] = [*declared["skipped"], *(f"{g['name']}: unresolvable: {g['reason']}" for g in unresolvable)]
    print("\n".join([*declared["notes"], f"source: {declared['source']}", *note_lines(declared)]))
    return root, base, declared


def new_payload(base: str, declared: dict, node: dict, tree: str, state: str, head: str) -> dict:
    """The result JSON before any gate ran; every key after `schema_version` is additive."""
    fast = declared["tier"] == "fast"
    payload = {
        "schema_version": 1,
        "state": state,
        "verified": bool(declared["gates"]) and not is_partial(declared["skipped"]) and not fast,
        "source": declared["source"],
        "base": base,
        "notes": declared["notes"],
        "skipped": declared["skipped"],
        "node": node,
        "tree": tree,
        "head_sha": head,
        "content_tree_digest": tree,
        "ci_unreadable": declared["ci_unreadable"],
        "prose_checks": declared["prose_checks"],
        "partial": is_partial(declared["skipped"]),
        "pid": os.getpid(),
        "started": utc_iso(),
        "gates": [],
    }
    if declared["tier"]:
        payload["tier"] = declared["tier"]
    if fast:
        payload["not_run"] = declared["not_run"]
    if declared["scoped_out"]:
        payload["scoped_out"] = declared["scoped_out"]
    return payload


def run_summary(result: dict, code: int) -> list[str]:
    """The closing lines of a finished run: scoped-out gates, a sandbox denial, the tier and the gates it did not run, a fast pass said not to be full."""
    scoped = ", ".join(f"{g['name']} ({g['reason']})" for g in result.get("scoped_out", []))
    lines = [f"scoped out: {scoped}"] if scoped else []
    if result.get("sandbox_denied"):
        names = ", ".join(result["sandbox_denied"])
        lines.append(f"verify: {names} failed with `{SANDBOX_DENIAL}`: it may be a sandbox denial, so rerun with full permissions")
    if not result.get("tier"):
        return lines
    skipped = ", ".join(f"{g['name']} ({g['tier']})" for g in result.get("not_run", []))
    lines.append(f"tier: {result['tier']}" + (f"; not run: {skipped}" if skipped else ""))
    if code == EXIT_FAST_ONLY:
        lines.append("verify: FAST ONLY: the fast gates passed; the build tier has not run, so this is not a full pass")
    return lines


def print_summary(result: dict, code: int) -> None:
    for line in run_summary(result, code):
        print(line)


def unverified(args: argparse.Namespace, root: Path, base: str, declared: dict, out: Path | None) -> int:
    """No runnable gate: surface the prose checks (never run), say so loudly, never report a pass."""
    node, _ = node_env(declared["pin"])
    print_prose(declared)
    partial = is_partial(declared["skipped"])
    if partial:
        print(partial_line(declared["skipped"]))
    else:
        print(nothing_ran_line(declared))
    explained = declared["prose_checks"] or partial or declared["scoped_out"] or declared["not_run"]
    code = EXIT_INVALID if args.strict or not explained else EXIT_NOT_VERIFIED
    payload = {**new_payload(base, declared, node, tree_key(root), "done", head_sha(root)), "verdict_exit": code}
    write_result(out, payload)
    print_summary(payload, code)
    return code


def nothing_ran_line(result: dict) -> str:
    """Why a run with no gate to execute is not a pass: everything scoped out, no gate of the tier matching `--only`, or nothing declared."""
    if result.get("scoped_out"):
        return "verify: NOT VERIFIED: every gate was scoped out; nothing ran"
    if result.get("not_run"):
        return f"verify: NOT VERIFIED: no gate in tier {result['tier']} matches --only"
    return NO_GATES


def print_prose(declared: dict) -> None:
    """The repository's prose checks, never run: alone with no gate, or beside the spec tests that stand in."""
    for item in declared["prose_checks"]:
        print(f"repo-declared check, run this: {item['command']}  [from {item['from']}]")


def run_all(args: argparse.Namespace, root: Path, base: str, declared: dict, out: Path | None) -> int:
    node, path = node_env(declared["pin"])
    print("no Node pin found, using PATH" if node["source"] == "none" else f"node: required {node['required']} ({node['source']}), using {node['used']}")
    tree = tree_key(root)
    payload = new_payload(base, declared, node, tree, "running", head_sha(root))
    log_dir = out.parent / "verify-logs" if out else root / ".agent" / "verify-logs"
    for gate in declared["gates"]:
        payload["gates"].append(run_gate(gate, root, tree, node, path, args, log_dir))
        write_result(out, payload)
        print(gate_line(payload["gates"][-1]), flush=True)
    print_prose(declared)
    code = partial_exit(declared["skipped"], all(g["exit"] == 0 for g in payload["gates"]), args.strict)
    if code == 0 and declared["tier"] == "fast":
        code = EXIT_FAST_ONLY
    denied = [g["name"] for g in payload["gates"] if g["exit"] != 0 and SANDBOX_DENIAL in read_text(log_dir / f"{g['name']}.log")]
    if denied:
        payload["sandbox_denied"] = denied
    payload.update({"state": "done", "verdict_exit": code})
    write_result(out, payload)
    print_summary(payload, code)
    return code


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.wait:
        return wait(args.wait, args.wait_timeout)
    if args.background and args.list:
        print("verify: --background cannot be used with --list (a list run never writes a result to wait on)", file=sys.stderr)
        return 2
    if args.background:
        try:
            wants_tiers = args.tier == "fast" and not args.out and task_of(args)
            return background(argv, out_path(args, load(args)[2]["tiers"] if wants_tiers else {}))
        except GitError as error:
            print(f"verify: {error}", file=sys.stderr)
            return 2
    if args.detached:
        sys.stdin.buffer.read(1)  # parent signals after it durably records this pid; do not wait for pipe EOF
    try:
        return execute(args)
    except Exception as error:  # a run that dies must leave `failed`, never a file --wait would wait on
        fail_all(args, f"{type(error).__name__}: {error}")
        raise


def failed_targets(args: argparse.Namespace) -> list[Path]:
    """The files a run that dies must overwrite: `--out`, else the task's `gates.json` and, for a fast run, `gates.fast.json`."""
    if args.out:
        return [args.out]
    directory = task_of(args)
    if not directory:
        return []
    return [directory / RESULT_FILE, *([directory / FAST_FILE] if args.tier == "fast" else [])]


def fail_all(args: argparse.Namespace, reason: str) -> None:
    for target in failed_targets(args):
        write_failed(target, reason)


def execute(args: argparse.Namespace) -> int:
    """`--list` prints the gates; otherwise the mirror runs them, writing the result file the declaration picks."""
    found = declaration(args)
    if found is None:
        fail_all(args, "the repository or its base ref could not be resolved")
        return 2
    out = out_path(args, found[2]["tiers"])
    if not found[2]["tiers"] and out is not None and out.name == RESULT_FILE:
        (out.parent / FAST_FILE).unlink(missing_ok=True)
    if args.list:
        print("\n".join(f"{g['name']}: {g['command'].splitlines()[0]}" for g in found[2]["gates"]))
        return 0
    return run_all(args, *found, out) if found[2]["gates"] else unverified(args, *found, out)


def now() -> str:
    return utc_iso()


def print_lines(result: dict) -> None:
    for gate in result["gates"]:
        print(gate_line(gate))


def read(path: Path) -> dict:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def background(argv: list[str], out: Path | None) -> int:
    if out is None:
        print("verify: --background needs --out or --task-dir", file=sys.stderr)
        return 2
    launched = now()
    out.parent.mkdir(parents=True, exist_ok=True)
    starting = {"schema_version": 1, "state": "starting", "started": launched, "gates": []}
    atomic_write(out, json.dumps(starting) + "\n")
    rest = [a for a in argv if a != "--background"]
    gate, release = os.pipe()  # the child consumes one byte after this pid write lands
    with log_of(out).open("w", encoding="utf-8") as handle:
        child = subprocess.Popen(
            [sys.executable, "-m", "crew.tools.crew_verify", *rest, "--out", str(out), "--detached"],
            stdin=gate,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    os.close(gate)
    atomic_write(out, json.dumps({**starting, "pid": child.pid}) + "\n")
    os.write(release, b"1")
    os.close(release)
    print(f"started pid={child.pid} out={out} (wait: crew-verify.py --wait {out})")
    return 0


def alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def answer(result: dict, path: Path) -> int | None:
    """The exit code a finished (`done` or `failed`) result gives, or None while it is not finished."""
    if result.get("state") == "failed":
        print(f"verify: NOT VERIFIED: the run failed: {result.get('reason')} (log: {log_of(path)})", file=sys.stderr)
        return 2
    if result.get("state") != "done":
        return None
    if result.get("partial") and result["gates"]:
        print(partial_line(result["skipped"]))
    print_lines(result)
    verified = result.get("verified", True)
    if not verified and not result["gates"]:
        print(nothing_ran_line(result))
    code = (0 if all(g["exit"] == 0 for g in result["gates"]) else 1) if verified else int(result.get("verdict_exit", 3))
    print_summary(result, code)
    return code


def wait(path: Path, wait_timeout: int | None) -> int:
    """Block until the run at `path` finishes, its child dies, or `wait_timeout` seconds pass (exit 4)."""
    started = time.monotonic()
    while wait_timeout is None or time.monotonic() - started < wait_timeout:
        result = read(path)
        code = answer(result, path)
        if code is not None:
            return code
        pid = result.get("pid")
        gone = not alive(pid) if pid is not None else time.monotonic() - started > NO_PID_GRACE
        if gone:
            code = answer(read(path), path)
            if code is not None:
                return code
            what = f"pid {pid} exited" if pid is not None else "no running verify is recorded"
            print(f"verify: NOT VERIFIED: the run failed: {what} without a result (log: {log_of(path)})", file=sys.stderr)
            return 2
        time.sleep(float(os.environ.get("CREW_VERIFY_POLL_SECONDS") or 1))  # how often --wait reads the result
    print(f"verify: {path} still running after {wait_timeout}s; do not hand off (log: {log_of(path)})", file=sys.stderr)
    return EXIT_STILL_RUNNING


def note_lines(declared: dict) -> list[str]:
    """The lines printed before any gate runs: the verdict of a partial mirror, the workflow files, what was skipped."""
    gates = declared["gates"]
    files = sorted({g["workflow"] for g in gates if g.get("workflow")})
    setup, other, uses = kinds(declared["skipped"])
    lines = [partial_line(declared["skipped"])] if other and gates else []
    lines += [f"workflows: {', '.join(files)}"] if files else []
    if setup or other:
        lines.append(f"skipped: {len(setup) + len(other)} steps ({'; '.join(setup + other)})")
    if uses:
        lines.append(f"not mirrored: {len(uses)} uses: steps")
    if not_ci(declared["skipped"]):
        lines.append(f"not CI: {'; '.join(not_ci(declared['skipped']))}")
    return lines
