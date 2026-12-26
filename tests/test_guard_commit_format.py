#!/usr/bin/env python3
"""The Python `commit-format` rule (`harness.runtime.guard.commit_format`) judges every command as the bash rule did.

Every commit-related command of `hook_cases.py` and a list of adversarial ones go through the frozen bash rule
(`legacy_commit_format.sh`) and the Python one, from repositories whose history is Conventional Commits, is not, or sits
near the 14-of-20 threshold; the verdict and the message must be identical. This test is a bridge for the port from bash to
Python: the last pull request of the port deletes it with `legacy_commit_format.sh`.

Two deliberate differences stay out of the table: the bash rule never cut a multi-line `-m` at its first line (the jq
record keeps a newline as a separator, see the frozen copy), and its trim and `[:space:]` follow the platform's libc, where
the Python rule trims ASCII whitespace only (a no-break space is not trimmed). A third check below pins the first one.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hook_cases import ALLOW, DENY, ENV, SAYS

from harness.runtime.guard import shell
from harness.runtime.guard.commit_format import commit_format
from harness.runtime.guard.parse import parse

ROOT = Path(__file__).resolve().parents[1]
PATH_ENV = f"{Path(sys.executable).parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"  # the venv's bin holds the shfmt-py wheel CI relies on
LOCALES = subprocess.run(["locale", "-a"], capture_output=True, text=True, check=False).stdout.split()
UTF8 = next((name for name in ("C.UTF-8", "C.utf8", "en_US.UTF-8", "en_US.utf8") if name in LOCALES), "C.UTF-8")
LONG = "x" * 60
SUBJECT_72 = "feat: " + "y" * 66
GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": PATH_ENV}

# `{conv}` and `{plain}` are the trees' paths; msg files sit in every tree.
ADVERSARIAL = [
    "git commit -m 'Update the notes'",
    "git commit -m 'feat: add the notes'",
    "git commit -m 'feat(scope): add the notes'",
    "git commit -m 'feat(scope)!: add the notes'",
    "git commit -m 'feat!: add the notes'",
    "git commit -m 'feat(): add the notes'",
    "git commit -m 'feat(a)(b): add the notes'",
    "git commit -m 'Feat: add the notes'",
    "git commit -m 'FIX: add the notes'",
    "git commit -m 'feature: add the notes'",
    "git commit -m 'feat:  two spaces'",
    "git commit -m 'feat:no space'",
    "git commit -m 'feat: '",
    "git commit -m 'feat: add the notes.'",
    "git commit -m 'feat: add the notes. '",
    "git commit -m '  feat: padded  '",
    "git commit -m '\tfeat: tabbed'",
    f"git commit -m '{SUBJECT_72}'",
    f"git commit -m '{SUBJECT_72}z'",
    f"git commit -m 'feat: {LONG} {LONG}'",
    "git commit -m 'feat: caf\u00e9 \u00fc\u00f1' -m body",
    "git commit -m 'feat: " + "\u00e9" * 66 + "'",
    "git commit -m 'feat: " + "\u00e9" * 70 + "'",
    "git commit -m 'Bad subject' -m 'feat: second'",
    "git commit -m 'feat: first' -m 'Bad second'",
    "git commit -m 'Bad one' -m 'Bad two' -m three",
    "git commit --message='Bad subject'",
    "git commit --message 'Bad subject'",
    "git commit --message='feat: fine'",
    "git commit --message=",
    "git commit --message",
    "git commit -m",
    "git commit -m ''",
    "git commit -m '   '",
    "git commit -mBad",
    "git commit -m'Bad subject'",
    "git commit -am 'Bad subject'",
    "git commit -amBad",
    "git commit -a -m 'Bad subject'",
    "git commit -sm 'Bad subject'",
    "git commit --amend -m 'Bad subject'",
    "git commit --amend --no-edit -m 'Bad subject'",
    "git commit -m 'Bad subject' --no-edit",
    "git commit --amend",
    "git commit",
    "git commit -m 'Bad line one\nline two'",
    "git commit -m $'Bad ansi\\nline two'",
    "git commit -m \"$(cat <<'EOF'\nBad heredoc subject\n\nbody\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nfeat: heredoc subject\n\nbody\nEOF\n)\"",
    "git commit -m \"$(cat <<EOF\n\n  Indented bad\nEOF\n)\"",
    "git commit -m \"$(cat <<-'EOF'\n\tBad tabbed\n\tEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\n  \nEOF\n)\"",
    "git commit -m \"$(cat <<'X1'\nBad x1\nX1\n)\"",
    "git commit -m \"$(echo hi)\"",
    "git commit -m \"$(cat <<'EOF'\nBad ok\nEOF\n)\" -m 'feat: x'",
    "echo hi <<EOF\nBad stray\nEOF\ngit commit -m \"$(cat <<'EOF'\nfeat: real\nEOF\n)\"",
    "git commit -m $SUBJECT",
    "git commit -m \"$SUBJECT\"",
    "git commit -m '$literal dollar'",
    "git commit -m 'Merge branch x'",
    "git commit -m 'Merge'",
    'git commit -m \'Revert "feat: x"\'',
    "git commit -m 'fixup! feat: x'",
    "git commit -m 'squash! x'",
    "git commit -m 'amend! x'",
    "git commit -m 'fixup!x'",
    "git commit -C HEAD",
    "git commit -c HEAD -m 'Bad subject'",
    "git commit -m 'Bad subject' -C HEAD",
    "git commit --reuse-message=HEAD",
    "git commit --reedit-message HEAD",
    "git commit --fixup HEAD",
    "git commit --fixup=amend:HEAD",
    "git commit --squash HEAD -m 'Bad subject'",
    "git commit -m 'Bad subject' -- file.txt",
    "git commit -- -m 'Bad subject'",
    "git commit -F msg.txt",
    "git commit -F bad.txt",
    "git commit -F comments.txt",
    "git commit -F empty.txt",
    "git commit -F missing.txt",
    "git commit -F {conv}/bad.txt",
    "git commit -F ~/missing.txt",
    "git commit -F -",
    "git commit -F",
    "git commit -F ''",
    "git commit --file=bad.txt",
    "git commit --file bad.txt",
    "git commit --file=msg.txt",
    "git commit -aF bad.txt",
    "git commit -Fbad.txt",
    "git commit -mF",
    "git commit -m 'Bad first' -F msg.txt",
    "git commit -F msg.txt -m 'Bad second'",
    "git commit -F bad.txt --no-edit",
    "git commit --no-verify -m 'Bad subject'",
    "git commit --author='A <a@b>' -m 'Bad subject'",
    "git commit --cleanup=strip -m 'Bad subject'",
    "git commit --allow-empty -m 'Bad subject'",
    "git commit -qm 'Bad subject'",
    "git commit -nm 'Bad subject'",
    "git commit -S -m 'Bad subject'",
    "git -c core.editor=true commit -m 'Bad subject'",
    "git -c core.x=y -c core.z=w commit -m 'Bad subject'",
    "git -c commit.gpgsign=false commit -m 'feat: fine'",
    "git --no-pager commit -m 'Bad subject'",
    "git --git-dir={plain}/.git --work-tree={plain} commit -m 'Bad subject'",
    "git -C {conv} commit -m 'Bad subject'",
    "git -C {plain} commit -m 'Bad subject'",
    "git -C /nonexistent commit -m 'Bad subject'",
    "git -C . commit -m 'Bad subject'",
    "git -C '' commit -m 'Bad subject'",
    "git -C {conv} -C {plain} commit -m 'Bad subject'",
    "git -C sub commit -m 'Bad subject'",
    "git -C ~ commit -m 'Bad subject'",
    "git -C",
    "git -C {conv}",
    "git commit-tree HEAD",
    "git log -m 'Bad subject'",
    "git status && git commit -m 'Bad subject'",
    "cd {conv} && git commit -m 'Bad subject'",
    "cd {plain} && git commit -m 'Bad subject'",
    "cd /nonexistent && git commit -m 'Bad subject'",
    "cd {conv} && cd .. && git commit -m 'Bad subject'",
    "git add -A && git commit -m 'Bad subject' && git push",
    "git commit -m 'feat: fine' && git commit -m 'Bad second command'",
    "git commit -m 'Bad one'; git commit -m 'Bad two'",
    "bash -c \"git commit -m 'Bad subject'\"",
    "sh -c 'cd {conv} && git commit -m \"Bad subject\"'",
    "timeout 10 git commit -m 'Bad subject'",
    "/usr/bin/git commit -m 'Bad subject'",
    "env GIT_X=1 git commit -m 'Bad subject'",
    "echo \"$(git commit -m 'Bad subject')\"",
    "xargs git commit -m 'Bad subject'",
    "grep 'git' commit -m 'Bad subject'",
    "which git commit",
    "git \"commit\" -m 'Bad subject'",
    "git com\\mit -m 'Bad subject'",
    "git commit '-m' 'Bad subject'",
    "git commit -m \"Bad 'quoted' subject\"",
    "git commit -m 'Bad \"double\" subject'",
    "git commit -m 'Bad subject with `backticks`'",
    "git commit -m 'Bad subject \\ backslash'",
    "git commit -m 'Bad\u00a0nbsp'",
    "git commit -m 'Bad subject\r'",
    "git commit -m 'feat: fine\r'",
    "git commit -m 'feat: ends with space '",
    "git commit -m 'feat: ends with dots...'",
    "git commit -m 'feat: x' -m 'Bad. body.'",
    "git commit -m 'revert: undo it'",
    "git commit -m 'revert!: undo it'",
    "git commit -m 'chore(deps-dev): bump x'",
    "git commit -m 'docs(a b): spaces in scope'",
    "git commit -m 'docs(a)b: junk after scope'",
    "git commit -m 'style(*): star scope'",
    "git commit --message=\"$(cat <<'EOF'\nBad via equals\nEOF\n)\"",
    "git commit -m 'commit: Bad subject'",
    "git\tcommit\t-m\t'Bad subject'",
    "git commit\n-m 'Bad subject'",
    "git commit \\\n  -m 'Bad subject'",
    "git commit -m 'Bad subject' # trailing comment",
    "git commit --amend --reset-author -m 'Bad subject'",
    "git commit -p -m 'Bad subject'",
    "git commit -ac HEAD",
    "git commit -m",
    "git",
    "",
]


def commit_commands() -> list[str]:
    """Every command of the verdict tables that mentions a commit, and the adversarial ones, fixture names as placeholders."""
    rows = [row[0] for table in (DENY, ALLOW, ENV, SAYS) for row in table if isinstance(row[0], str) and "commit" in row[0]]
    return sorted({re.sub(r"\{([a-z-]+)\}", lambda m: "{conv}" if m.group(1) == "conventional" else "{plain}", row) for row in rows} | set(ADVERSARIAL))


def repository(path: Path, subjects: list[str]) -> Path:
    path.mkdir(parents=True)
    run = lambda *args: subprocess.run(["git", "-C", str(path), *args], env=GIT, capture_output=True, check=True)  # noqa: E731
    run("init", "-q", "-b", "main")
    for subject in subjects:
        run("commit", "-q", "--allow-empty", "-m", subject)
    (path / "msg.txt").write_text("feat: from a file\n\nbody\n")
    (path / "bad.txt").write_text("# comment\n\n  Bad from a file\n")
    (path / "comments.txt").write_text("# only\n  # comments\n\nfix: after comments.\n")
    (path / "empty.txt").write_text("\n# nothing\n")
    (path / "sub").mkdir()
    return path


def verdicts_old(batch: list[str], cwd: Path, home: Path) -> list[str]:
    names = cwd / f"batch-{hash(tuple(batch)) & 0xFFFFFF}"
    names.write_bytes(b"".join(command.encode() + b"\0" for command in batch))
    done = subprocess.run(
        ["bash", str(ROOT / "tests" / "legacy_commit_format.sh"), str(ROOT), str(cwd), str(names)],
        capture_output=True,
        env={"PATH": PATH_ENV, "HOME": str(home), "LC_ALL": UTF8},  # bash counts characters, as the rule's 72 says, only in a UTF-8 locale
        timeout=300,
        check=True,
    )
    return [chunk.decode() for chunk in done.stdout.split(b"\0")[:-1]]


def differences(batch: list[str], cwd: Path, home: Path) -> tuple[list[str], list[str]]:
    """The commands the two rules judge differently, and the Python verdicts (to show the table has both outcomes)."""
    want = verdicts_old(batch, cwd, home)
    env = {"PATH": PATH_ENV, "HOME": str(home)}
    got = [commit_format(command, parse(command, str(cwd), env), env) for command in batch]
    return [f"{command!r} in {cwd.name}\n  bash:   {a!r}\n  python: {b!r}" for command, a, b in zip(batch, want, got, strict=True) if a.rstrip("\n") != b], got


@pytest.mark.timeout(600)  # the jq normaliser spends about 0.3 s a command
def test_both_commit_format_rules_judge_every_command_alike(tmp: Path) -> None:
    """A commit the Python rule judges differently from the bash rule would pass or fail differently after the port."""
    home = tmp / "home"
    home.mkdir()
    conventional = [f"feat: change {n}" for n in range(20)]
    trees = {
        "conv": repository(tmp / "conv", conventional),
        "plain": repository(tmp / "plain", [f"Update the notes {n}" for n in range(20)]),
        "edge14": repository(tmp / "edge14", ["Plain old subject"] * 6 + conventional[:14]),
        "edge13": repository(tmp / "edge13", ["Plain old subject"] * 7 + conventional[:13]),
        "few": repository(tmp / "few", conventional[:9]),
        "ten": repository(tmp / "ten", conventional[:10]),
    }
    (tmp / "nogit").mkdir()
    trees["nogit"] = tmp / "nogit"
    (home / "missing.txt").write_text("")
    commands = [c.replace("{conv}", str(trees["conv"])).replace("{plain}", str(trees["plain"])) for c in commit_commands()]
    jobs = [(commands, trees["conv"]), (commands, trees["plain"])]
    thresholds = ["git commit -m 'Bad subject'", "git commit -m 'feat: fine'", "git commit -F bad.txt"]
    jobs += [(thresholds, trees[name]) for name in ("edge14", "edge13", "few", "ten", "nogit")]
    pieces = [(commands[k::4], cwd) for commands, cwd in jobs[:2] for k in range(4)] + jobs[2:]
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(lambda job: differences(job[0], job[1], home), pieces))
    problems = [text for texts, _ in found for text in texts]
    assert not problems, "\n".join(problems)
    every = [verdict for _, verdicts in found for verdict in verdicts]
    assert any(every) and not all(every), "the table must hold both denials and allows"


def test_a_multi_line_message_is_judged_by_its_first_line_and_the_switch_allows(tmp: Path) -> None:
    """The first line is the subject, so a long body does not deny; a bad subject denies, and its off switch allows."""
    tree = repository(tmp / "conv", [f"feat: change {n}" for n in range(20)])
    env = {"PATH": PATH_ENV, "HOME": str(tmp)}
    event = {"input": {"command": "git commit -m 'feat: fine\n\n" + "a long body. " * 12 + "ends here.'"}, "harness": "claude-code", "cwd": str(tree)}
    assert shell.run(event, env, ROOT / "hooks", []) == {}
    event["input"] = {"command": "git commit -m 'Bad subject\n\nbody'"}
    assert "Commit blocked" in shell.run(event, env, ROOT / "hooks", [])["deny"]
    assert shell.run(event, {**env, "EL_CAPITAN_GUARD_COMMIT_FORMAT": "off"}, ROOT / "hooks", []) == {}
