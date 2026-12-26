"""A shell command into the records the shell guard's rules read: shfmt (the venv's pinned `shfmt-py` wheel, when none is on
PATH) parses it into a bash syntax tree, `segments` derives the records, and each string payload (`sh -c`, `eval`, a
shell's stdin) goes through shfmt again. A command shfmt cannot read, no shfmt at all, or a command nesting more than
`nesting.LIMIT` characters deep gives `unparsed`, the reason, and the guard denies it as too complex."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from harness.runtime.guard.nesting import LIMIT, fits
from harness.runtime.guard.segments import Segment, normalise
from lib.runtime import RuntimePaths

SHFMT_TIMEOUT = 30


@dataclass
class Parsed:
    segments: list[Segment] = field(default_factory=list)
    redirs: list[tuple[str, str]] = field(default_factory=list)
    unparsed: str = ""


def shfmt_path(env: Mapping[str, str]) -> str | None:
    """The shfmt on PATH, else the one beside the running interpreter (the venv that holds the `shfmt-py` wheel), else the installed
    venv's; None when none runs."""
    beside = Path(sys.executable).parent / "shfmt"
    installed = RuntimePaths.default(Path(env.get("HOME", ""))).venv / "bin" / "shfmt"
    runs = (str(path) for path in (beside, installed) if path.is_file() and os.access(path, os.X_OK))
    return shutil.which("shfmt", path=env.get("PATH")) or next(runs, None)


def parse(command: str, directory: str, env: Mapping[str, str]) -> Parsed:
    """The segments and output redirections of `command` and of every payload it runs, run from `directory`."""
    shfmt = shfmt_path(env)
    if shfmt is None:
        return Parsed(unparsed="(shfmt is not installed); run install.sh")
    if not fits(command):
        return Parsed(unparsed=f"(it has more than {LIMIT} nesting characters, more than the parser can read); split it into smaller commands")
    done = Parsed()
    texts = [(command, directory)]
    index = 0
    while index < len(texts):  # a payload nests like the command: same limit
        text, where = texts[index]
        index += 1
        tree = tree_of(shfmt, text) if fits(text) else None
        if tree is None:
            return Parsed(unparsed="(shfmt rejected it); fix the syntax or simplify it")
        walked = normalise(tree, text, where, env.get("HOME", ""))
        done.segments += walked.segs
        done.redirs += walked.redirs
        texts += [(payload, payload_dir) for payload_dir, payload in walked.payloads()]
    return done


def tree_of(shfmt: str, text: str) -> dict | None:
    """shfmt's syntax tree of `text`, None when it rejects it."""
    run = subprocess.run([shfmt, "-ln=bash", "--to-json"], input=text.encode("utf-8", "replace"), capture_output=True, timeout=SHFMT_TIMEOUT, check=False)
    try:
        return json.loads(run.stdout) if run.returncode == 0 else None
    except ValueError:  # a tree that is not JSON is as unreadable as a syntax error
        return None
