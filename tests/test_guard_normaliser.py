#!/usr/bin/env python3
"""The Python command normaliser (`harness.runtime.guard`) reads every command the way the jq one (`hooks/lib/segments.jq`,
through `hooks/lib/hook.sh`) does, so the rules that moved to Python judge what the bash rules judged.

Every command string of `hook_cases.py` and a list of adversarial ones go through both, from the same directory and HOME;
the segment records (directory, heredoc text, quoted bits, words), the output redirections and the reason a command is
unparsed must be identical. This test is a bridge for the port from bash to Python: the last pull request of the port
deletes it with `hooks/lib/segments.jq`.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hook_cases import ALLOW, DENY, ENV, SAYS

from harness.runtime.guard.parse import Parsed, parse

ROOT = Path(__file__).resolve().parents[1]
HOME = "/home/someone"

ADVERSARIAL = [
    "cat <<EOF\nhello $(git reset --hard)\nEOF",
    "cat <<'EOF'\nhello $(git reset --hard)\nEOF",
    "cat <<-EOF\n\tbody\n\tEOF\necho after",
    "bash <<EOF\ngit reset --hard\nEOF",
    "cat <<EOF | sh\necho hi\nEOF",
    "echo $(echo $(echo deep))",
    "echo `echo tick` && echo `git status`",
    "sh -c 'git status; ls | wc -l'",
    'bash -lc "cd /tmp && ls"',
    "bash -c 'sh -c \"git reset --hard\"'",
    "eval 'git status' && eval git clean -fd",
    "diff <(git log) <(git status)",
    "tee >(cat) < <(echo x)",
    "ls | xargs git rm",
    "find . -name x -exec git rm {} +",
    "env -i X=1 git status",
    "env FOO=bar BAR=baz -u X git reset --hard",
    "sudo -u me timeout 10 nice -n 5 git status",
    "(cd /tmp && (cd sub; ls); ls)",
    "{ cd ~; ls; } && cd - && ls",
    "cd ~/x && cd ../y && cd /abs && cd 'with space' && ls",
    "cd $HOME && ls",
    "echo a > out.txt; echo b >> out.txt; echo c &> both.txt; echo d &>> both.txt; echo e >| clob.txt",
    "ls 2>/dev/null >out.txt",
    "echo hi > $(echo name).txt",
    "cat > f <<EOF\nx\nEOF",
    'git "commit" -m \'a b\' "c\\"d"',
    "echo $'a\\tb\\x41\\101' 'single' \"dou$HOME\" plain\\ space",
    "${X}git ${Y} status",
    'echo "${EMPTY}" \'\' "" x',
    "if true; then git status; elif false; then ls; else pwd; fi",
    "while read x; do echo $x; done < in.txt",
    'for f in $(ls); do echo "$f"; done',
    "case $x in a) git status;; b) ls $(pwd);; esac",
    "f() { git status; }; f",
    "export A=1 B=$(date)",
    "declare -a arr=(1 2 3); local C+=x",
    "time git status",
    "! git status",
    "echo 'git reset --hard' | bash",
    "printf 'git clean -fd\\n' | sh -s",
    "echo foo | cat | sh",
    "bash -s -- arg <<< 'ls'",
    "sh /dev/stdin <<< 'ls'",
    "bash script.sh arg",
    "bash -c",
    "bash -O extglob -c 'ls'",
    "[[ -n $(git status) ]] && echo ok",
    "(( x = $(echo 1) + 2 ))",
    "echo caf\u00e9 \u00fc\u00f1 $(echo \u00e9) | grep \u00e9",
    "echo a;echo b\necho c &\nls",
    "git reset --hard; fi",
    "echo 'unterminated",
    "echo " + "$(:) " * 70,
    "true | " * 100 + "x",
    "sh -c '" + "true | " * 100 + "x'",
    "x=1 y=2",
    "echo \\\nline2",
    "echo $((1+2)) ${a:-$(ls)} ${#b}",
    "coproc ls; time -p ls",
    "bash -c 'echo a\nb'",
    "echo -ne 'x\\ny' | bash",
    "cat file | bash",
    "git commit -m \"$(cat <<'EOF'\nfix: thing\n\nbody\nEOF\n)\"",
    "echo $(git reset --hard) > $(git status)",
    "",
]


def commands() -> list[str]:
    """Every command of the verdict tables, with a fixture tree's name filled as a path."""
    rows = [row[0] for table in (DENY, ALLOW, ENV, SAYS) for row in table if isinstance(row[0], str)]
    return sorted({re.sub(r"\{([a-z-]+)\}", r"/fixtures/\1", row) for row in rows} | set(ADVERSARIAL))


PATH_ENV = f"{Path(sys.executable).parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"  # the venv's bin holds the shfmt-py wheel CI relies on
# Reads NUL-separated commands from the file $2; one `C` line opens each command's records.
OLD = r"""
HOOK_CWD=$1
. "$HOOK_ROOT/hooks/lib/hook.sh"
while IFS= read -r -d '' command; do
  hook_segments "$command"
  printf 'C\t\n'
  printf 'U\t%s\n' "$HOOK_UNPARSED"
  for s in ${HOOK_SEGS[@]+"${HOOK_SEGS[@]}"}; do printf 'S\t%s\n' "$s"; done
  for s in ${HOOK_REDIRS[@]+"${HOOK_REDIRS[@]}"}; do printf 'R\t%s\n' "$s"; done
done <"$2"
"""


def escaped(text: str) -> str:
    """The jq normaliser's field escape: the escape byte, the unit separator and newlines never split a record."""
    return text.replace("\x1d", "\x1de").replace("\x1f", "\x1du").replace("\x1e", "\x1dr").replace("\n", "\x1e")


def records(parsed: Parsed) -> tuple[str, list[str], list[str]]:
    """The Python parse as the jq records: the unparsed reason, the segment lines and the redirection lines."""
    segments = ["\x1f".join([escaped(s.dir), escaped(s.body), s.quoted, *map(escaped, s.words)]) for s in parsed.segments]
    return parsed.unparsed, segments, [f"{escaped(where)}\x1f{escaped(target)}" for where, target in parsed.redirs]


def old(batch: list[str], cwd: Path) -> list[tuple[str, list[str], list[str]]]:
    """The jq normaliser's records of each command, one bash process for the batch."""
    names = cwd / f"batch-{hash(tuple(batch)) & 0xFFFFFF}"
    names.write_bytes(b"".join(command.encode() + b"\0" for command in batch))
    done = subprocess.run(
        ["bash", "-c", OLD, "old", str(cwd), str(names)],
        capture_output=True,
        text=True,
        env={"PATH": PATH_ENV, "HOME": HOME, "HOOK_ROOT": str(ROOT)},
        timeout=300,
        check=True,
    )
    found: list[tuple[str, list[str], list[str]]] = []
    for line in done.stdout.split("\n"):
        if line.startswith("C"):
            found.append(("", [], []))
        elif line.startswith("U"):
            found[-1] = (line[2:], [], [])
        elif line:
            found[-1][1 if line[0] == "S" else 2].append(line[2:])
    return found


def differences(batch: list[str], cwd: Path) -> list[str]:
    expected = old(batch, cwd)
    env = {"PATH": PATH_ENV, "HOME": HOME}
    return [
        f"{command!r}\n  jq:     {want}\n  python: {got}"
        for command, want in zip(batch, expected, strict=True)
        if (got := records(parse(command, str(cwd), env))) != want
    ]


@pytest.mark.timeout(300)  # the jq normaliser spends about 0.3 s a command
def test_both_normalisers_read_every_command_alike(tmp: Path) -> None:
    """A command the Python rules read differently from the jq ones would be judged differently after the port."""
    every = commands()
    batches = [every[k::8] for k in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = [text for batch in pool.map(lambda batch: differences(batch, tmp), batches) for text in batch]
    assert not found, "\n".join(found)
