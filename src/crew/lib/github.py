"""GitHub helpers: the one `gh` runner, the remote questions that ask gh first and git second, and the gh read argv.

Remote questions (default branch, tip, fetch, behind count) try `gh` first, because it carries the authentication,
and fall back to git through `lib.git`; when both fail the error names both. `read_argv` and `add_read_parser` build
one gh read (`view`, `repo`, `issue`, `diff`) for the `pr-read` verb and for crew-ls alike; `pr_list_argv` builds its
bounded related-PR history read.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

from crew.lib.git import GitError, _env, output, remote_url, rev_parse, run_git, slug_from_url, symref_default

NETWORK_TIMEOUT = 20
ALIASES = {"branch": "headRefName"}
DEFAULT_FIELDS = {"view": "number,url,title,state,isDraft,headRefName,headRefOid,baseRefName", "repo": "nameWithOwner", "issue": "title,body"}


def gh(*arguments: str, cwd: Path | None, timeout: float = NETWORK_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run gh with both streams captured, so a caller surfaces its own error text; `cwd` is required: the checkout
    a read without `--repo` resolves against, or None when the call names its repository."""
    return subprocess.run(["gh", *arguments], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=timeout, cwd=cwd)


def gh_message(result: subprocess.CompletedProcess[str]) -> str:
    """gh's own error text, or its exit code when it printed none."""
    return result.stderr.strip() or f"gh exit {result.returncode}"


def gh_hint(stderr: str) -> str:
    """What to do about a failed gh call, from its own message."""
    if "no pull requests found" in stderr:
        return "pass the PR number: this branch has no PR"
    if "too_large" in stderr or "HTTP 406" in stderr:
        return 'the diff is past GitHub\'s limit: read the changed files with crew_pr_read(kind="head", repo=..., pr=...)'
    if "Could not resolve to" in stderr or "HTTP 404" in stderr:
        return "check the OWNER/REPO and the number, and that `gh auth status` shows an account with access"
    return "check `gh auth status` and the repo"


def pr_url(repo: str, number: int | str) -> str:
    """The web URL of PR `number` of `repo` (OWNER/REPO)."""
    return f"https://github.com/{repo}/pull/{number}"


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
        return "", (result.stderr.strip() or result.stdout.strip() or gh_message(result))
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


# The gh read argv: what the `pr-read` verb runs and crew-ls reads a PR with.


def field_list(value: str) -> list[str]:
    """`branch,title,files` as three names, so spaces and a trailing comma are harmless."""
    return [name.strip() for name in value.split(",") if name.strip()]


def gh_fields(fields: list[str]) -> list[str]:
    """The `--json` names for the fields asked for; `branch` is the one alias gh lacks."""
    return [ALIASES.get(name, name) for name in fields]


def flag(option: str, value: object) -> list[str]:
    """`[option, value]`, or nothing when the value is absent, so gh falls back to the checkout."""
    return [option, str(value)] if value not in (None, "") else []


def read_argv(command: str, repo: str | None, pr: int | None, number: int = 0, fields: list[str] | None = None, name_only: bool = False) -> list[str]:
    """The exact `gh` argv for one read (`view`, `repo`, `issue`, `diff`); an absent repo or number lets gh resolve the
    current checkout. gh takes PR and issue numbers positionally and `--repo` as its scope flag."""
    scope, numbered = flag("--repo", repo), [str(pr)] if pr is not None else []
    if command == "diff":
        return ["pr", "diff", *numbered, *scope, *(["--name-only"] if name_only else [])]
    names = ",".join(gh_fields(fields or []))
    if command == "repo":  # `gh repo view` takes the repository positionally and has no `--repo` flag
        return ["repo", "view", *([str(repo)] if repo else []), "--json", names]
    if command == "issue":
        return ["issue", "view", str(number), *scope, "--json", names]
    return ["pr", "view", *numbered, *scope, "--json", names]


def pr_list_argv(repo: str, limit: int, fields: list[str]) -> list[str]:
    """A bounded PR-history read scoped to an explicit repository."""
    return ["pr", "list", "--repo", repo, "--state", "all", "--limit", str(limit), "--json", ",".join(fields)]


def add_read_parser(commands: argparse._SubParsersAction, name: str) -> argparse.ArgumentParser:
    """One read verb: `--repo` when the checkout is not the target, plus the fields it prints."""
    action = commands.add_parser(name)
    action.add_argument("--repo", help="OWNER/REPO; default the checkout's own repository")
    if name == "issue":
        action.add_argument("--number", required=True, type=int)
    else:
        action.add_argument("--pr", type=int, help="PR number; default the current branch's")
    if name == "diff":
        action.add_argument("--name-only", action="store_true", help="changed paths, one per line")
        return action
    action.add_argument("--json", action="store_true", help="the fetched record as JSON, not one bare line per field")
    action.add_argument("--field", type=field_list, default=field_list(DEFAULT_FIELDS[name]), help="comma-separated names; one bare line each, in this order")
    return action
