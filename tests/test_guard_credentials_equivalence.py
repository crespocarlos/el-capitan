#!/usr/bin/env python3
"""The Python `credentials` rule (`harness.runtime.guard.credentials`) judges every command as the bash rule it replaced did.

Each command goes through two whole `pre_shell` pipelines in the same checkout and environment: the guard as it stood
before the port (`hooks/` at `BASE`, read with `git archive`) and the current one. The verdict, the denial text, the stderr
lines and what gitleaks was given (its arguments and stdin) must be identical. The commands are every commit, push and
`gh pr create` row of `hook_cases.py` plus adversarial ones: `-a`, paths, `git -C`, several refs, an unresolvable ref, a branch
with no upstream, an empty diff, binary and non-UTF-8 files, a very large diff, gitleaks missing, gitleaks exit codes, a key
added and later removed. Most run against a gitleaks stub that records its input; one run uses the real gitleaks when
`~/.agent/bin/gitleaks` exists. A second test pins the order: a command another rule denies keeps that rule's message.

This test is a bridge for the port from bash to Python: the last pull request of the port deletes it with the bash rules.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest
from harness_fixtures import fill, fixture_for
from hook_cases import ALLOW, DENY, ENV, MISSING, SAYS, SECRET
from test_harness_parity import GIT_ID, expand, fixture_home, git, repository, stage
from test_harness_parity import fixture as parity_trees

from harness.runtime import elcap_hook
from harness.targets import adapters

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "hooks"
BASE = "7659e117"  # the last commit with the bash `credentials` rule
REAL_GITLEAKS = Path.home() / ".agent" / "bin" / "gitleaks"
pytestmark = pytest.mark.timeout(300)

# A gitleaks stand-in: records its arguments and stdin in $STUB_LOG, exits $STUB_EXIT when set, else 3 when the AKIA key is in
# the scanned text or in the commits `--log-opts` names.
STUB = """#!/bin/sh
log() { [ -z "${STUB_LOG:-}" ] || cat >> "$STUB_LOG"; }
{ printf 'ARGS'; for a; do printf ' [%s]' "$a"; done; printf '\\n'; } | log
if [ "$1" = stdin ]; then
  buf=$(mktemp); trap 'rm -f "$buf"' EXIT; cat > "$buf"
  { printf 'STDIN\\n'; cat "$buf"; printf 'END\\n'; } | log
  [ -z "${STUB_EXIT:-}" ] || exit "$STUB_EXIT"
  grep -q AKIA "$buf" && exit 3
  exit 0
fi
for arg; do case "$arg" in --log-opts=*) opts=${arg#--log-opts=} ;; esac; repo=$arg; done
[ -z "${STUB_EXIT:-}" ] || exit "$STUB_EXIT"
case "$opts" in " "* | *" " | *"  "*) exit 0 ;; esac
out=$(git -C "$repo" log -p ${opts:-HEAD}) || exit 1
case "$out" in *AKIA*) exit 3 ;; esac
exit 0
"""
WORDS = ("commit", "push", "pr create")

# Adversarial commands `(command, tree)`; `{name}` is a place in `places`.
ADVERSARIAL = [
    ("git commit -a -m x", "loose"), ("git commit -a -m x", "leaky"), ("git commit -a -m x", "clean"),
    ("git commit --all -m x", "leaky"), ("git commit -am x", "leaky"), ("git commit -ma x", "clean"), ('git commit -m "-a"', "clean"),
    ("git commit -m x -- config.txt", "leaky"), ("git commit config.txt -m x", "staged"), ("git commit -a -m x -- leak.txt", "leaky"),
    ("git -C {leaky} commit -a -m x", "nogit"), ("git -C {staged} commit -m x", "nogit"), ("git -C {nogit} commit -m x", "staged"),
    ("git -C '' commit -m x", "staged"), ("git -C ~/nowhere commit -m x", "staged"), ("git -C commit -m x", "staged"),
    ("cd {staged} && git commit -m x", "nogit"), ("git commit -m x", "nogit"), ("git commit -m x", "unborn"),
    ("git -C {staged} -c core.x=y commit -m x", "nogit"), ("git --no-pager commit -m x", "staged"), ("sudo git commit -m x", "staged"),
    ("xargs git commit", "staged"), ("env X=1 git commit -m x", "staged"), ("git commit -m x; git commit -m y", "staged"),
    ("git commit -m x | cat", "staged"), ("echo $(git commit -m x)", "staged"), ("bash -c 'git add -A && git commit -m x'", "leaky"),
    ("git commit -m x", "binary"), ("git add -A && git commit -m x", "binary"), ("git add -A && git commit -m x", "nul"),
    ("git add -A && git commit -m x", "latin"), ("git add -A && git commit -m x", "bigfile"), ("git add -A && git commit -m x", "bigfile2"),
    ("git add -A && git commit -m x", "space"), ("git commit -m x", "space"), ("git add -A && git commit -m x", "addable"),
    ("git commit -m x", "huge"), ("git commit -a -m x", "huge"), ("git commit --allow-empty -m x", "emptydiff"),
    ("git commit -m x", "emptydiff"), ("git commit -m x", "removed"), ("git commit -a -m x", "removed"),
    ("git commit -m x", "mergeclean"), ("git commit -m x", "mergeleak"), ("git commit -a -m x", "mergeleak"),
    ("git commit -m x", "detached"), ("git commit -m x", "ctrlleak"), ("git add . && git commit -m x", "nested-sub"),
    ("git add ../leak.txt && git commit -m x", "nested-sub"), ("git add -A && git commit -m x", "corrupt"),
    ("git commit -m x", "corrupt"), ("git commit -a -m x", "corrupt"),
    ("git add -u && git commit -m x", "loose"), ("git add -Au && git commit -m x", "loose"), ("git add --patch . && git commit -m x", "loose"),
    ("git add -- .env.local && git commit -m x", "loose"), ("git add -A -- base.txt && git commit -m x", "loose"),
    ("git add -N . && git commit -m x", "loose"), ("git add nonexist && git commit -m x", "clean"), ("git add && git commit -m x", "loose"),
    ("git add -- -- && git commit -m x", "loose"), ("git add '' && git commit -m x", "loose"),
    ("git push origin main feature", "sidepush"), ("git push origin dirty main", "sidepush"), ("git push origin main dirty", "sidepush"),
    ("git push origin nosuch main", "sidepush"), ("git push origin main nosuch", "sidepush"), ("git push origin ''", "newbranch"),
    ("git push origin '' ''", "newbranch"), ("git push origin topic ''", "newbranch"), ("git push '' topic", "newbranch"),
    ("git push origin tag v1", "tagged"), ("git push origin tag nosuch", "tagged"), ("git push origin v1", "tagged"),
    ("git push --tags origin", "tagged"), ("git push origin refs/tags/v1", "tagged"), ("git push origin tag", "tagged"),
    ("git push -u origin topic", "newbranch"), ("git push origin topic", "newbranch"), ("git push", "newbranch"),
    ("git push origin HEAD", "newbranch"), ("git push origin HEAD:refs/heads/x", "newbranch"), ("git push origin topic:other", "newbranch"),
    ("git push origin +topic", "newbranch"), ("git push --force-with-lease origin topic", "newbranch"), ("git push origin main", "newbranch"),
    ("git push --delete origin topic", "newbranch"), ("git push origin :topic", "newbranch"), ("git push -d origin topic", "newbranch"),
    ("git push origin --delete topic", "newbranch"), ("git push -o ci.skip origin topic", "newbranch"),
    ("git push --push-option=x origin topic", "newbranch"), ("git push --repo origin topic", "newbranch"),
    ("git push -- origin topic", "newbranch"), ("git push origin -- topic", "newbranch"), ("git push --mirror origin", "newbranch"),
    ("git push origin 'refs/heads/*'", "newbranch"), ("git push -C {newbranch} origin topic", "nogit"), ("git -C {newbranch} push", "nogit"),
    ("git -C {nogit} push origin main", "newbranch"), ("git push", "outpush"), ("git push origin main", "outpush"),
    ("git push origin main", "remote"), ("git push origin feature", "remote"), ("git push", "remote"), ("git push --all", "remote"),
    ("git push origin main", "history"), ("git push", "unborn"), ("git push origin main", "unborn"), ("git push", "emptydiff"),
    ("git push origin main && git commit -m x", "staged"), ("git commit -m x && git push origin main", "pushleak"),
    ("git commit -m x ; git push origin dirty", "sidepush"), ("git push", "nogit"), ("git push origin main", "detached"),
    ("gh pr create --draft", "newbranch"), ("gh pr create -R a/b --draft", "pushleak"), ("gh --repo x/y pr create -d", "history"),
    ("gh pr create --draft", "nogit"), ("gh pr create --draft", "clean"), ("gh pr create --draft && git push origin dirty", "sidepush"),
    ("git status", "staged"), ("ls && git log", "staged"), ("echo git commit", "staged"), ("gh pr view 1", "pushleak"),
    # Another rule objects first: its message wins (also in `ORDER`).
    ("git reset --hard && git commit -m x", "staged"), ("git push --force origin dirty", "sidepush"), ("gh pr create --title t", "pushleak"),
    ("python3 src/scripts/elcap_doctor.py --mcp x && git commit -m x", "staged"), ("~/.agent/bin/elcap doctor && git commit -m x", "staged"),
    ("git commit -m 'update notes'", "convleak"), ("echo x > tracked.txt && git commit -m x", "srcleak"), ("git commit -m x && if", "staged"),
]
# `(command, tree, rule)`: the rule whose message the command gets, though credentials would deny it too.
ORDER = [
    ("git reset --hard && git commit -m x", "staged", "destructive-git"),
    ("git push --force origin dirty", "sidepush", "destructive-git"),
    ("git commit -m x && git clean -fd", "staged", "destructive-git"),
    ("gh pr create --title t", "pushleak", "pr-draft"),
    ("python3 src/scripts/elcap_doctor.py --mcp x && git commit -m x", "staged", "owner-only"),
    ("~/.agent/bin/elcap doctor && git commit -m x", "staged", "launchers"),
    ("git commit -m 'update notes'", "convleak", "commit-format"),
    ("echo x > tracked.txt && git commit -m x", "srcleak", "source-edit"),
    ("git commit -m x && if", "staged", "too-complex"),
]
# `(command, tree)` with an environment change on top of each mode below.
EXITS = [("git commit -m x", "staged"), ("git commit -m x", "clean"), ("git push origin main", "pushleak"), ("git push origin main", "clean"),
         ("gh pr create --draft --repo a/b", "pushleak"), ("git push origin main && git commit -m x", "pushleak"), ("ls -la", "clean")]


def make_trees(home: Path, trees: dict[str, Path]) -> None:
    """The places the adversarial commands need beyond the hook cases'."""
    secret = SECRET.encode()
    trees["binary"] = repository(home / "binary", {})
    (trees["binary"] / "staged.bin").write_bytes(b"\x00\x01" + secret + b"\n")
    git(trees["binary"], "add", "staged.bin")
    (trees["binary"] / "raw.bin").write_bytes(b"\x00\x02" + secret + b"\n")
    trees["nul"] = repository(home / "nul", {})
    (trees["nul"] / "nul.txt").write_bytes(b"\x00".join(bytes([byte]) for byte in secret) + b"\n")
    trees["latin"] = repository(home / "latin", {})
    (trees["latin"] / "latin.txt").write_bytes(b"\xff\xfe caf\xe9\n" + secret + b"\n")
    trees["removed"] = repository(home / "removed", {})
    stage(trees["removed"], "leak.txt", SECRET + "\n")
    stage(trees["removed"], "leak.txt", "clean\n")
    trees["history"] = repository(home / "history", {})
    stage(trees["history"], "leak.txt", SECRET + "\n")
    git(trees["history"], "commit", "-qm", "leak")
    git(trees["history"], "rm", "-q", "leak.txt")
    git(trees["history"], "commit", "-qm", "remove")
    trees["tagged"] = repository(home / "tagged", {})
    git(trees["tagged"], "checkout", "-q", "-b", "leakbranch")
    stage(trees["tagged"], "leak.txt", SECRET + "\n")
    git(trees["tagged"], "commit", "-qm", "leak")
    git(trees["tagged"], "tag", "v1")
    git(trees["tagged"], "checkout", "-q", "main")
    trees["newbranch"] = repository(home / "newbranch", {})
    git(trees["newbranch"], "checkout", "-q", "-b", "topic")
    stage(trees["newbranch"], "leak.txt", SECRET + "\n")
    git(trees["newbranch"], "commit", "-qm", "leak")
    trees["outpush"] = Path(shutil.copytree(trees["newbranch"], home / "outpush", symlinks=True))
    git(trees["outpush"], "config", "remote.origin.push", "refs/heads/*:refs/heads/*")
    bare = home / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    trees["remote"] = repository(home / "remote", {})
    git(trees["remote"], "remote", "add", "origin", str(bare))
    git(trees["remote"], "push", "-q", "origin", "main")
    git(trees["remote"], "checkout", "-q", "-b", "feature")
    stage(trees["remote"], "leak.txt", SECRET + "\n")
    git(trees["remote"], "commit", "-qm", "leak")
    git(trees["remote"], "checkout", "-q", "main")
    make_more_trees(home, trees)


def make_more_trees(home: Path, trees: dict[str, Path]) -> None:
    secret = SECRET.encode()
    trees["huge"] = repository(home / "huge", {})
    stage(trees["huge"], "huge.txt", "".join(f"line {n}\n" for n in range(300000)) + SECRET + "\n")
    trees["bigfile"] = repository(home / "bigfile", {})
    (trees["bigfile"] / "big.txt").write_bytes(b"a\n" * 524288 + secret + b"\n")  # the key starts after the first MiB
    trees["bigfile2"] = repository(home / "bigfile2", {})
    (trees["bigfile2"] / "big.txt").write_bytes(secret + b"\n" + b"a\n" * 524288)
    trees["unborn"] = home / "unborn"
    trees["unborn"].mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(trees["unborn"])], check=True)
    stage(trees["unborn"], "leak.txt", SECRET + "\n")
    trees["emptydiff"] = repository(home / "emptydiff", {})
    trees["space"] = repository(home / "sp ace é", {})
    stage(trees["space"], "leak.txt", SECRET + "\n")
    trees["convleak"] = Path(shutil.copytree(trees["conventional"], home / "convleak", symlinks=True))
    stage(trees["convleak"], "leak.txt", SECRET + "\n")
    trees["srcleak"] = repository(home / "srcleak", {"tracked.txt": "one\n"})
    stage(trees["srcleak"], "leak.txt", SECRET + "\n")


def without(tool: str, root: Path) -> str:
    """PATH with `tool` hidden: a directory that holds it is replaced by links to its other entries."""
    entries = []
    for directory in filter(os.path.isdir, os.environ.get("PATH", "").split(os.pathsep)):
        if not (Path(directory) / tool).exists():
            entries.append(directory)
            continue
        shim = root / directory.strip("/").replace("/", "-")
        if not shim.is_dir():
            shim.mkdir(parents=True)
            for entry in Path(directory).iterdir():
                if entry.name != tool:
                    (shim / entry.name).symlink_to(entry)
        entries.append(str(shim))
    return os.pathsep.join(entries)


class World:
    def __init__(self, home: Path) -> None:
        self.home, self.places = home, {**parity_trees(home), "home": home, "tmp": home / "tmp"}
        self.places["tmp"].mkdir()
        make_trees(home, self.places)
        archive = subprocess.run(["git", "archive", BASE, "hooks", "src/tools.json"], cwd=ROOT, capture_output=True, check=False)
        self.old: Path | None = None
        if archive.returncode == 0:
            (home / "old").mkdir()
            subprocess.run(["tar", "-x", "-C", str(home / "old")], input=archive.stdout, check=True)
            self.old = home / "old" / "hooks"
        (home / "stub-bin").mkdir()
        (home / "stub-bin" / "gitleaks").write_text(STUB, encoding="utf-8")
        (home / "stub-bin" / "gitleaks").chmod(0o755)
        self.paths = {"stub": f"{home / 'stub-bin'}{os.pathsep}{os.environ.get('PATH', '')}", "none": without("gitleaks", home / "shims")}
        self.homes = {"stub": home, "none": home, "real": home / "real-home"}
        (home / "real-home" / ".agent" / "bin").mkdir(parents=True)
        if REAL_GITLEAKS.exists():
            (home / "real-home" / ".agent" / "bin" / "gitleaks").symlink_to(REAL_GITLEAKS)
        self.paths["real"] = self.paths["none"]
        self.base = {k: v for k, v in os.environ.items() if not k.startswith(("ELCAP_", "EL_CAPITAN_", "CURSOR_"))}
        (home / "logs").mkdir()

    def env(self, mode: str, extra: dict[str, str], log: Path) -> dict[str, str]:
        return {
            **self.base,
            **GIT_ID,
            "HOME": str(self.homes[mode]),
            "SHELL": "/bin/zsh",
            "TMPDIR": str(self.places["tmp"]),
            "GIT_CEILING_DIRECTORIES": str(self.home.parent),
            "PATH": self.paths[mode],
            "STUB_LOG": str(log),
            **extra,
        }

    def judge(self, hooks: Path, command: str, tree: str, mode: str, extra: dict[str, str], tag: str) -> tuple[dict, list[str], str]:
        """The pipeline's answer, its stderr lines and what the gitleaks stub recorded, for one command."""
        log = self.home / "logs" / f"{tag}.log"
        env = self.env(mode, extra, log)
        native, payload = fixture_for("claude-code", "pre_shell")
        event = adapters.adapter("claude-code").normalize(native, fill(payload, {"command": command, "cwd": str(self.places[tree]), "session": "s"}))
        assert event is not None
        errors: list[str] = []
        answer = elcap_hook.dispatch(event, hooks, errors, partial(subprocess.run, env=env), env)
        return answer, errors, log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    if not shutil.which("shfmt") or not shutil.which("jq"):
        pytest.skip("shfmt and jq are needed to run the guard")
    home = fixture_home()
    try:
        # the rule's git calls read the process environment (`lib/git.py`), as `elcap hook`'s do
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("GIT_CEILING_DIRECTORIES", str(home.parent))
            for key, value in GIT_ID.items():
                patch.setenv(key, value)
            built = World(home)
            if built.old is None:
                pytest.skip(f"commit {BASE} is not in this clone")
            yield built
    finally:
        shutil.rmtree(home, ignore_errors=True)


def hook_case_rows() -> list[tuple[str, str, str, dict[str, str]]]:
    """Every commit, push and `gh pr create` command of `hook_cases.py`: `(command, tree, mode, environment)`."""
    rows = [(command, tree, "stub", {}) for command, tree, *_ in [*DENY, *ALLOW, *SAYS]]
    rows += [(command, tree, "none" if tool == "gitleaks" else "stub", env) for command, tree, tool, env, _ in MISSING]
    rows += [(command, tree, "stub", env) for command, tree, env, _ in ENV]
    return [row for row in rows if any(word in row[0] for word in WORDS)]


def adversarial_rows() -> list[tuple[str, str, str, dict[str, str]]]:
    rows = [(command, tree, "stub", {}) for command, tree in ADVERSARIAL]
    for command, tree in EXITS:
        rows += [(command, tree, "stub", {"STUB_EXIT": code}) for code in ("0", "1", "2", "3", "126", "127")]
        rows += [(command, tree, "none", {})]
        rows += [(command, tree, "stub", {name: "off"}) for name in ("EL_CAPITAN_GUARD_CREDENTIALS", "EL_CAPITAN_GUARDS")]
    return rows


def mismatches(world: World, rows: list[tuple[str, str, str, dict[str, str]]], mode: str | None = None) -> tuple[list[str], int, int]:
    """The rows whose old and current pipelines differ, and how many denied and allowed (the old one's verdict)."""
    assert world.old is not None

    def one(job: tuple[int, tuple[str, str, str, dict[str, str]]]) -> tuple[str, bool]:
        index, (command, tree, row_mode, extra) = job
        command = expand(command, world.places)
        used = mode or row_mode
        old = world.judge(world.old, command, tree, used, extra, f"old{index}")  # pyright: ignore[reportArgumentType]
        new = world.judge(HOOKS, command, tree, used, extra, f"new{index}")
        if extra.get("EL_CAPITAN_GUARDS") == "off":  # the bash rule still ran gitleaks and discarded the verdict; this one skips it
            old = (old[0], old[1], new[2])
        same = "" if old == new else f"{command!r} in {tree} [{used} {extra}]:\n  old {old}\n  new {new}"
        return same, bool(old[0].get("deny"))

    with ThreadPoolExecutor(max_workers=8) as pool:
        done = list(pool.map(one, enumerate(rows)))
    denied = sum(denial for _, denial in done)
    return [text for text, _ in done if text], denied, len(done) - denied


def test_the_python_rule_judges_every_hook_case_as_the_bash_rule_did(world: World) -> None:
    """A secret in a commit or a push, the missing gitleaks, an unreadable ref or index and the off switches: one verdict."""
    rows = hook_case_rows()
    bad, denied, allowed = mismatches(world, rows)
    assert len(rows) >= 40 and denied >= 20 and allowed >= 10, (len(rows), denied, allowed)
    assert not bad, "\n".join(bad[:5])


def test_the_python_rule_judges_adversarial_commands_as_the_bash_rule_did(world: World) -> None:
    """Options, paths, trees, refs, odd files, a huge diff, gitleaks exit codes and its absence: one verdict, one gitleaks input."""
    rows = adversarial_rows()
    bad, denied, allowed = mismatches(world, rows)
    assert len(rows) >= 150 and denied >= 40 and allowed >= 40, (len(rows), denied, allowed)
    assert not bad, "\n".join(bad[:5])


@pytest.mark.skipif(not REAL_GITLEAKS.exists(), reason="~/.agent/bin/gitleaks is not installed")
def test_the_python_rule_judges_as_the_bash_rule_did_with_the_real_gitleaks(world: World) -> None:
    rows = [row for row in hook_case_rows() if row[2] == "stub" and not row[3]] + [(c, t, "stub", {}) for c, t in ADVERSARIAL[:60]]
    bad, denied, allowed = mismatches(world, rows, "real")
    assert denied >= 20 and allowed >= 10, (denied, allowed)
    assert not bad, "\n".join(bad[:5])


@pytest.mark.parametrize("command, tree, rule", ORDER)
def test_a_command_another_rule_denies_keeps_that_rules_message(world: World, command: str, tree: str, rule: str) -> None:
    """`credentials` runs last: the earlier rule's message wins, and with that rule off credentials denies the same command."""
    name = rule.upper().replace("-", "_")
    first, _, _ = world.judge(HOOKS, expand(command, world.places), tree, "stub", {}, f"order-{rule}")
    assert f"EL_CAPITAN_GUARD_{name}=off" in first.get("deny", ""), first
    second, _, _ = world.judge(HOOKS, expand(command, world.places), tree, "stub", {f"EL_CAPITAN_GUARD_{name}": "off"}, f"order-off-{rule}")
    assert rule == "too-complex" or "EL_CAPITAN_GUARD_CREDENTIALS=off" in second.get("deny", ""), second
