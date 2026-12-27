"""The doctor's environment checks: the interpreter and the lock, the required tools, the harness versions, the hooks
that never ran, the phone alerts, the review `architecture` setting."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from core.review.review_vocabulary import architecture_lines
from harness.runtime import elcap_hook
from harness.runtime.channels import channel
from harness.runtime.config import shown
from harness.targets import adapters
from lib.files import read_json_object
from lib.git import GitError, run_git, run_unrooted
from lib.github import gh
from lib.runtime import RuntimePaths
from scripts.maintenance.doctor_checks import RERUN, ROOT, Line

REQUIRED = ("gh", "git", "uv")  # what install.sh's preflight requires
DOTTED = re.compile(r"\d+(?:\.\d+)+")  # a version number


def version(argv: list[str]) -> str | None:
    """The version number `argv` prints ("present" when it prints none), or None when absent or failing."""
    if not shutil.which(argv[0]):
        return None
    try:
        if argv[0] == "git":
            done = run_unrooted(argv[1:], check=False, timeout=10)
        elif argv[0] == "gh":
            done = gh(*argv[1:], cwd=None, timeout=10)
        else:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError, GitError):
        return None
    number = DOTTED.search(done.stdout or done.stderr or "")
    return (number.group(0) if number else "present") if done.returncode == 0 else None


def check_environment(home: Path, root: Path = ROOT) -> list[Line]:
    """The interpreter the tools run on; uv.lock against pyproject.toml, ~/.agent/venv against the lock (synced as install
    does), and the revision the venv was built from (the install manifest) against the checkout's HEAD."""
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(RuntimePaths.default(home).venv)}
    checks = (
        (["lock", "--check"], "uv.lock is stale against pyproject.toml (uv lock)"),
        (["sync", "--frozen", "--no-dev", "--managed-python", "--no-editable", "--check"], f"~/.agent/venv differs from uv.lock{RERUN}"),
    )
    stale = [
        text
        for argv, text in checks
        if shutil.which("uv") is None or subprocess.run(["uv", *argv, "--offline", "--quiet", "--project", str(root)], env=env, capture_output=True).returncode
    ]
    try:
        installed = str((read_json_object(RuntimePaths.default(home).install_manifest).get("venv") or {}).get("revision") or "")
    except ValueError:
        installed = ""
    head = run_git(root, ["rev-parse", "HEAD"], check=False).stdout.strip()
    behind = installed[:12] != head[:12]
    revision = f"installed {installed[:12] or 'unknown'}, checkout HEAD {head[:12] or 'unknown'}" + (RERUN if behind else "")
    python = f"python {'.'.join(map(str, sys.version_info[:3]))} ({sys.executable})"
    level = "FAIL" if stale else "WARN" if behind else "ok"
    return [Line(level, "python", f"{python}; " + ("; ".join(stale) or "venv matches uv.lock") + f"; {revision}")]


def check_tools(sign_in: bool = True) -> list[Line]:
    """gh, git and uv (required); gitleaks (the credentials rule's scanner: without it commits and pushes are
    denied); shfmt (the hooks' parser, the venv's): without it the shell guards cannot judge a command; gh sign-in."""
    found = {name: version([name, "--version"]) for name in REQUIRED}
    missing = [name for name in REQUIRED if not found[name]]
    listed = ", ".join(f"{name} {found[name] or 'MISSING'}" for name in REQUIRED)
    fix = f"; install {', '.join(missing)} (install.sh's preflight lists what it needs)" if missing else ""
    lines = [Line("FAIL" if missing else "ok", "tools", listed + fix)]
    shfmt = version([shutil.which("shfmt") or str(RuntimePaths.default().venv / "bin" / "shfmt"), "--version"])
    lines.append(Line("ok", "tools", f"shfmt {shfmt}") if shfmt else Line("FAIL", "tools", f"shfmt absent: the shell guards cannot parse commands{RERUN}"))
    gitleaks = version([shutil.which("gitleaks") or str(RuntimePaths.default().bin / "gitleaks"), "version"])
    absent = f"gitleaks absent: the shell guard denies every commit and push{RERUN}"
    lines.append(Line("ok", "tools", f"gitleaks {gitleaks}") if gitleaks else Line("FAIL", "tools", absent))
    if found["gh"] and sign_in:
        try:
            signed_in = gh("auth", "status", cwd=None, timeout=20).returncode == 0
        except (OSError, subprocess.SubprocessError):
            signed_in = False
        lines.append(Line("ok", "gh", "signed in") if signed_in else Line("FAIL", "gh", "not signed in: run gh auth login"))
    return lines


def installed_version(argv: list[str]) -> str:
    """What a harness CLI reports: its dotted version, `present` when it prints none, `broken` when it exits non-zero
    or hangs, `not found` when it is not on PATH."""
    if not shutil.which(argv[0]):
        return "not found"
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "broken"
    if done.returncode != 0:
        return "broken"
    number = DOTTED.search(done.stdout or done.stderr or "")
    return number.group(0) if number else "present"


def check_harnesses() -> list[Line]:
    """One row per harness: the version installed here beside the one el-capitan was last tested on live (`tested` in
    its manifest); a note when both are dotted versions and differ: the adapter is unverified there, and only a
    maintainer's live run changes that."""
    lines = []
    for harness in adapters.IDS:
        try:
            spec = adapters.manifest(harness)
        except ValueError as error:
            lines.append(Line("FAIL", "harness", str(error)))
            continue
        tested, installed = spec["tested"]["version"], installed_version(spec["tested"]["command"])
        if not tested:
            lines.append(Line("ok", "harness", f"{spec['name']}: installed {installed}, tested never (no live run recorded)"))
            continue
        text = f"{spec['name']}: installed {installed}, tested {tested} on {spec['tested']['on']}"
        if DOTTED.fullmatch(installed) and installed != tested:
            live = f"uv run python evals/live_matrix.py --harness {harness} --record"
            text += f"; adapter unverified on this version (a maintainer's `{live}` updates `tested` in src/harness/targets/{harness}.json)"
            lines.append(Line("note", "harness", text))
        else:
            lines.append(Line("ok", "harness", text))
    return lines


def check_hooks_ran(home: Path, root: Path = ROOT) -> list[Line]:
    """Per registered harness: whether any hook, and whether `subagent_stop`, ran since install (`RuntimePaths.hooks_seen`).
    No hook at all is a WARN where the harness's CLI is on PATH (install registers every harness, used or not); a silent
    `subagent_stop` is a note, since it runs only once a subagent ends."""
    manifest = RuntimePaths.default(home).install_manifest
    seen = elcap_hook.seen_since(home, manifest.stat().st_mtime if manifest.is_file() else 0.0)
    lines = []
    for harness, path in elcap_hook.hooks_registered(root, home).items():
        ran = seen.get(harness, [])
        # A hook that ran proves the harness runs them, so the manifest's cause for silent hooks applies only when none did.
        spec = adapters.manifest(harness)
        cause = "" if ran else spec.get("hooks_silent_until")
        command = spec["tested"]["command"][0]
        used = shutil.which(command) is not None
        why = f"; cause: {cause}" if cause else ""
        if ran:
            lines.append(Line("ok", "hooks", f"{harness}: hooks ran since install ({', '.join(sorted(ran))})"))
        else:
            beat = shown(RuntimePaths.default(home).hooks_seen, home)
            text = f"{harness}: hooks registered in {shown(path, home)} never ran since install ({beat}){why}"
            act = "" if cause else "; start a session in it, then run elcap doctor again"
            lines.append(Line("WARN", "hooks", text + act) if used else Line("note", "hooks", f"{text}; `{command}` is not on PATH"))
        status = elcap_hook.capture_status(harness)
        if "subagent_stop" in ran:
            lines.append(Line("ok", "hooks", f"{status}; ran since install"))
        else:
            lines.append(Line("note", "hooks", f"{status}; never ran since install, so no dispatched reply was saved yet"))
    return lines


def check_alerts(home: Path, alerts: dict) -> list[Line]:
    """Phone alerts, when `alerts` of ~/.agent/config.json turns them on, per channel: a WARN when it is not ready to
    send or its last alert failed (nothing else reports it), else whose sessions alert there."""
    log = RuntimePaths.default(home).state / "alerts.log"
    logged = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    lines = []
    for name, where in alerts["to"].items() if alerts["from"] else ():
        last = next((line for line in reversed(logged) if f" {name} " in line), "")
        try:
            channel(name).check(where)
        except ValueError as error:
            lines.append(Line("WARN", "alerts", f"{name}: no phone alert can be sent: {error}"))
            continue
        if f" {name} failed: " in last:
            lines.append(Line("WARN", "alerts", f"{name}: the last phone alert was not sent: {last}"))
        elif f" {name} sent, but " in last:
            lines.append(Line("WARN", "alerts", f"{name}: the last phone alert was sent with a problem: {last}"))
        else:
            lines.append(Line("ok", "alerts", f"{name}: phone alerts are on for {', '.join(alerts['from'])}"))
    return lines


def check_architecture(home: Path, repo: Path | None) -> list[Line]:
    """A WARN for an invalid `architecture` setting (the repository's AGENTS.md line, ~/.agent/config.json), naming
    what review selection falls back to."""
    invalid = architecture_lines(repo, home)[1]
    return [Line("WARN", "review", f"{invalid}; fix or remove the setting")] if invalid else []
