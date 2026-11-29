"""Git and GitHub helpers: one runner, and one answer per question.

`run_git` builds every git argv, so callers get one error shape. Local reads use git alone; remote
questions (default branch, tip, fetch, behind count) ask gh first and git second. A helper that cannot
answer raises `GitError`; only the documented booleans return False, on git's own negative exit.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from crew.lib.errors import ToolError

NETWORK_TIMEOUT = 20
LOCAL_TIMEOUT = 30  # any other git call: past it the call fails naming the command, never hangs the tool
SLOW_TIMEOUT = 600  # a checkout, a fetch, or a command that runs the repository's hooks
# The one owner/repo parser: https, ssh:// (port allowed), git:// and scp-like `user@host:` or `host:` (an ssh
# alias) forms, exactly two path segments, so a lookalike `x/owner/repo` path is refused, not read as `owner/repo`.
REMOTE_SLUG = re.compile(r"^(?:(?:https?|ssh|git)://[^/\s]+/|(?:[^/@:\s]+@)?[^:/@\s]+:)(?P<slug>[^/\s]+/[^/\s]+?)(?:\.git)?/?$")
# The last path segment of any remote, local paths and file:// included: the memory scope key.
REMOTE_TAIL = re.compile(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$")


class GitError(RuntimeError):
    """git could not answer; the payload is git's own stderr or its exit status."""


class GitTimeout(GitError, ToolError, subprocess.TimeoutExpired):
    """A git command past its timeout: a `git` ToolError naming it, still the GitError and SubprocessError callers catch; only `str()`."""


def _env() -> dict[str, str]:
    """A child environment that cannot block on a credential prompt and parses in one locale."""
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


def run_git(root: Path, arguments: list[str], check: bool = True, timeout: float = LOCAL_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run git in the checkout `root`."""
    return run_unrooted(["-C", str(root), *arguments], check, timeout)


def run_unrooted(arguments: list[str], check: bool = True, timeout: float = LOCAL_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run git outside any checkout, for a question no repository answers (`git --version`); GitTimeout past `timeout`."""
    try:
        return subprocess.run(["git", *arguments], text=True, capture_output=True, check=check, env=_env(), timeout=timeout)
    except subprocess.TimeoutExpired as error:
        late = f"git {' '.join(arguments)} did not finish in {timeout:g} s"
        raise GitTimeout("git", late, "git", "report it; a person reruns it in a terminal to see what it awaits (a hook, a lock, an editor)") from error


def gh(*arguments: str, cwd: Path | None, timeout: float = NETWORK_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run gh with both streams captured, so a caller surfaces its own error text; `cwd` is required: the checkout
    a read without `--repo` resolves against, or None when the call names its repository."""
    return subprocess.run(["gh", *arguments], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=timeout, cwd=cwd)


def answered(root: Path, arguments: list[str], ok: tuple[int, ...] = (0,), timeout: float = LOCAL_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """git's result when it exits with a code in `ok`, else GitError carrying git's own stderr; GitTimeout passes through."""
    try:
        result = run_git(root, arguments, check=False, timeout=timeout)
    except OSError as error:
        raise GitError(f"git unavailable: {error}") from error
    if result.returncode not in ok:
        raise GitError(result.stderr.strip() or f"git {' '.join(arguments)} exit {result.returncode}")
    return result


def output(root: Path, arguments: list[str], timeout: float = LOCAL_TIMEOUT) -> str:
    """Stdout of a git command that must succeed, or GitError (`answered`)."""
    return answered(root, arguments, timeout=timeout).stdout


def rev_parse(root: Path, ref: str) -> str:
    """The object `ref` names; raises when it does not resolve."""
    return output(root, ["rev-parse", ref]).strip()


def toplevel(root: Path) -> Path:
    """The repository root, following worktrees and symlinks to a real directory."""
    return Path(output(root, ["rev-parse", "--show-toplevel"]).strip()).resolve()


def current_branch(root: Path) -> str:
    """The checked-out branch name; a detached HEAD raises rather than answering ""."""
    name = output(root, ["branch", "--show-current"]).strip()
    if not name:
        raise GitError("HEAD is detached; there is no current branch")
    return name


def remotes(root: Path) -> list[str]:
    """Every configured remote name; empty inside a repository that has none."""
    return output(root, ["remote"]).split()


def remote_url(root: Path, name: str = "origin") -> str | None:
    """The URL of remote `name`, or None only when that remote is not configured.

    `git remote get-url` answers exit 2 for an unconfigured remote and 128 outside a repository,
    which is the distinction that keeps "no such remote" from hiding "not a checkout at all".
    """
    result = answered(root, ["remote", "get-url", name], ok=(0, 2))
    return result.stdout.strip() if result.returncode == 0 else None


def slug_from_url(url: str | None) -> str | None:
    """`owner/repo` of a remote URL, case kept, or None when the URL names no such path."""
    found = REMOTE_SLUG.match((url or "").strip())
    return found.group("slug") if found else None


def repo_name_from_url(url: str | None) -> str | None:
    """The repository's bare name: the slug's second half, else the remote's last path segment."""
    slug = slug_from_url(url)
    if slug:
        return slug.split("/")[1]
    found = REMOTE_TAIL.search((url or "").strip())
    return found.group(2) if found else None


def dirty_files(root: Path) -> list[str]:
    """Every path git reports as changed, including untracked files."""
    return [line for line in output(root, ["status", "--porcelain"]).splitlines() if line]


def conflicted_paths(root: Path) -> list[str]:
    """Conflicted paths, or GitError when git cannot answer.

    A failed `git diff` (broken index, missing repo, held lock) is not "no conflicts": reporting
    clean would let a caller adopt conflict markers as a resolution.
    """
    return [line for line in output(root, ["diff", "--name-only", "--diff-filter=U"]).splitlines() if line.strip()]


def staged_paths(root: Path) -> list[str]:
    """Paths staged against HEAD; before the first commit that is the whole index."""
    return [line for line in output(root, ["diff", "--cached", "--name-only"]).splitlines() if line]


def unstaged_paths(root: Path, paths: list[str] | None = None) -> list[str]:
    """Paths with working-tree edits, optionally narrowed to `paths`.

    Answers the question `crew commit`'s fast path asks: are the files I just checked still edited
    after staging? A restaged file keeps the same staged name set, so names alone prove nothing.
    """
    return [line for line in output(root, ["diff", "--name-only", "--", *(paths or [])]).splitlines() if line]


def status(root: Path) -> dict:
    """One `status --porcelain=v2 --branch` read: branch (None when detached), head, upstream, and the paths
    staged, edited in the tree (`changed`), both (`staged_dirty`), untracked, and all of them (`dirty`)."""
    heads, paths = {}, {"staged": [], "changed": [], "staged_dirty": [], "untracked": []}
    entries = iter(output(root, ["status", "--porcelain=v2", "--branch", "-z"]).split("\0"))
    for entry in entries:
        kind, _, rest = entry.partition(" ")
        if kind in ("1", "2", "u"):
            fields = rest.split(" ", {"1": 7, "2": 8, "u": 9}[kind])
            (x, y), path = fields[0], fields[-1]
            for name, hit in (("staged", x != "."), ("changed", y != "."), ("staged_dirty", "." not in (x, y))):
                paths[name] += [path] if hit else []
            if kind == "2":
                next(entries, None)  # the rename's original path
        elif kind in ("#", "?"):
            key, _, value = rest.partition(" ") if kind == "#" else ("untracked", "", rest)
            heads[key] = value if value not in ("(detached)", "(initial)") else None
            paths["untracked"] += [rest] if kind == "?" else []
    dirty = sorted({path for found in paths.values() for path in found})
    return {"branch": heads.get("branch.head"), "head": heads.get("branch.oid"), "upstream": heads.get("branch.upstream"), **paths, "dirty": dirty}


def remote_urls(root: Path) -> dict[str, str]:
    """Every remote's fetch URL, `insteadOf` applied, in one read."""
    lines = [line.split() for line in output(root, ["remote", "-v"]).splitlines()]
    return {name: url for name, url, *kind in lines if kind == ["(fetch)"]}


def diff(root: Path, base: str, mode: str = "", files: list[str] | None = None) -> str:
    """`git diff [mode] <base> -- files`: the base against the working tree (mode `--stat`, `--name-only`, ...)."""
    return output(root, ["diff", *([mode] if mode else []), base, "--", *(files or [])])


def blob_at(root: Path, ref_and_path: str) -> str:
    """The content at `<ref>:<path>`, or `:<path>` for the index; raises when there is none."""
    return output(root, ["show", ref_and_path])


def tree_sizes(root: Path, ref: str, paths: list[str]) -> dict[str, int]:
    """Byte size of every blob under `paths` at `ref` (`ls-tree -r -l -z`, so no path is quoted); raises when `ref`
    does not resolve."""
    sizes: dict[str, int] = {}
    for record in output(root, ["ls-tree", "-r", "-l", "-z", ref, "--", *paths]).split("\0"):
        meta, _, path = record.partition("\t")
        fields = meta.split()
        if len(fields) == 4 and fields[1] == "blob" and fields[3].isdigit():
            sizes[path] = int(fields[3])
    return sizes


def commit_time(root: Path, ref: str = "HEAD") -> int:
    """`ref`'s committer date as a Unix timestamp, for comparing a build against its source."""
    text = output(root, ["log", "-1", "--format=%ct", ref]).strip()
    if not text.isdigit():
        raise GitError(f"no commit time for {ref}")
    return int(text)


def head_sha(root: Path, short: bool = False) -> str:
    """HEAD's commit id, abbreviated to git's own short form when asked."""
    return output(root, ["rev-parse", "--short", "HEAD"] if short else ["rev-parse", "HEAD"]).strip()


def is_ancestor(root: Path, older: str, newer: str) -> bool:
    """True when `older` is an ancestor of `newer`; any other git failure raises."""
    return answered(root, ["merge-base", "--is-ancestor", older, newer], ok=(0, 1)).returncode == 0


def merge_base(root: Path, base: str, ref: str = "HEAD") -> str:
    """The best common ancestor of `base` and `ref` (`git merge-base`); raises when there is none."""
    found = output(root, ["merge-base", base, ref]).strip()
    if not found:
        raise GitError(f"no merge base between {base} and {ref}")
    return found


def fork_point(root: Path, base: str, ref: str = "HEAD") -> str:
    """Where `ref` left `base`; the fork-point form first, then a plain merge base, else raise."""
    for arguments in (["merge-base", "--fork-point", base, ref], ["merge-base", base, ref]):
        result = run_git(root, arguments, check=False)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise GitError(f"no fork point between {base} and {ref}")


def base_ref(root: Path) -> str:
    """The ref a branch's diff starts from, from local refs only (each remote's `HEAD` symref, never the network):
    a fork's `upstream` default, then `origin`'s, then `HEAD~1` for a checkout with no remote."""
    for remote in ("upstream", "origin"):
        if remote_url(root, remote) is None:
            continue
        for name in [*filter(None, [symref_default(root, remote)]), "main", "master"]:
            candidate = f"{remote}/{name}"
            found = run_git(root, ["rev-parse", "--verify", "--quiet", candidate], check=False)
            if found.returncode == 0:
                return candidate
    return "HEAD~1"


# Remote questions: a remote's default branch, its tip, a fetch, and how far behind HEAD is. Each tries
# `gh` first (it carries the authentication) and falls back to git; when both fail the error names both,
# because a blocked api.github.com and an absent SSH key look the same from here.


def gh_answer(arguments: list[str]) -> tuple[str, str]:
    """(stdout, error) for one gh call; error carries gh's own text so a caller can name both."""
    try:
        result = gh(*arguments, cwd=None)
    except (OSError, subprocess.SubprocessError) as error:
        return "", f"gh unavailable: {error}"
    if result.returncode:
        return "", (result.stderr.strip() or result.stdout.strip() or f"gh exit {result.returncode}")
    return result.stdout.strip(), ""


def repo_slug(root: Path, remote: str = "origin") -> str:
    """The `owner/repo` a remote points at, which is the path segment `gh api` takes."""
    url = remote_url(root, remote)
    if not url:
        raise GitError(f"no '{remote}' remote is configured")
    slug = slug_from_url(url)
    if not slug:
        raise GitError(f"cannot derive owner/repo from {url!r}")
    return slug


def symref_default(root: Path, remote: str) -> str | None:
    """The default branch from the remote's local `HEAD` symref alone: no request leaves the machine."""
    local = run_git(root, ["symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD"], check=False)
    return local.stdout.strip().removeprefix(f"{remote}/") if local.returncode == 0 and local.stdout.strip() else None


def local_default_branch(root: Path, remote: str) -> tuple[str, str]:
    """(branch, error) from git alone: the local symref, then `ls-remote --symref`, then remote show."""
    try:
        if found := symref_default(root, remote):
            return found, ""
        lsremote = run_git(root, ["ls-remote", "--symref", remote, "HEAD"], check=False, timeout=NETWORK_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        return "", f"git unavailable: {error}"
    for line in lsremote.stdout.splitlines():
        match = re.match(r"^ref:\s+refs/heads/(\S+)\s+HEAD$", line.strip())
        if match:
            return match.group(1), ""
    shown = run_git(root, ["remote", "show", remote], check=False, timeout=NETWORK_TIMEOUT)
    for line in shown.stdout.splitlines():
        label, _, value = line.strip().partition(": ")
        if label == "HEAD branch" and value not in {"", "(unknown)", "(not queried)"}:
            return value, ""
    return "", (lsremote.stderr.strip() or shown.stderr.strip() or "git named no remote HEAD")


def default_branch(root: Path, remote: str = "origin") -> str:
    """A remote's default branch, gh first and git as the fallback.

    gh goes first because it carries the authentication and answers where git has no credential;
    git answers with the local symref, then `ls-remote --symref`, then `remote show`. Both failures
    are named, because either one alone misleads.
    """
    gh_error = ""
    try:
        answer, gh_error = gh_answer(["api", f"repos/{repo_slug(root, remote)}", "--jq", ".default_branch"])
    except GitError as error:
        answer, gh_error = "", str(error)
    if answer:
        return answer
    fallback, git_error = local_default_branch(root, remote)
    if fallback:
        return fallback
    raise GitError(f"default branch of '{remote}' unknown; gh: {gh_error}; git: {git_error}")


def remote_tip(root: Path, remote: str, ref: str) -> str:
    """The commit `remote/ref` points at: `gh api` first, `git ls-remote` as the fallback."""
    gh_error = ""
    try:
        answer, gh_error = gh_answer(["api", f"repos/{repo_slug(root, remote)}/git/ref/heads/{ref}", "--jq", ".object.sha"])
    except GitError as error:
        answer, gh_error = "", str(error)
    if answer:
        return answer
    try:
        listing = run_git(root, ["ls-remote", remote, f"refs/heads/{ref}"], check=False, timeout=NETWORK_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        listing = None
        git_error = f"git unavailable: {error}"
    else:
        git_error = listing.stderr.strip()
    if listing is not None and listing.returncode == 0:
        for line in listing.stdout.splitlines():
            sha, _, name = line.partition("\t")
            if name.strip() == f"refs/heads/{ref}" and sha.strip():
                return sha.strip()
        git_error = f"{remote} has no branch {ref}"
    raise GitError(f"cannot read {remote}/{ref}; gh: {gh_error}; git: {git_error}")


def fetch_remote(root: Path, remote: str = "origin", ref: str = "") -> str:
    """Make `<remote>/<ref>` current and return the tip gh reported, when it reported one.

    gh answers the tip first; when the local tracking ref already holds it there is nothing to
    transfer and no transport runs. Objects only ever arrive over git, so a real update is a
    `git fetch`, and its failure names gh's error beside its own.
    """
    tip, gh_error = "", ""
    if ref:
        try:
            tip = remote_tip(root, remote, ref)
        except GitError as error:
            gh_error = str(error)
        if tip:
            try:
                if rev_parse(root, f"refs/remotes/{remote}/{ref}") == tip:
                    return tip
            except GitError:
                pass
    arguments = ["fetch", remote, *([ref] if ref else [])]
    result = run_git(root, arguments, check=False, timeout=NETWORK_TIMEOUT)
    if result.returncode:
        detail = result.stderr.strip() or f"git exit {result.returncode}"
        label = f"{remote} {ref}".strip()
        raise GitError(f"cannot fetch {label}; git: {detail}" + (f"; gh: {gh_error}" if gh_error else ""))
    return tip


def behind_count(root: Path, remote: str, branch: str) -> int:
    """Commits `remote/branch` has that HEAD does not, gh first and git as the fallback.

    gh's compare endpoint answers straight from the server, so it needs no objects locally; the head
    side is HEAD's own SHA, because `HEAD` is not a name the API resolves. git answers by fetching
    and counting, which is the path a machine without api.github.com uses.
    """
    gh_error = ""
    try:
        head = rev_parse(root, "HEAD")
        answer, gh_error = gh_answer(["api", f"repos/{repo_slug(root, remote)}/compare/{branch}...{head}", "--jq", ".behind_by"])
    except GitError as error:
        answer, gh_error = "", str(error)
    if answer.strip().isdigit():
        return int(answer.strip())
    try:
        fetch_remote(root, remote, branch)
        text = output(root, ["rev-list", "--count", f"HEAD..{remote}/{branch}"]).strip()
    except GitError as error:
        raise GitError(f"cannot compare with {remote}/{branch}; gh: {gh_error}; git: {error}") from error
    if not text.isdigit():
        raise GitError(f"cannot compare with {remote}/{branch}: {text!r}")
    return int(text)
