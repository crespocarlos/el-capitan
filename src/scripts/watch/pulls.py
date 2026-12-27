"""The owner's pull requests per repository, read through `gh` at most every three minutes and never on the caller's time
unless it waits. A read that fails keeps the last answer and its age."""

from __future__ import annotations

import json
import subprocess
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as finished
from dataclasses import dataclass, field
from pathlib import Path

from lib import git
from lib.github import gh, gh_message, pr_list_argv

EVERY = 180.0  # seconds between two reads of one repository
LIMIT, OPEN = 100, 30  # the newest ones read, and the open ones whose review decision is read
FIELDS = ["number", "headRefName", "state", "isDraft", "url"]
TIMEOUT = 20.0


@dataclass(frozen=True)
class Pull:
    number: int
    state: str
    url: str


@dataclass
class Answer:
    tried: float = 0.0
    read: float = 0.0  # when `pulls` was read, 0 before the first answer
    pulls: dict[str, Pull] = field(default_factory=dict)  # per branch, the newest
    error: str = ""


def state_of(row: dict) -> str:
    state = str(row.get("state") or "").lower()
    if state != "open":
        return state
    decision = {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested"}.get(str(row.get("reviewDecision") or ""), "open")
    return "draft" if row.get("isDraft") else decision


def ask(slug: str) -> tuple[dict[str, Pull], str]:
    """(the newest pull request per branch, what went wrong). GitHub answers with a timeout when it has to work out the
    review decision of many at once, so only the open ones are asked for it."""
    rows, error = listed(slug, LIMIT, FIELDS, "all")
    if error:
        return {}, error
    decisions, error = listed(slug, OPEN, ["number", "reviewDecision"], "open")
    try:
        decided = {row["number"]: row["reviewDecision"] for row in decisions}
        given = [{**row, "reviewDecision": decided.get(row["number"])} for row in rows]
        return {str(row["headRefName"]): Pull(int(row["number"]), state_of(row), str(row["url"])) for row in reversed(given)}, error
    except (ValueError, KeyError, TypeError):
        return {}, "gh answered something else than pull requests"


def listed(slug: str, limit: int, fields: list[str], state: str) -> tuple[list[dict], str]:
    """(the owner's pull requests as `gh` lists them, what went wrong)."""
    try:
        result = gh(*pr_list_argv(slug, limit, fields, "@me", state), cwd=None, timeout=TIMEOUT)
        if result.returncode:
            return [], (gh_message(result).splitlines() or ["gh failed"])[0]
        return json.loads(result.stdout), ""
    except FileNotFoundError:
        return [], "gh is not installed"
    except (OSError, subprocess.SubprocessError):
        return [], "gh did not answer"
    except ValueError:
        return [], "gh answered something else than pull requests"


class Pulls:
    def __init__(self) -> None:
        self.answers: dict[str, Answer] = {}
        self.slugs: dict[str, str] = {}
        self.running: dict[str, Future] = {}
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pulls")

    def slug(self, repo: str) -> str:
        """The repository its pull requests go to: `upstream` in a fork, else `origin`; empty without a GitHub remote."""
        if repo not in self.slugs:
            try:
                url = next(filter(None, (git.remote_url(Path(repo), name) for name in ("upstream", "origin"))), None)
            except (git.GitError, OSError):
                url = None
            self.slugs[repo] = (git.slug_from_url(url) or "") if url and "github" in url else ""
        return self.slugs[repo]

    def refresh(self, repos: set[str], now: float, wait: bool) -> None:
        for slug in {self.slug(repo) for repo in repos} - {""}:
            answer = self.answers.setdefault(slug, Answer())
            if slug not in self.running and now - answer.tried >= EVERY:
                answer.tried = now
                self.running[slug] = self.pool.submit(ask, slug)
        if wait:
            finished(self.running.values())
        for slug, future in list(self.running.items()):
            if future.done():
                del self.running[slug]
                found, error = future.result()
                answer = self.answers[slug]
                answer.error = error
                if found or not error:
                    answer.pulls, answer.read = found, now

    def of(self, repo: str, branch: str) -> Pull | None:
        answer = self.answers.get(self.slug(repo))
        return answer.pulls.get(branch) if answer else None

    def pending(self, repo: str) -> bool:
        """Whether the first answer is still to come; a read that failed is an answer."""
        answer = self.answers.get(self.slug(repo))
        return answer is not None and not answer.read and not answer.error

    def failed(self) -> list[tuple[str, Answer]]:
        return [(slug, answer) for slug, answer in sorted(self.answers.items()) if answer.error]

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)
