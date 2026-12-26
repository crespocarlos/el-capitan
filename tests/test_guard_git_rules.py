#!/usr/bin/env python3
"""The Python git and gh rules (`harness.runtime.guard.git_rules`) judge every command as the bash rules did.

Every command of `hook_cases.py` and a list of adversarial git and gh ones go through the old bash rules
(`tests/fixtures/guard_old_git_rules.sh` on `hooks/lib/hook.sh`) and the new Python ones, from a repository with an `upstream`
remote, one without, and a directory that is no repository, with the demoted rules on and off; the first objection (rule and
message) must be identical. This test is a bridge for the port from bash to Python: the last pull request of the port deletes it
with the fixture and `hooks/lib/hook.sh`'s normaliser.
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_guard_normaliser import commands as table_commands

from harness.runtime.guard import shell
from harness.runtime.guard.parse import parse

ROOT = Path(__file__).resolve().parents[1]
HOME = "/home/someone"
PATH_ENV = f"{Path(sys.executable).parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"  # the venv's bin holds the shfmt-py wheel CI relies on
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}

ADVERSARIAL = [
    "git reset --hard",
    "git reset --soft HEAD~1 && git reset --hard",
    "git reset -- --hard",
    "git reset --hard --",
    "git -C /tmp/x reset --hard",
    "git -C reset --hard",
    "git -C '' reset --hard",
    "git -C ~ -c core.pager=cat reset --hard",
    "git --git-dir=/x/.git reset --hard",
    "git --git-dir /x/.git --work-tree /x reset --hard",
    "git --namespace n --super-prefix s/ --config-env k=V reset --hard",
    "git --no-pager --bare -P reset --hard",
    "git -",
    "git",
    "git -C",
    "which git",
    "echo git reset --hard",
    "grep 'git' reset --hard",
    "grep git reset --hard",
    "GIT_DIR=x git reset --hard",
    "env GIT_TRACE=1 /usr/bin/git reset --hard",
    "xargs git clean -fd",
    "find . -exec git clean -fd {} +",
    "git clean -n",
    "git clean -nd",
    "git clean -fd",
    "git clean -df",
    "git clean -xdf",
    "git clean --force-x",
    "git clean -d -- -f",
    "git clean -ffd",
    "git push --force",
    "git push --force origin main",
    "git push -f",
    "git push -fu origin main",
    "git push -uf origin main",
    "git push origin +main",
    "git push origin +refs/heads/x:refs/heads/y",
    "git push origin +",
    "git push origin 'a+b'",
    "git push origin -- +main",
    "git push --force-with-lease",
    "git push --force-with-lease=main:abc origin main",
    "git push --force-with-lease --force-if-includes",
    "git push --force-if-includes",
    "git push --force-if-includes --force-with-lease=x",
    "git push --force-with-lease -f",
    "git push --no-force",
    "git push --follow-tags origin main",
    "git push -- -f",
    "git push origin $'+x'",
    "git push origin $'+\\nx'",
    "git push origin \"+main\"",
    "git push origin :branch",
    "git push --delete origin x",
    "git push --force=yes",
    "git status && git push -f && git status",
    "git status; git push --force-with-lease",
    "sh -c 'git push -f'",
    "bash -c \"sh -c 'git clean -fd'\"",
    "sh -c 'sh -c \"git push origin +x\"'",
    "git ${EMPTY} reset --hard",
    "${X}git reset --hard",
    "'git' reset '--hard'",
    "\"git\" \"push\" \"--force\"",
    "git re\\set --hard",
    "echo ok | xargs -n1 git reset --hard",
    "git push 2>&1 --force",
    "git push --force >/dev/null",
    "g=git; $g reset --hard",
    "git reset --hard \"\"",
    "git clean -f ''",
    "gh pr create",
    "gh pr create --draft",
    "gh pr create -d",
    "gh pr create -d --repo o/r",
    "gh pr create --title t --body b",
    "gh pr create --title -d",
    "gh pr create --title t -d --body b --repo o/r",
    "gh pr create -t -d",
    "gh pr create --body -d --draft",
    "gh pr create --draft=false",
    "gh pr create --draft -- -d",
    "gh pr create -- --draft",
    "gh pr create -F body.md -d",
    "gh pr create -F",
    "gh pr create --fill",
    "gh pr create --fill --draft",
    "gh pr create -fd",
    "gh pr create --base main --head x --draft",
    "gh pr create -B main -H x",
    "gh pr create --repo o/r",
    "gh pr create --repo=o/r --draft",
    "gh pr create -R o/r --draft",
    "gh pr create -Ro/r --draft",
    "gh pr create -d -R o/r",
    "gh -R o/r pr create --draft",
    "gh --repo o/r pr create",
    "gh pr -R o/r create --draft",
    "gh pr create --title 'x --repo y' --draft",
    "gh pr create --title '--repo' --draft",
    "gh pr create --body -R --draft",
    "gh pr create --label a --reviewer b --assignee c --milestone m --project p --recover r --template t -d",
    "gh pr create --reviewer",
    "gh --hostname h pr create -d",
    "gh --jq . pr create",
    "gh pr  create",
    "gh pr",
    "gh",
    "gh --version",
    "gh pr ready",
    "gh pr ready 12",
    "gh pr ready --undo",
    "gh pr ready 12 --undo",
    "gh pr ready --undo 12 && gh pr ready",
    "gh pr ready -R o/r 12",
    "gh -R o/r pr ready",
    "gh pr checkout 12",
    "gh pr co 12",
    "gh pr -R o/r checkout 12",
    "gh -R o/r pr co 12",
    "gh pr checkout",
    "gh pr view 12",
    "gh pr diff 12",
    "gh pr list",
    "gh pr merge 12",
    "gh pr close 12",
    "gh issue create",
    "gh repo checkout",
    "gh api repos/o/r/pulls -X POST",
    "gh api repos/o/r/pulls/1 -X PATCH -f draft=false",
    "gh api graphql -f query='mutation { markPullRequestReadyForReview }'",
    "gh api -X GET repos/o/r/pulls/12",
    "gh api pr/checkout",
    "gh alias set co 'pr checkout'",
    "gh co 12",
    "GH_REPO=o/r gh pr create",
    "GH_PROMPT_DISABLED=1 gh pr create --draft",
    "env GH_REPO=o/r gh pr create",
    "env -i gh pr ready",
    "xargs gh pr create",
    "xargs -I{} gh pr checkout {}",
    "echo 12 | xargs gh pr ready",
    "find . -exec gh pr create {} \\;",
    "timeout 30 gh pr create",
    "sh -c 'gh pr create'",
    "sh -c 'gh pr create --draft'",
    "bash -lc 'gh pr ready 1'",
    "bash -c \"sh -c 'gh pr checkout 1'\"",
    "echo 'gh pr create' | sh",
    "cat <<EOF | bash\ngh pr create\nEOF",
    "bash <<'EOF'\ngh pr ready\nEOF",
    "eval gh pr create",
    "eval 'gh pr checkout 3'",
    "echo $(gh pr create)",
    "echo `gh pr checkout 3`",
    "gh pr create $(echo --draft)",
    "gh pr create \"--draft\"",
    "gh pr create '-d'",
    "gh pr create --dr\\aft",
    "'gh' pr create",
    "grep 'gh' pr create",
    "echo gh pr create",
    "which gh",
    "/usr/local/bin/gh pr create",
    "~/bin/gh pr ready",
    "cd /tmp && gh pr create",
    "cd /nonexistent && gh pr create --draft",
    "git commit -m 'x' && gh pr create",
    "git commit -m 'bad subject' && git push origin main && gh pr create --draft",
    "git push -f && gh pr create",
    "gh pr create && git reset --hard",
    "gh pr ready; gh pr checkout 1",
    "gh pr checkout 1; gh pr create",
    "gh pr create --draft; gh pr create",
    "gh pr create --draft | cat",
    "gh pr create --draft > out.txt",
    "gh pr create <<< x",
    "gh pr create --body \"$(cat <<'EOF'\nbody\nEOF\n)\" --draft",
    "gh pr create --body \"$(cat <<'EOF'\nbody\nEOF\n)\"",
    "gh pr create --title \"$(git reset --hard)\" --draft",
]


def every() -> list[str]:
    return sorted(set(table_commands()) | set(ADVERSARIAL))


# Reads NUL-separated commands from the file $3, for the directory $1 and the fixture file $2; per command one `C` line, then
# the old verdict with the demoted rules on (`D`) and off (`E`, the event's `deny_rules` true): `<rule>\t<message>` or `-`.
OLD = r"""
set -uo pipefail
HOOK_CWD=$1
. "$HOOK_ROOT/hooks/lib/hook.sh"
. "$2"
verdict() {
  local name out rc
  for name in "$@"; do
    out=$(set -e; "rule_${name//-/_}" 3>&2 2>/dev/null)
    rc=$?
    if [ -n "$out" ]; then printf '%s\t%s\n' "$name" "$out"; return; fi
  done
  printf -- '-\n'
}
while IFS= read -r -d '' command; do
  hook_segments "$command"
  printf 'C\n'
  if [ -n "$HOOK_UNPARSED" ]; then printf 'D\ttoo-complex\n'; printf 'E\ttoo-complex\n'; continue; fi
  printf 'D\t%s\n' "$(verdict destructive-git pr-draft local-pr-ref pr-repo)"
  printf 'E\t%s\n' "$(verdict destructive-git pr-draft)"
done <"$3"
"""


GIT_RULES = {"destructive-git", "pr-draft"}  # the other Python rules (commit-format, source-edit) have their own bridge tests


def new(command: str, cwd: Path, deny_rules: bool) -> str:
    """The first objection of the git and gh Python rules, as `<rule>\\t<message>`."""
    env = {"PATH": PATH_ENV, "HOME": HOME, **GIT_ENV}
    parsed = parse(command, str(cwd), env)
    if parsed.unparsed:
        return "too-complex"
    for name, rule in [pair for pair in shell.RULES if pair[0] in GIT_RULES] + ([] if deny_rules else shell.DEMOTED):
        message = rule(command, parsed, env, ROOT / "hooks", str(cwd))
        if message:
            return f"{name}\t{message}"
    return "-"


def old(batch: list[str], cwd: Path) -> list[tuple[str, str]]:
    names = cwd / f"batch-{hash(tuple(batch)) & 0xFFFFFF}"
    names.write_bytes(b"".join(command.encode() + b"\0" for command in batch))
    done = subprocess.run(
        ["bash", "-c", OLD, "old", str(cwd), str(ROOT / "tests" / "fixtures" / "guard_old_git_rules.sh"), str(names)],
        capture_output=True,
        text=True,
        env={"PATH": PATH_ENV, "HOME": HOME, "HOOK_ROOT": str(ROOT), **GIT_ENV},
        timeout=300,
        check=True,
    )
    found: list[list[str]] = []
    for line in done.stdout.split("\n"):
        if line == "C":
            found.append([])
        elif line:
            found[-1].append(line[2:])
    return [(one[0], one[1]) for one in found]


def differences(batch: list[str], cwd: Path) -> list[str]:
    return [
        f"{command!r} in {cwd.name}\n  bash:   {want}\n  python: {(new(command, cwd, False), new(command, cwd, True))}"
        for command, want in zip(batch, old(batch, cwd), strict=True)
        if (new(command, cwd, False), new(command, cwd, True)) != want
    ]


def repository(path: Path, upstream: bool) -> Path:
    path.mkdir()
    env = {"PATH": PATH_ENV, "HOME": HOME, **GIT_ENV}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    if upstream:
        subprocess.run(["git", "-C", str(path), "remote", "add", "upstream", "https://example.invalid/o/r.git"], check=True, env=env)
    return path


@pytest.mark.timeout(600)  # the jq normaliser spends about 0.3 s a command
def test_both_rule_sets_judge_every_command_alike(tmp: Path) -> None:
    """A command the Python rules judge differently from the bash ones would change a verdict or a message after the port.
    Only the commands that run `gh` go through every directory; the others cannot depend on the repository."""
    trees = [repository(tmp / "upstream", True), repository(tmp / "plain", False), tmp / "nogit"]
    trees[2].mkdir()
    every_command = every()
    work = [(trees[0], every_command)] + [(tree, [c for c in every_command if "gh" in c]) for tree in trees[1:]]
    jobs = [(batch[k::6], tree) for tree, batch in work for k in range(6)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = [text for batch in pool.map(lambda job: differences(*job), jobs) for text in batch]
    assert not found, "\n".join(found)
