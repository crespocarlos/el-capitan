#!/usr/bin/env python3
"""The Python `source-edit` rule (`harness.runtime.guard.source_edit`) judges every command the bash rule judged, with the same
message.

The bash rule is kept in `tests/fixtures/guard_source_edit_old/` (the rule and its helpers from `hooks/guard/shell.sh` before the
port, and `py_write_targets.py`), run through the real `hooks/lib/hook.sh` normaliser. Every command of `hook_cases.py` that
meets a source tree or is denied by `source-edit`, and the adversarial commands below, go through both from the same
working directory and HOME in a temporary world of git repositories; the verdict and the denial must be identical. This test is
a bridge for the port from bash to Python: the last pull request of the port deletes it with that fixture directory.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hook_cases import ALLOW, DENY

from harness.runtime.guard.denial import deny
from harness.runtime.guard.parse import parse
from harness.runtime.guard.source_edit import source_edit
from lib.git import GitTimeout

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "tests" / "fixtures" / "guard_source_edit_old"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
WORDS = " ".join(f"w{n}" for n in range(2001))

# `(command, directory)`: `{repo}` is a git repository with tracked and untracked files and symlinks, `{home}` the HOME (also a
# repository), `{scratch}` a directory outside any repository, `{world}` the directory holding them. A bare string runs in `{repo}`.
REDIRECTS = [
    "echo x > tracked.txt", "echo x >> tracked.txt", "echo x >| tracked.txt", "echo x &> tracked.txt", "echo x &>> tracked.txt",
    "echo x 2> tracked.txt", "echo x 2>> tracked.txt", "echo x >tracked.txt", "echo x 1>tracked.txt", "echo x >& tracked.txt",
    "echo x > untracked.txt", "echo x > new.txt", "echo x > /dev/null", "echo x 2>/dev/null >/dev/stderr", "echo x > /dev/stderr",
    "echo x 2>&1 >/dev/null", "ls > \"tracked.txt\"", "ls > 'tracked.txt'", "ls > tracked\\.txt", "ls > \"a b.txt\"", "ls > a\\ b.txt",
    "ls > $'tracked.txt'", "ls > {repo}/tracked.txt", "ls > ./tracked.txt", "ls > sub/dir/../dir/deep.txt", "ls > src/../tracked.txt",
    "cd src && ls > ../tracked.txt", "cd src; cd pull; ls > handler.ts", "(cd src && ls > pull/handler.ts)",
    "cd /tmp && ls > {repo}/tracked.txt", "cd {scratch} && ls > tracked.txt", "cd nosuch && ls > tracked.txt",
    "git -C src status > ../tracked.txt", "git -C {repo} show HEAD:tracked.txt > tracked.txt", "echo x > ~/dot.txt",
    "echo x > \"~/dot.txt\"", "echo x > $HOME/dot.txt", "echo x > ${HOME}/dot.txt", "cd ~ && echo x > dot.txt", "cd && echo x > dot.txt",
    "cd ~/ && echo x > dot.txt", "echo x > ~", "echo x > {world}/repolink/tracked.txt", "echo x > {world}/repolink/src/../tracked.txt",
    "echo x > {world}/srclink/../tracked.txt", "echo x > link-tracked", "echo x > tracked-link", "echo x > srclink/pull/handler.ts",
    "echo x > {scratch}/plain.txt", "echo x > {scratch}/../repo/tracked.txt", "echo x > nosuchdir/tracked.txt", ": > tracked.txt",
    "> tracked.txt", "cat > tracked.txt <<EOF\nx\nEOF", "cat <<EOF > tracked.txt\nx\nEOF", "echo x > untracked.txt; echo y > tracked.txt",
    "bash -c 'echo x > tracked.txt'", "sh -c \"sed -i s/a/b/ tracked.txt\"", "echo $(echo x > tracked.txt)", "eval 'echo x > tracked.txt'",
    "echo x > $(echo tracked.txt)", "{ echo x; } > tracked.txt", "(echo x) > tracked.txt", "for f in a; do echo x; done > tracked.txt",
    "if true; then echo x; fi > tracked.txt", "exec > tracked.txt", "echo x > \"${HOME}/dot.txt\"", "cd '{repo}/src' && echo x > pull/handler.ts",
    "cd \"$PWD\" && echo x > tracked.txt", "cd - && echo x > tracked.txt", "cd .. && echo x > repo/tracked.txt", "pushd src && echo x > ../tracked.txt",
    "echo x > \"weird'q.txt\"", "echo x > weird\\'q.txt", "echo x > $'nl\\nname.txt'", "echo x > \u00e9.txt", "echo x > .hidden", "echo x > 'a b.txt'",
    ("echo x > tracked.txt", "sub"), ("echo x > ../../tracked.txt", "sub"), ("echo x > handler.ts", "sub"), ("echo x > {repo}/tracked.txt", "scratch"),
    ("echo x > tracked.txt", "scratch"), ("echo x > ~/dot.txt", "scratch"), ("echo x > dot.txt", "home"), ("echo x > tracked.txt", "src"),
    ("echo x > ../tracked.txt", "src"),
]
FILTERS = [
    "echo x | tee tracked.txt", "echo x | tee -a tracked.txt", "echo x | tee -- tracked.txt", "echo x | tee untracked.txt tracked.txt",
    "echo x | tee \"a b.txt\"", "tee tracked.txt <<EOF\nx\nEOF", "tee -i tracked.txt", "echo x | tee >(cat) tracked.txt",
    "echo x | sudo tee tracked.txt", "echo x | /usr/bin/tee tracked.txt", "echo x | tee /dev/null", "echo x | tee",
    "sed -i 's/a/b/' tracked.txt", "sed -i.bak 's/a/b/' tracked.txt", "sed -i '' 's/a/b/' tracked.txt", "sed -ni 's/a/b/p' tracked.txt",
    "sed -E -i 's/a/b/' tracked.txt", "sed --in-place=.bak 's/a/b/' tracked.txt", "sed -e 's/a/b/' -i tracked.txt",
    "sed -i -e tracked.txt tracked.txt", "sed -i -f tracked.txt untracked.txt", "sed -i '-e|-f' tracked.txt untracked.txt",
    "sed -i -e -f tracked.txt untracked.txt", "sed -n p tracked.txt", "sed s/a/b/ tracked.txt > new.txt",
    "sed -i s/a/b/ tracked.txt untracked.txt", "sed -s -i p tracked.txt", "sed -ri 's/a/b/' tracked.txt", "sed -iE 's/a/b/' tracked.txt",
    "sed -xi s/a/b/ tracked.txt", "sed -i -- tracked.txt", "sed -i -- -n tracked.txt", "perl -pi -e 's/a/b/' tracked.txt",
    "perl -i.bak -pe 's/a/b/' tracked.txt", "perl -pi -e 's/a/b/' untracked.txt", "perl -p -e 's/x/y/' tracked.txt",
    "perl --in-place -e 1 tracked.txt", "sed -i 's/a/b/' ./tracked.txt", "sed -i s/a/b/ \"$PWD/tracked.txt\"", "sed -i s/a/b/ {repo}/tracked.txt",
    "sed -i s/a/b/ ~/dot.txt", "cd src/pull && sed -i s/x/y/ handler.ts", "cd src/pull && sed -i s/x/y/ ../../tracked.txt",
    "sed -i s/a/b/ link-tracked", "sed -i s/a/b/ tracked-link", "sed -i s/a/b/ nosuch.txt tracked.txt",
    "cp untracked.txt tracked.txt", "mv untracked.txt tracked.txt", "dd if=untracked.txt of=tracked.txt", "truncate -s 0 tracked.txt",
    "git checkout -- tracked.txt", "git restore tracked.txt", "install untracked.txt tracked.txt", "rm tracked.txt",
    "awk -i inplace '{}' tracked.txt", "ruby -e \"File.write('tracked.txt','x')\"",
]
PYTHON = [
    "python3 -c \"open('tracked.txt','w')\"", "python3 -c \"open('untracked.txt','w')\"", "python -c \"open('tracked.txt','wb')\"",
    "python3.11 -c \"open('tracked.txt','a')\"", "python3 -c \"open('tracked.txt','r+')\"", "python3 -c \"open('tracked.txt','x')\"",
    "python3 -c \"open('tracked.txt').read()\"", "python3 -c \"open('tracked.txt','r')\"", "python3 -c \"open(file='tracked.txt', mode='w')\"",
    "python3 -c \"import pathlib; pathlib.Path('tracked.txt').write_text('x')\"",
    "python3 -c \"from pathlib import Path; p=Path('src/pull/handler.ts'); p.write_bytes(b'')\"",
    "python3 -c \"import os; os.replace('untracked.txt','tracked.txt')\"", "python3 -c \"import os; os.rename('untracked.txt','tracked.txt')\"",
    "python3 -c \"import shutil; shutil.move('untracked.txt','tracked.txt')\"", "python3 -c \"import shutil; shutil.copy2('untracked.txt','tracked.txt')\"",
    "python3 -c \"import shutil; shutil.copyfile(src='untracked.txt', dst='tracked.txt')\"",
    "python3 -c \"import subprocess; subprocess.run(['sed','-i','s/a/b/','tracked.txt'])\"",
    "python3 -c \"import subprocess; subprocess.run('sed -i s/a/b/ tracked.txt', shell=True)\"",
    "python3 -c \"import subprocess; subprocess.run(['git','status'])\"", "python3 -c \"import os; os.system('echo hi > tracked.txt')\"",
    "python3 -c \"import os; os.system('echo hi')\"", "python3 -c \"import os; fd=os.open('tracked.txt', os.O_WRONLY)\"",
    "python3 -c \"exec('open(\\\"tracked.txt\\\",\\\"w\\\")')\"", "python3 -c \"eval(compile('1','x','eval'))\"",
    "python3 -c \"getattr(__builtins__, 'open')('tracked.txt','w')\"", "python3 -c \"__import__('shutil').copy('a','tracked.txt')\"",
    "python3 -c \"import fileinput; fileinput.input('tracked.txt', inplace=True)\"", "python3 -c \"from shutil import copy as c; c('a','tracked.txt')\"",
    "python3 -c \"o=open; o('tracked.txt','w')\"", "python3 -c \"p='tracked.txt'; open(p,'w')\"", "python3 -c \"p='tracked.txt'; p='x'; open(p,'w')\"",
    "python3 -c \"for p in ['tracked.txt']: open(p,'w')\"", "python3 -c \"open('trac'+'ked.txt','w')\"", "python3 -c \"open('tracked.txt','w'\"",
    "python3 -c \"print('tracked.txt'); open('x.txt','w')\"", "python3 -c \"with open('tracked.txt', 'w') as f: f.write('x')\"",
    "python3 -c \"import io; io.open('tracked.txt','w')\"", "python3 -c \"import codecs; codecs.open('tracked.txt','w')\"",
    "python3 -c \"from pathlib import Path; Path('tracked.txt').open('w')\"", "python3 - <<'PY'\nopen('tracked.txt','w')\nPY",
    "python3 -c \"import subprocess; subprocess.run(['cat','tracked.txt'])\"", "python3 -c \"import subprocess; subprocess.run(['tee','tracked.txt'])\"",
    "python3 -c \"x={'path':'tracked.txt'}; open('/tmp/o.json','w')\"", "python3 -c \"open('~/dot.txt','w')\"", "python3 -c \"open('$HOME/dot.txt','w')\"",
    "python3 -c 'open(\"{repo}/tracked.txt\",\"w\")'", "python3 -c \"open('tracked.txt','w')\" && echo done", "python3 -u -c \"open('tracked.txt','w')\"",
    "python3 -Wignore -c \"open('tracked.txt','w')\"", "python3 -m http.server", "python3 script.py", "env python3 -c \"open('tracked.txt','w')\"",
    "python3 -c \"open('tracked.txt','w')\" | cat", "echo \"open('tracked.txt','w')\" | python3", "python3 <<< \"open('tracked.txt','w')\"",
    "python3 -c \"x = 'a\\tb'; open('tracked.txt','w')\"", "python3 -c \"open('src/pull/handler.ts','w')\"",
    ("python3 -c \"open('handler.ts','w')\"", "sub"), "python3 -c \"open('>tracked.txt','w')\"", "python3 -c \"open('a\\ntracked.txt','w')\"",
    "python3 -c \"open('+ tracked.txt','w')\"", "python3 -c \"open('<> tracked.txt','w')\"", "python3 -c \"open('src\\x2fpull/handler.ts','w')\"",
    "python3 -c \"import os; os.system('wc -l tracked.txt')\"", "python3 -c \"import os; os.system('git diff --output=tracked.txt')\"",
    "python3 -c \"import os; os.system('" + WORDS + "')\"", "python3 -c \"import os; os.system('" + " ".join(f"w{n}" for n in range(2000)) + "')\"",
    "python3 -c \"" + "open(" * 3000 + "\"", "python3 -c \"" + "open (;" * 3000 + "\"", "python3 -c \"print(1) # open('tracked.txt', 'w')\"",
    "python3 -c \"open\t('tracked.txt','w')\"", "python3 -c \"OPEN('tracked.txt','w')\"", "python3 -c \"f'{1}'; open(f'tracked.txt','w')\"",
    "python3 -c \"p=Path('tracked.txt'); p.write_text('')\"", "python3 -c \"import sys; open(sys.argv[1],'w')\" tracked.txt",
    "python3 -c \"print('é'); open('é.txt','w')\"", "python3 -c \"open('\\ud800tracked.txt','w')\"", "python3 -c \"open('tracked.txt','w')\" \"extra\"",
]
OTHERS = [
    "node -e \"require('fs').writeFileSync('tracked.txt','x')\"", "node -e \"fs.appendFileSync('untracked.txt','x')\"",
    "node -e \"fs.createWriteStream('tracked.txt')\"", "node -e \"fs.copyFileSync('a','tracked.txt')\"", "node -e \"fs.renameSync('a','tracked.txt')\"",
    "node -e \"console.log(require('fs').readFileSync('tracked.txt'))\"", "node -p \"fs.writeFileSync('tracked.txt','x')\"",
    "nodejs -e \"fs.writeFile('tracked.txt','x',()=>{})\"", "node script.js", "node - <<'JS'\nfs.writeFileSync('src/pull/handler.ts','')\nJS",
    "node --eval \"fs.writeFileSync('tracked.txt','')\"", "node -e \"open('tracked.txt', 'w')\"",
    "node -e \"x='tracked.txt'; fs.writeFileSync(x,'')\"", "perl -e 'open(F, \">tracked.txt\")'", "perl -e 'open(F, \">>tracked.txt\")'",
    "perl -e 'open(F, \"tracked.txt\")'", "perl -E 'say 1'", "perl -le 'open F, \"> tracked.txt\"'", "perl -ne 'print' tracked.txt", "perl script.pl",
    "perl -e \"open(F,'+<tracked.txt')\"", "perl -e 'open(F, \"+>tracked.txt\")'", "perl <<'PL'\nopen(F, \">tracked.txt\");\nPL",
    "echo \"fs.writeFileSync('tracked.txt','')\" | node", "node -e \"fs.writeFileSync('src/pull/../../tracked.txt','')\"",
]
ADVERSARIAL = [*REDIRECTS, *FILTERS, *PYTHON, *OTHERS]
PLACES = {"repo": "repo", "source": "repo", "home": "home", "tmp": "scratch"}


def git(where: Path, *args: str) -> None:
    subprocess.run([*GIT, "-C", str(where), *args], check=True, capture_output=True, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


def build(world: Path) -> dict[str, Path]:
    """A repository with tracked, untracked and symlinked files, a repository as HOME, and a directory outside any."""
    repo, home, scratch = world / "repo", world / "home", world / "scratch"
    for place in (repo, home, scratch):
        place.mkdir()
    for name in ("tracked.txt", "a b.txt", "weird'q.txt", "nl\nname.txt", "\u00e9.txt", ".hidden", "sub/dir/deep.txt", "src/pull/handler.ts"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("one\n", encoding="utf-8")
    (repo / "tracked-link").symlink_to("tracked.txt")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    (repo / "untracked.txt").write_text("u\n", encoding="utf-8")
    (repo / "link-tracked").symlink_to("tracked.txt")  # an untracked link to a tracked file
    (repo / "srclink").symlink_to("src")
    (home / "dot.txt").write_text("d\n", encoding="utf-8")
    git(home, "init", "-q")
    git(home, "add", "-A")
    git(home, "commit", "-qm", "base")
    (scratch / "plain.txt").write_text("p\n", encoding="utf-8")
    (world / "repolink").symlink_to(repo)
    (world / "srclink").symlink_to(repo / "src")
    (world / "tracked.txt").write_text("w\n", encoding="utf-8")
    return {"repo": repo, "sub": repo / "src" / "pull", "src": repo / "src", "home": home, "scratch": scratch}


def commands(world: Path) -> list[tuple[str, str]]:
    """Every case as `(command, directory name)`: the verdict tables' commands that meet a source tree, then the adversarial ones."""
    rows: list[tuple[str, str]] = [(row[0], "sub" if row[1] == "source-sub" else "repo") for row in ALLOW if row[1] in ("source", "source-sub")]
    rows += [(row[0], "sub" if row[1] == "source-sub" else "repo") for row in DENY if row[1] in ("source", "source-sub") or row[2] == "source-edit"]
    rows += [(item, "repo") if isinstance(item, str) else item for item in ADVERSARIAL]

    def fill(command: str) -> str:
        return re.sub(r"\{([a-z-]+)\}", lambda found: str(world / PLACES.get(found.group(1), found.group(1))), command)

    return sorted({(fill(command), where) for command, where in rows})


def old_rule(command: str, where: Path, hooks: Path, env: dict[str, str]) -> dict:
    """The bash rule's answer: its `{"deny": ...}` line, or {}."""
    event = {"event": "pre_shell", "input": {"command": command}, "cwd": str(where), "harness": "claude-code"}
    script = str(hooks / "guard" / "shell.sh")
    done = subprocess.run(["bash", script], input=json.dumps(event), capture_output=True, text=True, env=env, timeout=120, check=True)
    return json.loads(done.stdout) if done.stdout.strip() else {}


def new_rule(command: str, where: Path, env: dict[str, str]) -> dict:
    parsed = parse(command, str(where), env)
    if parsed.unparsed:
        return deny("too-complex", f"Blocked: the guard could not parse this command {parsed.unparsed}.", command, "claude-code", env)
    message = source_edit(command, parsed, env, ROOT / "hooks")
    return deny("source-edit", message, command, "claude-code", env) if message else {}


@pytest.mark.timeout(900)  # the bash rule runs its jq normaliser and git for each command, about 0.5 s
def test_the_python_rule_judges_every_command_as_the_bash_rule_did(tmp: Path) -> None:
    """A command the Python rule judges differently from the bash rule (a missed write, or a changed message) would change what
    the port allows."""
    world = tmp / "world"
    world.mkdir()
    places = build(world)
    hooks = tmp / "old-hooks"
    shutil.copytree(ROOT / "hooks" / "lib", hooks / "lib")
    (hooks / "guard").mkdir()
    shutil.copy(OLD / "shell.sh.txt", hooks / "guard" / "shell.sh")
    shutil.copy(OLD / "py_write_targets.py.txt", hooks / "lib" / "py_write_targets.py")
    env = {"PATH": os.environ["PATH"], "HOME": str(places["home"]), "GIT_CONFIG_GLOBAL": "/dev/null"}
    cases = commands(world)

    def both(case: tuple[str, str]) -> tuple[str, dict, dict]:
        command, name = case
        return command, old_rule(command, places[name], hooks, env), new_rule(command, places[name], env)

    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(both, cases))
    differing = [f"{command!r}\n  bash:   {old}\n  python: {new}" for command, old, new in answers if old != new]
    assert not differing, "\n".join(differing)
    denied = [answer for _, answer, _ in answers if answer]
    assert len(cases) >= 300 and len(denied) >= 100 and len(cases) - len(denied) >= 80, (len(cases), len(denied))
    assert any("too many words" in answer["deny"] for answer in denied) and any("list argv" in answer["deny"] for answer in denied)


def test_a_git_read_that_times_out_denies(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bash rule's hung `git ls-files` ended in the hook's timeout, which denies; a timeout must not read as 'not tracked'."""
    (tmp / "file.txt").write_text("one\n", encoding="utf-8")

    def hang(*_args: object, **_kwargs: object) -> None:
        raise GitTimeout("git", "git ls-files did not finish in 30 s", "git", "report it")

    monkeypatch.setattr("harness.runtime.guard.source_edit.run_git", hang)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp)}
    command = "echo x > file.txt"
    message = source_edit(command, parse(command, str(tmp), env), env, ROOT / "hooks")
    assert "could not read the git index (timed out)" in message
