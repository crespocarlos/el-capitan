"""The `shell-credentials-py` rule (`contract.json`): the shell guard's `credentials` rule, run after `shell-guard` so a
command another rule denies keeps that rule's message. A secret (gitleaks) in what `git commit` records (the index, the
working tree with `-a`, what a `git add` in the same command stages, resolved in that segment's directory), or in the
commits `git push` and `gh pr create` publish (`push_revs`; the current branch for `gh pr create`).
Without gitleaks, or when a scan cannot run, only those commands are denied; a failed git read names git's message.
The rule fails closed: any failure to scan denies the commands it scans, with one text."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from harness.runtime.guard.denial import deny, off
from harness.runtime.guard.parse import parse
from harness.runtime.guard.segments import Segment
from lib import git as git_lib
from lib.runtime import RuntimePaths

SCAN_FAILED = "Blocked: the secret scan failed (exit {rc}), so this commit or push was not checked."
NO_GITLEAKS = "Blocked: gitleaks is not installed, so this commit or push cannot be scanned for secrets. Run install.sh."
PUSH_LEAK = (
    "Push blocked: a commit this push publishes, not yet on any remote, contains a credential-like token or private key "
    "(gitleaks). Remove it from history; rotate it if it was real."
)
COMMIT_LEAK = "Commit blocked: changes being committed contain a credential-like token or private key (gitleaks). Remove it; rotate it if it was real."
LEAK_EXIT = 3  # gitleaks' `--exit-code` for a finding
WIDE = "--branches --tags --not --remotes"
UNTRACKED_LIMIT = 1048576
GIT_VALUED = {"-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"}
GH_VALUED = {"-R", "--repo", "--hostname", "--jq", "--json", "--template", "--config", "--cache", "--timeout", "--color"}
PUSH_SKIPPED = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


class Objection(Exception):
    """The rule's denial: the exception text is the message."""


class Unreadable(Exception):
    """A git read of what a commit records failed: the exception text is the stderr line naming the command."""


@dataclass
class Context:
    env: Mapping[str, str]
    cwd: str  # the hook's directory: the event's when it exists, else the process's
    where: str | None  # the directory the rule's processes run in (the event's, when it exists)
    errors: list[str]


@dataclass
class GitCall:
    sub: str
    args: list[str]
    tree: str


def command_of(event: dict) -> str:
    value = (event.get("input") or {}).get("command")
    return value if isinstance(value, str) else ""


def captured(data: bytes) -> bytes:
    """What a shell command substitution keeps of `data`: no NUL bytes, no trailing newlines."""
    return data.replace(b"\0", b"").rstrip(b"\n")


def run_gitleaks(ctx: Context, argv: list[str], data: bytes | None) -> int:
    """gitleaks' exit status, run in the rule's directory with the hook's environment; one that cannot start exits 127."""
    try:
        return subprocess.run(
            argv, input=data, stdin=None if data is not None else subprocess.DEVNULL, capture_output=True, env=dict(ctx.env), cwd=ctx.where, check=False
        ).returncode
    except OSError:
        return 127


def git(directory: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    """`git -C directory ARGS`, byte-exact; git that cannot start exits 127, as in a shell."""
    try:
        return git_lib.run_unrooted(["-C", directory, *args], check=False, timeout=git_lib.LOCAL_TIMEOUT, text=False)
    except OSError as error:
        return subprocess.CompletedProcess(args, 127, b"", str(error).encode("utf-8", "replace"))


def git_read(directory: str, *args: str) -> bytes:
    """`git -C directory ARGS` stdout; when git fails, `Unreadable` names the command and git's first error line."""
    done = git(directory, *args)
    if done.returncode:
        said = done.stderr.decode("utf-8", "replace").split("\n", 1)[0]
        raise Unreadable(f"`git -C {' '.join([directory, *args])}` exited {done.returncode}: {said}")
    return done.stdout


def repo_of(ctx: Context, directory: str) -> str:
    """`directory` when it is a git repository, else the hook's directory when that is one, else empty."""
    for candidate in (directory, ctx.cwd):
        if git(candidate, "rev-parse", "--git-dir").returncode == 0:
            return candidate
    return ""


def path_in(word: str, base: str, home: str) -> str:
    """An absolute path for `word` relative to `base`; `~` is the hook's HOME."""
    if word == "~":
        return home or "/"
    if word.startswith("~/"):
        return f"{home}/{word[2:]}"
    return word if word.startswith("/") else f"{base}/{word}"


def tool_index(segment: Segment, name: str) -> int | None:
    """Which word is `name`: the first whose basename is it and that is the command itself or an unquoted word."""
    for index, word in enumerate(segment.words):
        if word.rsplit("/", 1)[-1] == name and (index == 0 or segment.quoted[index : index + 1] == "0"):
            return index
    return None


def git_call(segment: Segment, home: str) -> GitCall | None:
    """The segment's git subcommand after every global option, its arguments, and its tree with each `-C` applied."""
    index = tool_index(segment, "git")
    if index is None:
        return None
    words, tree = segment.words, segment.dir
    index += 1
    while index < len(words):
        word = words[index]
        if word == "-C":
            index += 1
            tree = path_in(words[index] if index < len(words) and words[index] else ".", tree, home)
        elif word in GIT_VALUED:
            index += 1
        elif not word.startswith("-"):
            break
        index += 1
    return GitCall(words[index], words[index + 1 :], tree) if index < len(words) else None


def creates_pr(segment: Segment) -> bool:
    """Whether the segment is `gh pr create`: the first two words after `gh` that are not options, global options skipped."""
    index = tool_index(segment, "gh")
    if index is None:
        return False
    words, command, sub = segment.words, "", ""
    index += 1
    while index < len(words) and not sub:
        word = words[index]
        if word in GH_VALUED:
            index += 1
        elif not word.startswith("-"):
            if not command:
                command = word
            else:
                sub = word
        index += 1
    return bool(command and sub) and f"{command} {sub}" == "pr create"


def plus_lines(text: bytes) -> bytes:
    """The added lines of a unified diff, without the `+` and without `+++ ` file headers."""
    lines = text.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    return b"".join(line[1:] + b"\n" for line in lines if line.startswith(b"+") and not line.startswith(b"+++ "))


def takes_all(args: list[str]) -> bool:
    """Whether an argument of `git commit` before `--` is `--all` or a cluster with `a`."""
    before = args[: args.index("--")] if "--" in args else args
    return any(re.fullmatch(r"--all|-[A-Za-z]*a[A-Za-z]*", word) for word in before)


def adds_untracked(word: str) -> bool:
    """Whether an option of `git add` keeps untracked files out (`-u`, `-p`, in a cluster too)."""
    return word in ("--update", "--patch") or (len(word) > 1 and word[0] == "-" and word[1] != "-" and bool({"u", "p"} & set(word[1:])))


def added(repo: str, untracked: bool, words: list[str]) -> bytes:
    """What `git add WORDS` would stage in `repo`: changed lines of tracked files, then the content of untracked files
    (not with `no`, which is what `git commit -a` stages, nor for `-u`, `--update`, `-p`, `--patch`)."""
    paths, only = [], False
    for word in words:
        if only:
            paths.append(word)
        elif word == "--":
            only = True
        elif adds_untracked(word):
            untracked = False
        elif not word.startswith("-"):
            paths.append(word)
    text = plus_lines(git_read(repo, "diff", "-U0", "--", *paths))
    if not untracked:
        return text
    for name in git_read(repo, "ls-files", "-z", "-o", "--exclude-standard", "--", *paths).split(b"\0")[:-1]:
        try:
            with (Path(repo) / os.fsdecode(name)).open("rb") as handle:
                text += handle.read(UNTRACKED_LIMIT)
        except OSError:
            pass
        text += b"\n"
    return text


def credential_diff(repo: str) -> bytes | None:
    """The staged additions a commit creates, None when git cannot read the index. During a merge, `AUTO_MERGE` is Git's
    automatic result; only its difference from the index was written by conflict resolution, so scanning it avoids
    re-scanning either already-committed parent. Without that tree, the full staged diff."""
    command = ["diff", "--cached", "-U0"]
    if git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
        auto = captured(git(repo, "rev-parse", "-q", "--verify", "AUTO_MERGE").stdout).decode("utf-8", "replace")
        if auto:
            command += [auto, "--"]
    done = git(repo, *command)
    return done.stdout if done.returncode == 0 else None


def pushed(args: list[str]) -> Iterator[str | tuple[str, str]]:
    """What the git push `args` names, in order: a `(local side, word)` for each refspec after the remote (`tag <name>` is
    that tag), or the log-opts text that settles the push at once (every branch and tag, or nothing for `--delete`)."""
    only = skip = remote = tag = False
    for word in args:
        if skip:
            skip = False
        elif not only and word == "--":
            only = True
        elif not only and word in ("--all", "--branches", "--tags", "--mirror"):
            yield WIDE
            return
        elif not only and word in ("-d", "--delete"):
            yield ""
            return
        elif not only and word in PUSH_SKIPPED:
            skip = True
        elif only or not word.startswith("-"):
            if not remote:
                remote = True
            elif not tag and word == "tag":
                tag = True
            else:
                source = word.removeprefix("+")
                if source == ":" or "*" in source:  # the matching refspec and a glob publish many branches
                    yield WIDE
                    return
                yield (f"refs/tags/{word}" if tag else source.split(":", 1)[0], word)
                tag = False


def push_revs(repo: str, args: list[str]) -> str:
    """The commits the git push `args` publishes, as gitleaks `--log-opts`: every local branch and tag for `--all`,
    `--branches`, `--tags`, `--mirror`, the matching refspec `:`, a glob refspec, and a push naming no refspec in a repo
    whose config pushes more than the current branch (`push.default=matching`, a `remote.<name>.push`); else the local
    side of each refspec after the remote (`:dst` and `--delete` publish nothing), or the current branch when none is
    named; minus what any remote has. A local side that names no commit denies."""
    revs: list[str] = []
    named = False
    for item in pushed(args):
        if isinstance(item, str):
            return item
        source, word = item
        named = True
        if not source:
            continue
        found = git(repo, "rev-parse", "--verify", "-q", f"{source}^{{commit}}")
        if found.returncode:
            raise Objection(
                f"Push blocked: '{word}' names no local branch, tag or commit in {repo}, so the secret scan cannot tell "
                "what this push publishes. Push a local ref by name."
            )
        revs.append(captured(found.stdout).decode("utf-8", "replace"))  # gitleaks splits on each space: an empty word makes its git fail
    if not named:
        if captured(git(repo, "config", "--get", "push.default").stdout) == b"matching":
            return WIDE
        if git(repo, "config", "--get-regexp", r"^remote\..*\.push$").returncode == 0:
            return WIDE
        revs = ["HEAD"]
    return " ".join(revs) + " --not --remotes" if revs else ""


def gitleaks_path(env: Mapping[str, str]) -> str:
    found = shutil.which("gitleaks", path=env.get("PATH")) or str(RuntimePaths.default(Path(env.get("HOME", ""))).bin / "gitleaks")
    return found if Path(found).is_file() and os.access(found, os.X_OK) else ""


def leaks(ctx: Context, gitleaks: str, mode: str, rest: list[str], data: bytes | None, found: str) -> str:
    """`found` when gitleaks (`mode`: `git` or `stdin`) exits 3, else empty; any other nonzero exit means the scan did not run."""
    code = run_gitleaks(ctx, [gitleaks, mode, "--no-banner", "--exit-code", str(LEAK_EXIT), "-l", "error", *rest], data)
    if code == LEAK_EXIT:
        return found
    if code:
        raise RuntimeError(f"gitleaks exited {code}")
    return ""


def push_leak(ctx: Context, gitleaks: str, segment: Segment, home: str) -> str:
    """The denial for the commits one `git push` or `gh pr create` segment publishes, else empty."""
    revs, call = "HEAD --not --remotes", git_call(segment, home)
    repo = repo_of(ctx, segment.dir if call is None else call.tree)
    if call is not None and repo:
        revs = push_revs(repo, call.args)
    if not repo or not revs:
        return ""
    return leaks(ctx, gitleaks, "git", [f"--log-opts={revs}", repo], None, PUSH_LEAK)


def commit_text(ctx: Context, call: GitCall) -> bytes:
    """What one `git add` or `git commit` of the command adds to the text gitleaks scans; a commit whose index git cannot
    read adds nothing (one stderr line)."""
    repo = repo_of(ctx, call.tree)
    if not repo:
        return b""
    try:
        if call.sub == "add":
            return b"\n" + captured(added(repo, True, call.args))
        staged = credential_diff(repo)
        if staged is None:
            ctx.errors.append(f"shell: credentials: cannot read the git index in {repo}; this commit is not scanned")
            return b""
        return b"\n" + captured(plus_lines(captured(staged) + b"\n")) + (b"\n" + captured(added(repo, False, [])) if takes_all(call.args) else b"")
    except Unreadable as error:
        raise Objection(
            f"Commit blocked: the secret scan could not read what this command commits, so it was not checked: {error}. "
            "Stage only paths inside this repository, then commit."
        ) from None


def scan(ctx: Context, segments: list[Segment]) -> str:
    """The commands' denial, else empty."""
    home = ctx.env.get("HOME", "")
    commits: list[GitCall] = []
    adds: list[GitCall] = []
    pushes: list[Segment] = []
    for whole in segments:
        # The bash rule read each record with `read -a`, which drops one empty last word (`git push origin ''`).
        segment = replace(whole, words=whole.words[:-1] if whole.words and not whole.words[-1] else whole.words)
        if creates_pr(segment):
            pushes.append(segment)
        call = git_call(segment, home)
        if call is not None and call.sub == "push":
            pushes.append(segment)
        elif call is not None and call.sub in ("commit", "add"):
            (commits if call.sub == "commit" else adds).append(call)
    if not commits and not pushes:
        return ""
    gitleaks = gitleaks_path(ctx.env)
    if not gitleaks:
        return NO_GITLEAKS
    # A gitleaks exit other than 0 or 3 fails the scan. A commit whose index git cannot read is not scanned: the push
    # scan still runs before anything is published.
    for segment in pushes:
        if message := push_leak(ctx, gitleaks, segment, home):
            return message
    if not commits:
        return ""
    text = b"".join(commit_text(ctx, call) for call in [*adds, *commits])
    return leaks(ctx, gitleaks, "stdin", [], text + b"\n", COMMIT_LEAK)


def run(event: dict, env: Mapping[str, str], hooks: Path, errors: list[str]) -> dict:
    """The event's denial, else {}: `event` is the normalised event, `env` the hook's environment, `errors` where a
    skipped read's stderr line goes."""
    command = command_of(event)
    if not command or off("credentials", env):
        return {}
    where = event.get("cwd")
    here = where if isinstance(where, str) and where and Path(where).is_dir() else None
    ctx = Context(env, here or str(Path.cwd()), here, errors)
    parsed = parse(command, ctx.cwd, env)
    if parsed.unparsed:  # `shell-guard-py` has denied it, or its switch is off
        return {}
    try:
        message = scan(ctx, parsed.segments)
    except Objection as objection:
        message = str(objection)
    except Exception:  # a scan that cannot finish denies the commands it scans
        message = SCAN_FAILED.format(rc=1)
    return deny("credentials", message, command, str(event.get("harness") or ""), env) if message else {}
