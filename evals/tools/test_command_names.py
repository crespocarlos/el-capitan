#!/usr/bin/env python3
"""The installed command surface: `--help` and machine-readable output.

- every command's `--help` succeeds; one in-process loop asks every Python entry point, so no interpreter starts per
  command;
- every command with a `json_smoke` prints valid JSON with nothing human before it;
- a bound that clips a list prints a marker naming the cut.
Catalog fields and command names are `crew-lint` rules (`invalid-tool-catalog`, `command-name`).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from cli_runner import run as cli

# One test runs every command: more than the suite's 60 s per test on a loaded runner.
pytestmark = pytest.mark.timeout(300)
ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "src" / "crew"
SAMPLE_DIFF = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,3 @@\n one\n-two\n+two\n+three\n"


def check(name: str, condition: bool, detail: object = "") -> None:
    assert condition, f"{name}: {detail}"


def commands() -> list[dict]:
    return json.loads((TOOLS / "tools.json").read_text())["tools"]


def command(entry: dict, *arguments: str, env: dict | None = None, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    """A Python command runs in this process; a shell one in bash."""
    path = TOOLS / entry["dir"] / entry["name"]
    if path.suffix == ".py":
        return cli(path, *arguments, env=env, cwd=cwd)
    return subprocess.run(["bash", str(path), *arguments], capture_output=True, text=True, env={**os.environ, **(env or {})}, cwd=cwd, timeout=120)


def help_cases() -> None:
    for entry in commands():
        result = command(entry, "--help")
        check(f"{entry['name']}: --help succeeds", result.returncode == 0, (result.returncode, result.stderr[-300:]))


def is_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except json.JSONDecodeError:
        return False


def write_unit(store: Path, name: str) -> None:
    unit = store / "global" / f"user_demo-{name}.md"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(f"---\nid: user-demo-{name}\ntype: user\nscope: global\ntitle: demo-{name}\npaths: []\nkeywords: []\nstatus: active\n"
                    f"created: 2026-01-01\nmodified: 2026-01-01\nevidence: []\nuses: 0\nhelped: 0\nmisled: 0\n---\nA demo preference for {name}.\n",
                    encoding="utf-8")


def output_cases(tmp: Path) -> None:
    """JSON on stdout for each `json_smoke`; a bound marked when it cuts."""
    diff = tmp / "sample.diff"
    diff.write_text(SAMPLE_DIFF, encoding="utf-8")
    memory = {"CREW_MEMORY_DIR": str(tmp / "memory"), "CREW_TASK_DIR": None}
    by_name = {entry["name"]: entry for entry in commands()}
    initialized = command(by_name["crew-mem.py"], "init", env=memory)
    check("crew-mem.py init prepares a scratch store", initialized.returncode == 0, initialized.stderr[-300:])
    for entry in commands():
        name = entry["name"]
        if "json_smoke" in entry:
            arguments = [item.replace("@tmpdir", str(tmp)).replace("@diff", str(diff)) for item in entry.get("json_smoke", [])]
            result = command(entry, *arguments, env=memory, cwd=ROOT)
            check(f"{name}: stdout is valid JSON with nothing human before it",
                  is_json(result.stdout) and not result.stdout.lstrip().startswith(("pass:", "FAIL", "usage:")),
                  f"exit {result.returncode}; stdout starts {result.stdout[:160]!r}")
    for name in ("alpha", "beta", "gamma"):
        write_unit(tmp / "memory", name)
    listed = command(by_name["crew-mem.py"], "list", "--json", "--limit", "1", env=memory).stdout
    payload = json.loads(listed) if is_json(listed) else None
    check("crew-mem.py: --limit wraps a clipped list in an envelope naming the bound",
          isinstance(payload, dict) and payload.get("truncated") is True and payload.get("total") == 3 and "--limit" in payload.get("hint", ""), listed)


def test_help_and_machine_readable_output(tmp: Path) -> None:
    help_cases()
    output_cases(tmp)
