"""Commit and push the fixes a PR close applies: the credential scan, and never a force push.

`stage` adds tracked changes and untracked files the scan accepts, `commit` refuses staged text that matches the credential
pattern, `push` never forces. A refusal raises `Stop` with what to fix before a re-run.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

from crew.lib.files import checkout
from crew.lib.git import SLOW_TIMEOUT, conflicted_paths, head_sha, output, output_bytes, run_git, staged_paths

ATTRIBUTION = "Co-Authored-By: Claude <noreply@anthropic.com>"
PUSH_TIMEOUT = 120
MAX_BYTES = 1024 * 1024
ZERO = "0" * 40
HEADER = re.compile(r":\d{6} \d{6} [0-9a-f]+ [0-9a-f]+ [A-Z]\d*")  # a raw diff header: modes, object ids, status
SECRET_NAMES = (
    ".env*",
    "*.env",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*credentials*",
    "*secret*",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    ".npmrc",
    ".netrc",
    "service-account*.json",
)
SECRET_EXEMPT = (".env.example", ".env.sample")
SECRET_PATTERN = checkout() / "hooks" / "lib" / "token-patterns.ere"


class Stop(Exception):
    """A step cannot finish; the message says what to fix before a re-run."""


@dataclass(frozen=True)
class Commit:
    """What `stage`, `commit` and `push` read, and all they read."""

    tree: Path
    branch: str
    remote: str  # the remote a push publishes the branch to
    title: str
    attribution: str  # the commit's trailer line
    rerun: str = "re-run the close"  # what a stop's message asks for once its cause is fixed


def secret_name(path: str) -> bool:
    base = Path(path).name.lower()
    return base not in SECRET_EXEMPT and any(fnmatch.fnmatch(base, pattern) for pattern in SECRET_NAMES)


def untracked(tree: Path) -> list[str]:
    """Untracked files git does not ignore, relative to the worktree."""
    return [path for path in output(tree, ["ls-files", "--others", "--exclude-standard", "-z"]).split("\0") if path]


def untracked_refusals(tree: Path, paths: list[str]) -> list[str]:
    """The untracked files the close refuses to stage: named like a secret, or over 1 MB."""
    found = [f"{path} (looks like a secret)" for path in paths if secret_name(path)]
    return found + [
        f"{path} (larger than 1 MB)" for path in paths if not secret_name(path) and (tree / path).is_file() and (tree / path).stat().st_size > MAX_BYTES
    ]


def blob_size(tree: Path, sha: str) -> int:
    return 0 if sha == ZERO else int(output(tree, ["cat-file", "-s", sha]).strip())


def index_refusals(tree: Path) -> list[str]:
    """Staged files the close refuses: an added one named like a secret, or a blob that is or grew over 1 MB."""
    # bytes, not text: universal newlines would turn a carriage return inside a path into a newline
    raw = output_bytes(tree, ["diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames", "--diff-filter=AM"]).decode("utf-8", errors="surrogateescape")
    fields = raw.split("\0")[:-1]  # -z ends every field with NUL
    pairs, position = [], 0
    while position < len(fields):
        if not HEADER.fullmatch(fields[position]) or position + 1 >= len(fields):
            raise Stop(f"git's staged-file listing was unreadable; first 200 characters: {raw[:200]!r}")
        pairs.append((fields[position].split(), fields[position + 1]))
        position += 2
    found = []
    for header, path in pairs:
        _, _, old, new, status = header
        shown = path.encode("utf-8", "backslashreplace").decode()  # a non-UTF-8 name prints as escapes, so the refusal can be shown
        if status == "A" and secret_name(path):
            found.append(f"{shown} (looks like a secret)")
        elif blob_size(tree, new) > MAX_BYTES and blob_size(tree, old) <= MAX_BYTES:
            found.append(f"{shown} (larger than 1 MB)")
    return found


def leaks(tree: Path) -> list[str]:
    """The staged files whose added lines match the credential pattern."""
    pattern = re.compile(SECRET_PATTERN.read_text(encoding="utf-8").splitlines()[0])
    current, found = "", []
    for line in output(tree, ["diff", "--cached", "-U0", "--no-color"]).splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and pattern.search(line[1:]) and current not in found:
            found.append(current)
    return found


def merging(tree: Path) -> bool:
    """True while a merge waits for its commit."""
    return run_git(tree, ["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], check=False).returncode == 0


def stage(git: Commit) -> str:
    conflicts = conflicted_paths(git.tree)
    if conflicts:
        raise Stop(f"unresolved conflicts in: {', '.join(conflicts)}; resolve them and {git.rerun} (it commits the resolution), or run `git merge --abort`")
    new = untracked(git.tree)
    refused = untracked_refusals(git.tree, new)
    if refused:
        raise Stop(f"untracked files not staged: {', '.join(refused)}; delete them, add them to .gitignore, or commit them yourself, then {git.rerun}")
    output(git.tree, ["add", "--update"])
    if new:
        output(git.tree, ["add", "--", *new])
    refused = index_refusals(git.tree)
    if refused:
        raise Stop(f"staged files refused: {', '.join(refused)}; unstage them (`git restore --staged <file>`), then {git.rerun}")
    return ""


def commit(git: Commit) -> str:
    if staged_paths(git.tree) or merging(git.tree):
        leaked = leaks(git.tree)
        if leaked:
            raise Stop(
                f"staged changes in {', '.join(leaked)} contain a credential-like token or private key; remove it (rotate it if it was real), then {git.rerun}"
            )
        result = run_git(git.tree, ["commit", "--quiet", "-m", git.title, "-m", git.attribution], check=False, timeout=SLOW_TIMEOUT)
        if result.returncode:
            raise Stop(f"git commit failed: {(result.stderr or result.stdout).strip()}")
    return head_sha(git.tree)


def push(git: Commit) -> str:
    result = run_git(git.tree, ["push", "--quiet", "-u", git.remote, f"HEAD:refs/heads/{git.branch}"], check=False, timeout=PUSH_TIMEOUT)
    if result.returncode:
        raise Stop(f"git push failed (never forced): {(result.stderr or result.stdout).strip()}")
    return head_sha(git.tree)
