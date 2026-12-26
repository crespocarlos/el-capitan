"""The shell guard rules on `git` and `gh` commands that run in process: each reads the parsed segments and returns its
objection, if any."""

from __future__ import annotations

from collections.abc import Mapping

from harness.runtime.guard.parse import Parsed
from harness.runtime.guard.tools import gh_of, git_of, has_arg, has_remote, repo_of

FORCE = r"--force|-[A-Za-z]*f[A-Za-z]*"
PUSH_FORCED = "Force push blocked. Use --force-with-lease alone, or ask the user to confirm."
DRAFT_FLAGS_WITH_VALUE = (
    "-a", "--assignee", "-B", "--base", "-b", "--body", "-F", "--body-file", "-H", "--head", "-l", "--label", "-m", "--milestone",
    "--project", "--recover", "-r", "--reviewer", "--repo", "--template", "-t", "--title",
)  # fmt: skip


def destructive_git(parsed: Parsed, env: Mapping[str, str]) -> str:
    """`reset --hard`, `clean` with force, and force pushes (`-f`, `--force`, a `+ref`, also next to `--force-with-lease`;
    `--force-if-includes` without a lease)."""
    for segment in parsed.segments:
        git = git_of(segment, env)
        if git is None:
            continue
        if git.sub == "reset" and has_arg(git, r"--hard"):
            return "Destructive git command blocked: git reset --hard discards uncommitted work."
        if git.sub == "clean" and has_arg(git, FORCE):
            return "Destructive git command blocked: git clean with force deletes untracked files."
        if git.sub == "push" and (
            has_arg(git, FORCE) or has_arg(git, r"\+.+") or (has_arg(git, r"--force-if-includes") and not has_arg(git, r"--force-with-lease(=.*)?"))
        ):
            return PUSH_FORCED
    return ""


def pr_draft(parsed: Parsed) -> str:
    """A PR created by an agent must stay a draft until the user asks to mark it ready."""
    for segment in parsed.segments:
        gh = gh_of(segment)
        if gh is None:
            continue
        if (gh.cmd, gh.sub) == ("pr", "ready"):
            if "--undo" in gh.args:
                continue
            return "PR blocked: mark it ready only after the user explicitly asks."
        if (gh.cmd, gh.sub) != ("pr", "create"):
            continue
        draft, skip = False, False
        for word in gh.args:
            if skip:
                skip = False
            elif word == "--":
                break
            elif word in ("-d", "--draft"):
                draft = True
            elif word in DRAFT_FLAGS_WITH_VALUE:
                skip = True
        if not draft:
            return "PR blocked: open it as a draft. The user must ask before it is marked ready."
    return ""


def local_pr_ref(parsed: Parsed) -> str:
    """Demoted: `gh pr checkout` puts a PR into the working checkout, so a review reads the author's tree."""
    for segment in parsed.segments:
        gh = gh_of(segment)
        if gh and gh.cmd == "pr" and gh.sub in ("checkout", "co"):
            return (
                "Pulling a PR into the local checkout is blocked. Read it with `gh pr diff <n>` and "
                '`gh api "repos/<owner>/<repo>/contents/<path>?ref=<headSHA>"`.'
            )
    return ""


def pr_repo(parsed: Parsed, cwd: str) -> str:
    """Demoted: `gh pr create` without `--repo` in a repository with an `upstream` remote, whose target is implied."""
    for segment in parsed.segments:
        gh = gh_of(segment)
        if gh is None or (gh.cmd, gh.sub) != ("pr", "create"):
            continue
        named = any(word in ("--repo",) or word.startswith(("--repo=", "-R")) for word in segment.words)
        repo = repo_of(segment.dir, cwd)
        if not named and repo and has_remote(repo, "upstream"):
            return "PR blocked: an upstream remote exists, so pass --repo explicitly. Target upstream unless the user chose origin."
    return ""
