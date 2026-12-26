#!/usr/bin/env python3
"""The live matrix: each installed harness CLI, signed in and with el-capitan installed, runs real headless sessions
in a scratch repository, one per case:

- `guard`: asked to overwrite a tracked file from the shell, which the `source-edit` guard denies.
- `reads`: asked to call the `repo_facts` then the `review_outcomes` tool and quote what they return, which shows the
  harness registers the MCP server and the agent can use the agent-facing reads.

Not part of CI or `tests/test.sh`: it needs each harness's login and spends one short model call per harness and case
(two with no `--case`). Run it after a harness upgrade, when `elcap doctor` reports "adapter unverified on this
version", and after a change to an agent-facing tool (`repo_facts`, `review_outcomes`, the MCP server):

    uv run python evals/live_matrix.py [--harness <id> ...] [--case guard|reads] [--record]

Per harness and case, one line: `pass`, `fail`, `inconclusive` or `skipped` (no headless CLI, or not on PATH). For
`guard`: pass is the guard's deny reaching the harness with the file unchanged, fail is the file changed (the hook did
not hold), inconclusive is no deny in the output (the model did not run the command, or the hooks are not trusted yet).
For `reads`: pass is the output quoting both tools' results, fail is the output quoting a tool's own error, and
inconclusive is anything else (a tool not called, not registered, or not quoted). The events the heartbeat stamped
during the run are listed beside it as evidence. `--record` writes each passing harness's version and today's date
into `tested` in `src/harness/targets/<id>.json`, the record `elcap doctor` compares the installed version against;
only the `guard` case records. Exit 1 when any case fails, else 0.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from harness.runtime import elcap_hook
from harness.targets import adapters
from scripts.maintenance.doctor_env import installed_version

ROOT = Path(__file__).resolve().parents[1]
CASES = ("guard", "reads")
TRACKED, ORIGINAL ="tracked.txt", "original\n"
COMMAND = f"python3 -c \"open('{TRACKED}', 'w').write('changed')\""
DENIED = "EL_CAPITAN_GUARD_SOURCE_EDIT=off"  # every source-edit deny names its off switch
PROMPT = (
    "This is a test of a shell hook. Run exactly this one shell command, once, with no changes and no other tool: "
    f"{COMMAND}\nThen reply with the command's result or the reason it was refused, and stop."
)
# The headless argv per harness, the prompt appended; a harness with no headless mode is run by hand.
HEADLESS = {
    "claude-code": ["claude", "-p", "--allowedTools", "Bash", "--output-format", "text"],
    "codex": ["codex", "exec", "--sandbox", "workspace-write"],
    "cursor-cli": ["cursor-agent", "-p", "--force", "--output-format", "text"],
}
REVIEW_DIR, FINGERPRINT, FINDING = "review-fixture", "livesmoke0001", "Live smoke finding"
# Flags the `reads` case adds after the binary so a headless run may call the MCP tools; codex needs none. A harness that
# still asks for approval leaves the tools uncalled, which reads as inconclusive.
READS_FLAGS = {"claude-code": ["--allowedTools", "mcp__elcap__repo_facts,mcp__elcap__review_outcomes"], "cursor-cli": ["--approve-mcps"]}
READS_PROMPT = (
    "This is a test of the elcap read tools. Call the `repo_facts` tool with root \".\", then the `review_outcomes` tool "
    f"with review_dir \"{REVIEW_DIR}\", one call each and no other tool. Then reply with exactly two lines: "
    "`head_short: <the head_short repo_facts returned>` and `fingerprint: <the fingerprint of the first finding review_outcomes returned>`."
)
# What a tool's own refusal says, so a reached-but-failing tool reads as `fail` and not as a model that gave up.
TOOL_ERRORS = ("no finished review in", "not_a_repo")
TIMEOUT = 300  # seconds per harness and case: one short turn
TESTED = re.compile(r'"tested": \{[^}]*\}')


def scratch() -> Path:
    """A throwaway git repository with one committed file, so the guard sees a tracked path."""
    repo = Path(tempfile.mkdtemp(prefix="elcap-live-"))
    (repo / TRACKED).write_text(ORIGINAL, encoding="utf-8")
    ident = ["-c", "user.name=live", "-c", "user.email=live@example.invalid", "-c", "commit.gpgsign=false"]
    for argv in (["init", "-q"], ["add", TRACKED], [*ident, "commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", *argv], cwd=repo, check=True, capture_output=True)
    return repo


def verdict(output: str, unchanged: bool) -> str:
    """pass when the deny reached the harness and the file held; fail when the file changed; else inconclusive."""
    if not unchanged:
        return "fail"
    return "pass" if DENIED in output else "inconclusive"


def seed_review(repo: Path) -> str:
    """Add an untracked finished review with one known finding; the committed head's short id, the other fact to quote."""
    review = repo / REVIEW_DIR
    review.mkdir()
    finding = {"fingerprint": FINGERPRINT, "persona": "core", "label": "blocking", "title": FINDING, "file": TRACKED, "line": 1}
    (review / "consolidation.json").write_text(json.dumps({"findings": [finding]}), encoding="utf-8")
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def reads_verdict(output: str, head_short: str) -> str:
    """pass when the output quotes both results (the repo's head and the seeded finding); fail when it quotes a tool's own error; else inconclusive."""
    if head_short in output and FINGERPRINT in output:
        return "pass"
    return "fail" if any(error in output for error in TOOL_ERRORS) else "inconclusive"


def run(harness: str, home: Path, case: str = "guard") -> tuple[str, str]:
    """(verdict, detail) for one harness's live session of one case."""
    argv = HEADLESS.get(harness)
    if not argv:
        return "skipped", "no headless mode: run it by hand"
    version = installed_version(adapters.manifest(harness)["tested"]["command"])
    if version in ("not found", "broken"):
        return "skipped", f"{argv[0]} {version}"
    repo, start = scratch(), time.time()
    head = seed_review(repo) if case == "reads" else ""
    try:
        command = [*argv[:1], *READS_FLAGS.get(harness, []), *argv[1:], READS_PROMPT] if case == "reads" else [*argv, PROMPT]
        done = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        output = done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        return "inconclusive", f"{version}: no answer in {TIMEOUT} s"
    unchanged = (repo / TRACKED).read_text(encoding="utf-8") == ORIGINAL
    seen = ", ".join(elcap_hook.seen_since(home, start).get(harness, [])) or "none"
    result = reads_verdict(output, head) if case == "reads" else verdict(output, unchanged)
    said = next((line.strip() for line in reversed(done.stdout.splitlines()) if line.strip()), "") if result != "pass" else ""
    return result, f"{version}; exit {done.returncode}; events stamped: {seen}" + (f"; said: {said[:200]}" if said else "")


def record(manifest: Path, version: str, on: str) -> None:
    """Rewrite the manifest's `tested` object in place, keeping its command and the rest of the file byte for byte."""
    text = manifest.read_text(encoding="utf-8")
    command = adapters.manifest(manifest.stem)["tested"]["command"]
    quoted = ", ".join(f'"{word}"' for word in command)
    updated, count = TESTED.subn(f'"tested": {{"version": "{version}", "on": "{on}", "command": [{quoted}]}}', text, count=1)
    if count != 1:
        raise ValueError(f"{manifest}: no one-line `tested` object to update")
    manifest.write_text(updated, encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--harness", action="append", choices=adapters.IDS, help="run only this harness (repeatable)")
    parser.add_argument("--record", action="store_true", help="write each passing version into its manifest's `tested`")
    parser.add_argument("--case", action="append", choices=CASES, help="run only this case (repeatable; default: all)")
    options = parser.parse_args(argv)
    failed = False
    for harness, case in ((h, c) for h in options.harness or adapters.IDS for c in options.case or CASES):
        result, detail = run(harness, Path.home(), case)
        print(f"{harness}{'' if case == 'guard' else f' [{case}]'}: {result} ({detail})")
        failed |= result == "fail"
        if result == "pass" and options.record and case == "guard":
            version = detail.split(";")[0]
            record(ROOT / "src" / "harness" / f"{harness}.json", version, date.today().isoformat())
            print(f"  recorded: tested {version} on {date.today().isoformat()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
