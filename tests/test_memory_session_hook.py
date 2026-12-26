"""The `memory-session` rule lists a repository's best-record memory units as session context, and nothing when there is none."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "hooks" / "memory-session.sh"
TOOLS = ROOT / "src" / "tools"


def tool(env: dict, script: str, *arguments: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLS / script), *arguments], capture_output=True, text=True, env=env, cwd=cwd, check=False)


def environment(tmp: Path) -> dict:
    bin_dir = tmp / ".agent" / "bin"
    bin_dir.mkdir(parents=True)
    launcher = bin_dir / "elcap"  # the hook runs `elcap mem ...`: drop the command word, run the mem entry point
    launcher.write_text(f'#!/bin/sh\nshift\nexec "{sys.executable}" "{TOOLS / "elcap_mem.py"}" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    return {**os.environ, "HOME": str(tmp), "ELCAP_MEMORY_DIR": str(tmp / "memory"), "ELCAP_JOURNAL_DIR": str(tmp / "journal")}


def run_hook(env: dict, cwd: Path, source: str = "startup") -> str:
    event = json.dumps({"event": "session_start", "cwd": str(cwd), "source": source})
    return subprocess.run(["bash", str(HOOK)], input=event, capture_output=True, text=True, env=env, cwd=cwd, timeout=60, check=False).stdout


def write(env: dict, cwd: Path, title: str) -> str:
    done = tool(
        env,
        "elcap_tool.py",
        "mem-write",
        "--type",
        "procedure",
        "--scope",
        "global",
        "--title",
        title,
        "--body",
        f"{title}.\n",
        "--evidence",
        "x",
        "--no-draft",
        cwd=cwd,
    )
    assert done.returncode == 0, done.stderr
    return next(unit["id"] for unit in json.loads(tool(env, "elcap_mem.py", "list", "--json", cwd=cwd).stdout) if unit["title"] == title)


def test_the_best_record_leads_and_an_empty_store_or_a_compaction_prints_nothing(tmp_path: Path) -> None:
    env = environment(tmp_path)
    assert tool(env, "elcap_mem.py", "init", cwd=tmp_path).returncode == 0
    assert run_hook(env, tmp_path) == "", "an empty store adds no context"
    # `a-` sorts before `b-`, so only the track record can put the second unit first
    write(env, tmp_path, "a-unproven")
    helpful = write(env, tmp_path, "b-proven")
    assert tool(env, "elcap_mem.py", "cite", "--outcome", "helped", helpful, cwd=tmp_path).returncode == 0
    shown = run_hook(env, tmp_path)
    assert shown.startswith("Memory of this repository") and shown.index("b-proven") < shown.index("a-unproven"), shown
    assert run_hook(env, tmp_path, source="compact") == "", "a compaction keeps its context"
