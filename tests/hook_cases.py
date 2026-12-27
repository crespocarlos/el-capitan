"""The case tables `test_harness_parity.py` runs through `elcap hook`, in every adapter's payload shape.

A shell case is `(command, cwd, by)`: `cwd` names a fixture tree from `test_hook_cases.fixture()`, and
`by` is the guard that must deny (deny table) or `None` (allow table). A file case is `(fields, cwd, by)` sent to the
`Write|Edit` hooks and a read case `(fields, agent, cwd, by[, review[, shape]])` to the `Read|Grep|Glob` hook. In any case `{name}` is
filled with the path of every fixture tree (`{clean}`, `{source}`, `{staged}`, ...) and of `{home}`, `{tmp}`,
`{tasks}`, `{review}` and `{spec-review}`. `PAYLOADS` are raw envelopes for the cases a command cannot express.
"""
from __future__ import annotations

SECRET = "key=AKI" + "AABCDEFGHIJKLMNOP"
WRITE_TRACKED = "python3 - <<'PY'\nfrom pathlib import Path\nPath(\"tracked.txt\").write_text(\"x\")\nPY"

DENY = [
    # Quotes, escapes and wrappers no longer hide a destructive subcommand.
    ('git "reset" --hard', "clean", "destructive-git"),
    ('git reset "--hard"', "clean", "destructive-git"),
    ("git clean -d -f", "clean", "destructive-git"),
    ("git clean --force", "clean", "destructive-git"),
    ("git push -f origin main", "clean", "destructive-git"),
    ("git push --force-with-lease --force", "clean", "destructive-git"),
    ("bash -c 'git reset --hard'", "clean", "destructive-git"),
    ('zsh -lc "cd /tmp && git clean -fdx"', "clean", "destructive-git"),
    ("git re\\set --ha\\rd", "clean", "destructive-git"),
    ("git --no-pager -c core.pager=cat -C {clean} reset --hard", "nogit", "destructive-git"),
    ("git --git-dir=/tmp/a/.git --work-tree=/tmp/x reset --hard", "clean", "destructive-git"),
    ("echo ok && GIT_TRACE=0 git push origin +main", "clean", "destructive-git"),
    ('echo "$(git reset --hard)"', "clean", "destructive-git"),
    ("git reset --hard; # " + "x" * 70000, "clean", "destructive-git"),
    ("git push --force-if-includes origin feature", "clean", "destructive-git"),
    # A shell reading its script from a heredoc, a here-string or an echo, printf or heredoc pipe runs that text.
    ("bash <<'EOF'\ngit reset --hard\nEOF", "clean", "destructive-git"),
    ("bash <<< 'git reset --hard'", "clean", "destructive-git"),
    ("cat <<EOF | sh\ngit reset --hard\nEOF", "clean", "destructive-git"),
    ("echo 'git reset --hard' | bash", "clean", "destructive-git"),
    ("printf 'git reset --hard\\n' | sudo bash -s", "clean", "destructive-git"),
    # git behind a runner, or behind a wrapper that takes an option value.
    ("timeout 10 git reset --hard", "clean", "destructive-git"),
    ("nice -n 5 git reset --hard", "clean", "destructive-git"),
    ("sudo -u me git reset --hard", "clean", "destructive-git"),
    ("echo . | xargs git clean -fdx", "clean", "destructive-git"),
    ("find . -exec git reset --hard \\;", "clean", "destructive-git"),
    # Compound commands: the shfmt tree walks into each one.
    ("case x in a) git reset --hard;; esac", "clean", "destructive-git"),
    ("f() { git clean -fdx; }; f", "clean", "destructive-git"),
    ("export A=$(git reset --hard)", "clean", "destructive-git"),
    ("for i in $(git reset --hard); do :; done", "clean", "destructive-git"),
    ("[[ -n $(git push -f) ]] && echo é", "clean", "destructive-git"),
    ("echo 'git reset --hard' | cat | bash", "clean", "destructive-git"),
    # What shfmt cannot parse, at the top or in a payload, is too complex to judge, never allowed.
    ("git reset --hard; fi", "clean", "too-complex"),
    ("bash -c 'git reset --hard; fi'", "clean", "too-complex"),
    # Quoted parentheses and a heredoc body's command substitution, as bash reads them.
    ('echo $(echo ")"; git reset --hard)', "clean", "destructive-git"),
    ("cat <<EOF\n$(git reset --hard)\nEOF", "clean", "destructive-git"),
    # More nesting characters than the parser can read (jq's 256-level limit): denied, never partly read.
    ("echo " + "$(:) " * 70, "clean", "too-complex"),
    ("true | " * 100 + "git reset --hard", "clean", "too-complex"),
    ("sh -c '" + "true | " * 100 + "git reset --hard'", "clean", "too-complex"),  # quoted: only the payload's own nesting counts
    # A `cd` into a name with a control character leaves the directory where it was, and a control
    # character inside a word or a directory never shifts the record's fields.
    ("mkdir -p $'\\037' && cd $'\\037' && git reset --hard", "clean", "destructive-git"),
    ("cd $'\\037'; git clean -fdx", "clean", "destructive-git"),
    ("mkdir -p $'q\\nq' && cd $'q\\nq' && sh -c 'git push -f'", "clean", "destructive-git"),
    ("cd $'\\037' && git commit -m x", "ctrlleak", "credentials"),
    ("git -C $'\\037' reset --hard", "clean", "destructive-git"),
    # An unquoted expansion may be empty, so a word is also read without it.
    ("${NOPE}git reset --hard", "clean", "destructive-git"),
    ("$(true)git reset --hard", "clean", "destructive-git"),
    ("`true`git reset --hard", "clean", "destructive-git"),
    ("g${NOPE}it reset --hard", "clean", "destructive-git"),
    ("git ${NOPE}reset --hard", "clean", "destructive-git"),
    ("git reset ${NOPE}--hard", "clean", "destructive-git"),
    # A shell's script: the first word after `-c` that is not an option, or stdin by name.
    ("bash -c -- 'git reset --hard'", "clean", "destructive-git"),
    ("bash -c -e 'git reset --hard'", "clean", "destructive-git"),
    ("echo 'git reset --hard' | bash /dev/stdin", "clean", "destructive-git"),
    # A `cd` target the guard cannot resolve leaves the directory where it was.
    ("cd \"$PWD\" && python3 -c \"open('tracked.txt','w')\"", "source", "source-edit"),
    # `gh pr checkout`, plain and through escapes, aliases and global options.
    ("gh pr checkout 12", "clean", "local-pr-ref"),
    ("gh pr chec\\kout 12", "clean", "local-pr-ref"),
    ("g\\h pr 'check'out 12", "clean", "local-pr-ref"),
    ("gh pr -R owner/repo checkout 12", "clean", "local-pr-ref"),
    ("gh pr --repo=owner/repo chec\\kout 12", "clean", "local-pr-ref"),
    ("echo 12 | xargs gh pr co", "clean", "local-pr-ref"),
    ("bash -c 'gh pr chec\\kout 12'", "clean", "local-pr-ref"),
    # Snippets that write a tracked file: both quoting styles, a heredoc, an absolute interpreter, a subdirectory cwd.
    ("python3 -c \"open('tracked.txt','w').write('x')\"", "source", "source-edit"),
    ("python3 -c 'open(\"tracked.txt\", \"w\").write(\"x\")'", "source", "source-edit"),
    ("node -e \"require('fs').writeFileSync('tracked.txt', 'x')\"", "source", "source-edit"),
    ("node -e 'require(\"fs\").writeFileSync(\"tracked.txt\", \"x\")'", "source", "source-edit"),
    ("perl -e 'open(my $f, \">\", \"tracked.txt\"); print $f 1'", "source", "source-edit"),
    ("perl -e \"open(F, '>tracked.txt'); print F 1\"", "source", "source-edit"),
    ("python3 <<PY\nopen('tracked.txt', 'w').write('x')\nPY", "source", "source-edit"),
    (WRITE_TRACKED, "source", "source-edit"),
    (WRITE_TRACKED.replace("python3", "/usr/bin/python3"), "source", "source-edit"),
    ("node - <<'JS'\nrequire('fs').writeFileSync(\"src/pull/handler.ts\", '')\nJS", "source", "source-edit"),
    ("cd src && python3 -c \"open('pull/handler.ts','w')\"", "source", "source-edit"),
    ("python3 -c \"open('handler.ts','w')\"", "source-sub", "source-edit"),
    # A parsed Python write target: a keyword mode, a copy's destination, a name bound to the literal; and a
    # snippet that does not parse, which keeps the broader rule (any literal naming a tracked file).
    ("python3 -c 'open(\"tracked.txt\", mode=\"a\").write(\"x\")'", "source", "source-edit"),
    ("python3 -c \"import shutil; shutil.copy('/tmp/hook-case.txt', 'tracked.txt')\"", "source", "source-edit"),
    ("python3 - <<'PY'\np = 'tracked.txt'\nopen(p, 'w').write('x')\nPY", "source", "source-edit"),
    ("python3 -c \"x = open('tracked.txt').read(); open('/tmp/hook-case-o','w').write(x\"", "source", "source-edit"),
    # Writes the parser cannot resolve fall back to the broader rule too: a loop variable, an f-string, a name
    # bound twice, and a copy run as a process.
    ("python3 -c \"for f in ['tracked.txt']: open(f, 'w')\"", "source", "source-edit"),
    ("python3 -c \"p = 'tracked.txt'; open(f'{p}', 'w')\"", "source", "source-edit"),
    ("python3 - <<'PY'\np = '/tmp/hook-case-o'\np = 'tracked.txt'\nopen(p, 'w')\nPY", "source", "source-edit"),
    ("python3 -c \"import subprocess; subprocess.run(['cp', '/tmp/hook-case.txt', 'tracked.txt'])\"", "source",
     "source-edit"),
    # The fallback's read-only positions do not reach a write: a literal under a nested call, a string or shell argv,
    # an output redirect or option, and a program or git verb outside the read-only lists.
    ("python3 - <<'PY'\nimport subprocess\nprint('x', file=open('tracked.txt','w'))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nlen(Path('tracked.txt').write_text(''))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nexec(str(\"open('tracked.txt','w').write('')\"))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport os\nos.system(\"wc -l tracked.txt; sed -i s/a/b/ tracked.txt\")\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(\"cat a > tracked.txt\", shell=True)\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['git','diff','--output','tracked.txt'])\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['cat','a'], stdout=open('tracked.txt','w'))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['git','checkout','tracked.txt'])\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['sed','-i','s/a/b/','tracked.txt'])\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['cat','-i','s/a/b/','tracked.txt'], executable='sed')\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.Popen(['cat','tracked.txt'], -1, 'sed')\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['cat','tracked.txt'], **kw)\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['cat','a'], stderr=open('tracked.txt','w'))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['git','diff','--output=tracked.txt'])\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(('git','checkout','tracked.txt'))\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport os\nos.system(\"git diff --output=tracked.txt\")\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport os\nos.system(\"dd if=a of=tracked.txt\")\nPY", "source", "source-edit"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(\"" + "".join(f"w{n} " for n in range(300)) + "> tracked.txt\", shell=True)\nPY", "source",
     "source-edit"),
    # A string with more unique words than the fallback checks is unresolvable: it denies whatever it names.
    ("python3 - <<'PY'\nimport os\nos.system(\"" + " ".join(f"w{n}" for n in range(2001)) + "\")\nPY", "source", "source-edit"),
    # Every write form, in every harness, onto a tracked file.
    ("sed -i '' 's/one/two/' tracked.txt", "source", "source-edit"),
    ("sed --in-place 's/one/two/' src/pull/handler.ts", "source", "source-edit"),
    ("perl -pi -e 's/one/two/' tracked.txt", "source", "source-edit"),
    ("echo x > tracked.txt", "source", "source-edit"),
    ("bash -c 'echo x >> src/pull/handler.ts'", "source", "source-edit"),
    ("echo x | tee tracked.txt", "source", "source-edit"),
    # A secret staged or added in the same command, and a large diff with the secret first;
    # the kept rules through `bash -c`, an interpreter path, a wrapper and `$(...)`; a secret in a commit a push or a PR
    # would publish.
    ("bash -c 'git commit -m leak'", "staged", "credentials"),
    ("/usr/bin/git commit -m leak", "staged", "credentials"),
    ("timeout 10 git commit -m leak", "staged", "credentials"),
    ('echo "$(git commit -m leak)"', "staged", "credentials"),
    ("git push origin main", "pushleak", "credentials"),
    ("gh pr create --draft --repo example/upstream", "pushleak", "credentials"),
    # A push scans what it publishes: a named branch's own commits; every local branch and tag for `--all`.
    ("git push origin dirty", "sidepush", "credentials"),
    ("git push --all origin", "sidepush", "credentials"),
    # The matching refspec, a glob, and a bare push whose config pushes more than the current branch scan every branch.
    ("git push origin :", "sidepush", "credentials"),
    ("git push origin 'refs/heads/*:refs/heads/*'", "sidepush", "credentials"),
    ("git push", "sidematch", "credentials"),
    ("git add ../leak.txt && git commit -m x", "nested-sub", "credentials"),
    ("python3 $HOME/.agent/bin/elcap tool repo-facts", "clean", "launchers"),
    ("bash -c '~/.agent/bin/elcap mem search x'", "clean", "launchers"),
    ('echo "$(~/.agent/bin/elcap tool repo-facts --field branch)"', "clean", "launchers"),
    ("python3 -m tools.elcap_tool repo-facts", "clean", "launchers"),
    ("cd ~/.agent/bin && ./elcap tool repo-facts", "clean", "launchers"),
    ("env -i FOO=1 timeout 5 ~/.agent/bin/elcap tool repo-facts", "clean", "launchers"),
    ("~/.agent/bin/elcap doctor", "clean", "launchers"),
    ("gh pr create --draft", "clean", "pr-repo"),
    ("gh pr create --title 'fix the task'", "clean", "pr-draft"),
    ("gh pr create --title '--draft'", "clean", "pr-draft"),
    ("gh pr create -- --draft", "clean", "pr-draft"),
    ("gh --hostname github.com pr create --title task", "clean", "pr-draft"),
    ("gh pr ready 12", "clean", "pr-draft"),
    ("gh pr create", "clean", "pr-draft"),  # no word after the verb: an empty argument list is still checked
    ("gh pr ready", "clean", "pr-draft"),
    # A repository whose history is Conventional Commits holds a new subject to the format: -m, a heredoc, -F.
    ('git commit -m "update the notes"', "conventional", "commit-format"),
    ("git commit -m \"$(cat <<'EOF'\nUpdate the notes\n\nWhy it changed.\nEOF\n)\"", "conventional", "commit-format"),
    ('git commit -am "fix: update the notes."', "conventional", "commit-format"),
    ("git commit -F msg.txt", "conventional", "commit-format"),
    ("git -C {conventional} commit -m 'feat: " + "x" * 70 + "'", "clean", "commit-format"),
    # Deny rules match a command's prefix and miss `git -C <tree>` and a removal resolved against the cwd: both rules
    # run in every harness, so these rows deny in Claude Code's payload too.
    ("git -C {clean} reset --hard", "nogit", "destructive-git"),
    ("git -C {clean} clean -fdx", "nogit", "destructive-git"),
    ("git -C {clean} push --force", "nogit", "destructive-git"),
    ("git add leak.txt && git commit -m add", "leaky", "credentials"),
    ("git add -A && git commit -m all", "leaky", "credentials"),
    ("git commit -am wip", "leaky", "credentials"),
    ("cd {leaky} && git add . && git commit -m dot", "clean", "credentials"),
    ("git commit -m leak", "staged", "credentials"),
    ("git -C {staged} commit -m leak", "clean", "credentials"),
    ('git commit -m "restore cd /tmp behavior"', "staged", "credentials"),
    ("git commit -m big", "bigleak", "credentials"),
    ("git commit --no-edit", "mergeleak", "credentials"),
    ("git add -A && git commit -m all", "loose", "credentials"),
    # The MCP role map is the owner's too: from the checkout, through a wrapper, abbreviated.
    ("python3 src/scripts/elcap_doctor.py --mcp docs=d1", "clean", "owner-only"),
    ("bash -c '~/.agent/bin/elcap doctor --mc=docs=d1 --allow-unregistered'", "clean", "owner-only"),
]

# Ordinary work: both guards stay silent (the harness's empty answer).
ALLOW = [
    ("git status", "clean"),
    # commit-format: a conforming subject, a reused or generated message, and a repository without the convention.
    ('git commit -m "fix(guard): read the heredoc subject" -m "body"', "conventional"),
    ("git commit -m \"$(cat <<'EOF'\nfeat: update the notes\n\nWhy it changed.\nEOF\n)\"", "conventional"),
    ("git commit --no-edit", "conventional"),
    ('git commit -m "Revert \\"fix: step 1\\""', "conventional"),
    ('git commit -m "update the notes"', "clean"),
    # A long body never denies a command: quoted text and quoted heredoc bodies are not nesting.
    ("gh issue create --title t --body \"" + "- uses \\`x\\` (see y & z | w)\n" * 100 + '"', "clean"),
    ("gh issue create --title t --body-file - <<'EOF'\n" + "- (a) & `b` | c\n" * 100 + "EOF", "clean"),
    ("sh -c : ; " * 66 + "true", "clean"),  # many string payloads are each read, never capped
    ("sh -c '" + "echo a; " * 20 + "true'", "clean"),  # a long but shallow payload fits
    ("git log --oneline -5 | head -3", "clean"),
    ("git diff main -- src/pull/handler.ts", "source"),
    ("git log main..HEAD -- src/pull/", "source"),
    ("git show HEAD:src/pull/handler.ts", "source"),
    ("python3 src/scripts/elcap_doctor.py --offline", "clean"),
    ("git checkout main", "clean"),
    ("git -c color.ui=never --no-pager log -3", "clean"),
    ("", "clean"),
    ("ls -la", "nogit"),
    ("git status", "nogit"),
    ("git log -1 && git rev-parse HEAD", "detached"),
    ("git commit -m 'large change'", "large"),
    ("git commit --no-edit", "mergeclean"),
    ("git diff --cached --stat", "large"),
    ("cat <<'EOF' > /tmp/hook-case-notes.txt\ngit reset --hard is dangerous\nEOF", "clean"),
    ("cat <<-EOF\n\tgit push --force\n\tEOF\nls", "clean"),
    ("python3 - <<'PY'\nprint(\"a; b | c\")\nPY", "source"),
    ("python3 - <<'PY'\nfrom pathlib import Path\nPath(\"/tmp/hook-case.json\").write_text(\"{}\")\nPY", "source"),
    ("cat > /tmp/hook-case.py <<'PY'\nopen('tracked.txt', 'w')\nPY", "source"),
    ('echo "a; git reset --hard | b"', "clean"),
    ("grep -n 'push --force' README.md | wc -l", "clean"),
    ('git commit -m "fix: never git push --force; use a lease"', "clean"),
    ("git push --force-with-lease origin feature", "clean"),
    ("git push --force-with-lease --force-if-includes origin feature", "clean"),
    ("git push origin HEAD", "clean"),
    # A clean branch pushed beside a local branch, on no remote, that holds a secret; a `git add` from a subdirectory.
    ("git push origin main", "sidepush"),
    ("git push", "sidepush"),
    ("git push origin --delete dirty", "sidepush"),  # a delete publishes no commit
    ("git add ../notes.txt && git commit -m x", "nested-sub"),
    ("git reset --soft HEAD~1", "clean"),
    ("git clean -n", "clean"),
    ("gh pr diff 12", "clean"),
    ("gh pr -R owner/repo view 12", "clean"),
    ('grep -n "gh" README.md', "clean"),
    ("gh pr view 12 --json headRefOid --jq .headRefOid", "clean"),
    # A jq filter with escapes inside quotes is read-only data.
    ("""gh pr view --json url,number,state --jq '"#\\(.number) (\\(.state)): \\(.url)"'""", "clean"),
    ('gh pr view --json number --jq "#\\(.number)"', "clean"),
    ("""gh pr view --json number --jq '"#" + (.number|tostring)'""", "clean"),
    ("git fetch upstream main", "clean"),
    ("git log --grep=pull/123", "clean"),
    ("bash -c 'echo hi; ls'", "clean"),
    ('sh -c "git status && git log -1"', "clean"),
    ("cd /tmp && ls", "clean"),
    ("npm test 2>&1 | tail -20", "clean"),
    ("python3 -c \"print(open('tracked.txt').read()[:10])\"", "source"),
    # A Python snippet that reads a tracked file and writes a scratch one: only the write's target counts.
    ("python3 - <<'PY'\nimport json\ndata = json.load(open(\"tracked.txt\"))\n"
     "open(\"/tmp/hook-case-out.json\", \"w\").write(json.dumps(data))\nPY", "source"),
    ("python3 -c 'import json; json.dump({}, open(\"/tmp/hook-case.json\", \"w\"))'", "source"),
    ("node -e \"console.log(require('fs').readFileSync('tracked.txt', 'utf8'))\"", "source"),
    ("perl -ne 'print if /x/' tracked.txt", "source"),
    ("jq -r '.a | .b' file.json", "clean"),
    ('rg -n "foo|bar;baz" src', "clean"),
    ("find . -name '*.py' -exec wc -l {} +", "clean"),
    ("git add notes.txt && git commit -m notes", "addable"),
    ("git commit -am wip", "source"),
    ("cd '{addable}' && git commit -m clean", "staged"),
    ('git -C "{addable}" commit -m clean', "staged"),
    ("gh pr create --draft --repo example/upstream", "clean"),
    ("gh pr create --draft --repo example/upstream --title 'fix the task'", "clean"),
    ("gh pr create --title '--draft' -d --repo example/upstream", "clean"),
    ("gh --hostname github.com pr create --draft --repo example/upstream --title task", "clean"),
    ("gh pr ready --undo", "clean"),
    ("printf '%s\\n' \"a|b;c\" | tr '|' ' '", "clean"),
    ('make -j4 build && ./bin/run --flag "x;y"', "clean"),
    ("docker ps --format '{{.Names}}' | grep api", "clean"),
    ("git worktree list && git stash list", "clean"),
    ('echo "$(git rev-parse --short HEAD)"', "clean"),
    ("while read -r f; do echo \"$f\"; done < files.txt", "clean"),
    ('for f in *.md; do wc -l "$f"; done', "clean"),
    ("export FOO=bar && echo $FOO", "clean"),
    ('"" && true', "clean"),
    ("git commit -m ''", "clean"),
    ("echo 'ls -la' | bash", "clean"),
    ("printf 'y\\n' | bash ./setup.sh", "clean"),
    ('grep -rn "git" checkout', "clean"),
    ("python3 -c \"import sys; open('/tmp/o','w').write('.'.join(sys.argv))\"", "source"),
    ("python3 -c \"import os; open('/tmp/o','w').write(str(os.listdir('src')))\"", "source"),
    ("git add -u && git commit -m x", "loose"),
    ("git add --update . && git commit -m x", "loose"),
    ("grep -n -- --mcp README.md", "clean"),
    # launchers: the repository's own dev commands and the Kibana skills' owner commands run; reading a launcher
    # is not running it.
    ("uv run --frozen elcap lint --budget", "clean"),
    ("~/.agent/bin/elcap evals-inspect latest", "clean"),
    ("~/.agent/bin/elcap --help", "clean"),
    ("cat ~/.agent/bin/elcap", "clean"),
    ("python3 evals/x.py ~/.agent/bin/elcap tool", "clean"),
    ("env FOO=1 ~/.agent/bin/elcap evals-compare runs", "clean"),
    ("rm -f /tmp/hook-case-x ~/.agent/state/hook-case.log", "clean"),
    # Shell writes to scratch (temp dirs), to a new or untracked file, and reads.
    ("echo x > {tmp}/hook-case.txt && sed -i '' 's/x/y/' {tmp}/hook-case.txt", "source"),
    ("echo x | tee /tmp/hook-case-tee.txt", "source"),
    ("cat > {tmp}/findings.json <<'EOF'\n{\"path\": \"tracked.txt\"}\nEOF", "source"),
    ("echo x > new-file.txt && echo y | tee -a new-file.txt", "source"),
    ("echo more >> notes.txt", "addable"),
    ("sed -n 1p tracked.txt > /dev/null 2>&1", "source"),
    # Review JSON naming a tracked file, and a scratch script reading one, each writing a path the parser cannot name.
    ("python3 - <<'PY'\nimport json, os\njson.dump([{\"path\": \"tracked.txt\"}], open(os.path.join(os.environ[\"TMPDIR\"], "
     "\"f.json\"), \"w\"))\nPY", "source"),
    ("python3 - <<'PY'\nimport os\nout = os.environ['TMPDIR'] + '/x.txt'\nopen(out, 'w').write(open('tracked.txt').read())\nPY", "source"),
    # An opaque snippet naming a tracked file only where nothing writes: a read-only argv, a print, a comparison.
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['wc','-l','tracked.txt'])\nPY", "source"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['git','ls-files','tracked.txt'], capture_output=True)\nPY", "source"),
    ("python3 - <<'PY'\nimport subprocess\nprint('tracked.txt')\nPY", "source"),
    ("python3 - <<'PY'\nimport subprocess\nif name == 'tracked.txt': pass\nPY", "source"),
    ("python3 - <<'PY'\nimport subprocess\nsubprocess.run(['grep','-o','x','tracked.txt'])\nPY", "source"),
    # A string's words are candidates only outside those positions.
    ("python3 - <<'PY'\nimport subprocess\nprint(\"wc -l tracked.txt\")\nPY", "source"),
]

# `(command, cwd, tool, env, by)` with `tool` missing from PATH. Without gitleaks the credentials rule denies only the
# commands it scans (a commit, a push, `gh pr create`). Without shfmt the shell guard cannot parse anything, so it denies
# (fail closed, with the install hint); no `jq` for the input lets the command through with one line on stderr.
MISSING = [
    ("git commit -m x", "clean", "gitleaks", {}, "credentials"),
    ("git push origin main", "clean", "gitleaks", {}, "credentials"),
    ("gh pr create --draft --repo example/upstream", "clean", "gitleaks", {}, "credentials"),
    ("ls -la", "clean", "gitleaks", {}, None),
    ("git status && gh pr view 1", "clean", "gitleaks", {}, None),
    ("git reset --hard", "clean", "shfmt", {}, "too-complex"),
]

# `(command, cwd, words)`: the credentials rule cannot read what the command commits or pushes, and its denial names
# the cause (git's own message, or the ref it cannot resolve).
SAYS = [
    ("git add {home}/outside.txt && git commit -m x", "nested-sub", ("outside repository", "git -C")),
    ("git push origin nosuch", "sidepush", ("'nosuch'",)),
]

# `(command, cwd, env, by)` with the hook's environment changed: the documented off switches
# (`EL_CAPITAN_GUARDS=off` silences every guard, `EL_CAPITAN_GUARD_<NAME>=off` one and no other), the
# worker's own task id (only the lock's id is exempt).
ENV = [
    ("git reset --hard", "clean", {"EL_CAPITAN_GUARDS": "off"}, None),
    ("git reset --hard", "clean", {"EL_CAPITAN_GUARD_DESTRUCTIVE_GIT": "off"}, None),
    ("git reset --hard", "clean", {"EL_CAPITAN_GUARDS": "on"}, "destructive-git"),
    ("gh pr checkout 12", "clean", {"EL_CAPITAN_GUARD_LOCAL_PR_REF": "off"}, None),
    ("gh pr ready 12", "clean", {"EL_CAPITAN_GUARD_PR_DRAFT": "off"}, None),
    ("python3 -c \"open('tracked.txt','w')\"", "source", {"EL_CAPITAN_GUARD_SOURCE_EDIT": "off"}, None),
    ("git add leak.txt && git commit -m add", "leaky", {"EL_CAPITAN_GUARD_CREDENTIALS": "off"}, None),
    ("python3 src/scripts/elcap_doctor.py --mcp docs=d1", "clean", {"EL_CAPITAN_GUARD_OWNER_ONLY": "off"}, None),
    ("~/.agent/bin/elcap tool repo-facts", "clean", {"EL_CAPITAN_GUARD_LAUNCHERS": "off"}, None),
]

# A denial a row expects from these guards must say (first) and must not say (second) these words.
MESSAGES = {
    "owner-only": (("Owner only", "own terminal"), ()),
    "launchers": (("use the elcap MCP tool",), ("manual",)),
    "pr-review-reads": (("/head/", "needs more info"), ()),
}

# `(fields, agent, cwd, by)` sent to the `Read|Grep|Glob` hook as the subagent `agent` (none: the main session). The
# fixture's ledger holds an open PR review of the `clean` checkout, its review directory `{review}`; an ended one of
# `source`; one of `staged` a later self review's start superseded; and one of `addable` started 7 hours ago, past
# `OPEN_HOURS`: a reviewer persona reads the package and `head/`, never the open review's checkout. A fifth item is the
# review directory the persona's own dispatch marker names (`{review}`, or `{spec-review}`, a spec review of the same
# checkout); without one the marker is unknown and the persona is judged as a PR review's. A sixth, `role`, writes that
# transcript's user line role-shaped (`{"role": "user", ...}`) rather than `{"type": "user", ...}`.
READS = [
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "reviewer-attack", "clean", "pr-review-reads", "{review}"),
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "reviewer-attack", "clean", None, "{spec-review}"),
    ({"tool_name": "Grep", "pattern": "x", "path": "{clean}"}, "reviewer-impact", "clean", None, "{spec-review}", "role"),
    ({"tool_name": "Grep", "pattern": "add\\(", "path": "{clean}"}, "reviewer-attack", "clean", "pr-review-reads"),
    ({"tool_name": "Grep", "pattern": "add\\("}, "reviewer-core", "clean", "pr-review-reads"),
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "reviewer-attack", "nogit", "pr-review-reads"),
    ({"tool_name": "Glob", "pattern": "{clean}/**/*.txt"}, "reviewer-impact", "nogit", "pr-review-reads"),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "reviewer-attack", "clean", "pr-review-reads"),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "reviewer-attack", "clean", None, "{spec-review}"),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "", "clean", None),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "reviewer-attack", "nogit", "pr-review-reads", "{review}"),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "reviewer-attack", "nogit", None),
    ({"tool_name": "Read", "file_path": "{review}/head/files/base.txt"}, "reviewer-attack", "clean", None),
    ({"tool_name": "Grep", "pattern": "x", "path": "{review}/head"}, "reviewer-attack", "clean", None),
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "", "clean", None),
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "reviewer-probe", "clean", None),
    ({"tool_name": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_search", "query": "add"}, "reviewer-verifier", "clean", None, "{review}"),
    ({"tool_name": "Read", "file_path": "{clean}/base.txt"}, "reviewer-verifier", "clean", "pr-review-reads", "{review}"),
    ({"tool_name": "Grep", "pattern": "x", "path": "{source}"}, "reviewer-attack", "source", None),
    ({"tool_name": "Read", "file_path": "{staged}/base.txt"}, "reviewer-attack", "staged", None),
    ({"tool_name": "Read", "file_path": "{addable}/base.txt"}, "reviewer-attack", "addable", None),
]

# Raw envelopes `(label, claude payload, cursor payload)` with no usable command.
PAYLOADS = [
    ("non-Bash tool",
     {"hook_event_name": "PreToolUse", "tool_name": "Write",
      "tool_input": {"file_path": "/tmp/x", "content": "git reset --hard"}},
     {"hook_event_name": "preToolUse", "tool_name": "Write", "tool_input": {"file_path": "/tmp/x"}}),
    ("no tool input", {"hook_event_name": "PreToolUse", "tool_name": "Bash"},
     {"hook_event_name": "beforeShellExecution"}),
    ("null command", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": None}},
     {"hook_event_name": "beforeShellExecution", "command": None}),
    ("no cwd", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git status"}},
     {"hook_event_name": "beforeShellExecution", "command": "git status"}),
]

# The skill gate, one session per sequence: each step is `(event, call, by, names)`. `call` is a shell command for
# `pre_shell` and `post_tool`, else `{"tool", "fields"[, "agent"]}`; `by` is `skill-gate` or None, and `names` the
# skills a deny must name (and every other gated skill it must not). `{cwd}` is the session's checkout; `{kibana}` a
# checkout named kibana. The home has every gated skill installed.
SKILL_GATE = [
    ("a post is denied until the skill loads, at most four times, then passes", [
        ("pre_shell", "gh pr comment 1 --body 'fixed'", "skill-gate", {"voice"}),
        ("pre_shell", "gh pr comment 1 --body 'fixed'", "skill-gate", {"voice"}),
        ("pre_shell", "gh pr comment 1 --body 'fixed'", "skill-gate", {"voice"}),
        ("pre_shell", "gh pr comment 1 --body 'fixed'", "skill-gate", {"voice"}),
        ("pre_shell", "gh pr comment 1 --body 'fixed'", None, set()),
    ]),
    ("a skill loaded after a deny lets the retry pass", [
        ("pre_shell", "gh pr comment 1 --body 'fixed'", "skill-gate", {"voice"}),
        ("post_tool", "cat ~/.agent/skills/voice/SKILL.md", None, set()),
        ("pre_shell", "gh pr comment 1 --body 'fixed'", None, set()),
    ]),
    ("a metadata edit and a read are not posts", [
        ("pre_shell", "gh pr edit 1 --add-label bug", None, set()),
        ("pre_shell", "gh pr view 1 --json body", None, set()),
        ("pre_shell", "gh api repos/o/r/pulls/1/comments", None, set()),
    ]),
    ("an API post and a GraphQL reply are posts", [
        ("pre_shell", "gh api -X POST repos/o/r/issues/1/comments -f body=hi", "skill-gate", {"voice"}),
    ]),
    ("graphql reply", [
        ("pre_shell", "gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input: {}) { comment { id } } }'", "skill-gate", {"voice"}),
    ]),
    ("a body edit is a post", [
        ("pre_shell", "gh issue edit 3 --body-file notes.md", "skill-gate", {"voice"}),
    ]),
    ("a skill read through the shell counts as loaded", [
        ("post_tool", "cat ~/.agent/skills/voice/SKILL.md", None, set()),
        ("pre_shell", "gh issue create --title t --body b", None, set()),
    ]),
]
EXPLORE = {"agent": "explore1", "agent_type": "Explore"}
# Edits and tool calls: the harnesses that map `pre_tool`. A step's `agent_type` is `general-purpose` unless it names
# one, and `config` is the session's `CLAUDE_CONFIG_DIR`: `bare` registers no server, `plugged` the code-search one
# through a plugin; without it, `~/.claude.json` registers that server.
SKILL_GATE_TOOLS = [
    ("a TypeScript edit asks for engineering and typescript four times, then passes", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/app.ts"}}, "skill-gate", {"engineering", "typescript"}),
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/app.ts"}}, "skill-gate", {"engineering", "typescript"}),
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/app.ts"}}, "skill-gate", {"engineering", "typescript"}),
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/app.ts"}}, "skill-gate", {"engineering", "typescript"}),
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/app.ts"}}, None, set()),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/evals/test_app.py", "content": "x"}}, "skill-gate", {"testing"}),
    ]),
    ("a compaction clears the loaded skills and their asks", [
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, "skill-gate", {"engineering"}),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, "skill-gate", {"engineering"}),
        ("post_tool", {"tool": "Skill", "fields": {"skill": "engineering"}}, None, set()),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, None, set()),
        ("session_start", {"source": "compact"}, None, set()),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, "skill-gate", {"engineering"}),
    ]),
    ("a resumed session keeps them", [
        ("post_tool", {"tool": "Skill", "fields": {"skill": "engineering"}}, None, set()),
        ("session_start", {"source": "resume"}, None, set()),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, None, set()),
    ]),
    ("a subagent asks for itself", [
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, "skill-gate", {"engineering"}),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}, "agent": "sub1"}, "skill-gate", {"engineering"}),
    ]),
    ("an edit outside the checkout passes", [
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "/tmp/elsewhere/a.ts", "content": "x"}}, None, set()),
    ]),
    ("the kibana skill only in a kibana checkout", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{kibana}/x.tsx"}, "cwd": "kibana"}, "skill-gate", {"engineering", "typescript", "kibana"}),
    ]),
    ("a prompt file asks for prompt-authoring", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/skills/x/SKILL.md"}}, "skill-gate", {"engineering", "prompt-authoring"}),
    ]),
    ("an AGENTS.md outside the prompt folders is a prompt file", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/src/AGENTS.md"}}, "skill-gate", {"engineering", "prompt-authoring"}),
    ]),
    ("a README or docs page asks for voice", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{cwd}/README.md"}}, "skill-gate", {"engineering", "voice"}),
    ]),
    ("a kibana.jsonc edit in a kibana checkout asks for kibana", [
        ("pre_tool", {"tool": "Edit", "fields": {"file_path": "{kibana}/kibana.jsonc"}, "cwd": "kibana"}, "skill-gate", {"engineering", "kibana"}),
    ]),
    ("the close posts replies", [
        ("pre_tool", {"tool": "mcp__elcap-ops__review_close", "fields": {"repo": "o/r", "pr": 1}}, "skill-gate", {"voice"}),
    ]),
    ("a Skill call counts as loaded", [
        ("post_tool", {"tool": "Skill", "fields": {"skill": "engineering"}}, None, set()),
        ("pre_tool", {"tool": "Write", "fields": {"file_path": "{cwd}/a.py", "content": "x"}}, None, set()),
    ]),
    ("an explorer's shell passes once it called the code index", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "cd {cwd}; grep -rn foo src"}, **EXPLORE}, "skill-gate", {"code-search"}),
        ("post_tool", {"tool": "mcp__plugin_sourcerer_sourcerer__sourcerer_code_grep", "fields": {}, **EXPLORE}, None, set()),
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE}, None, set()),
    ]),
    ("a call to another server is no code-index lookup", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE}, "skill-gate", {"code-search"}),
        ("post_tool", {"tool": "mcp__sourcerer_other__search", "fields": {}, **EXPLORE}, None, set()),
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE}, "skill-gate", {"code-search"}),
    ]),
    ("an explorer's Grep waits too, its Read does not", [
        ("pre_read", {"tool": "Read", "fields": {"file_path": "{cwd}/a.py"}, **EXPLORE}, None, set()),
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, **EXPLORE}, "skill-gate", {"code-search"}),
    ]),
    ("an explorer's second Grep passes: it has no place for the note", [
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, **EXPLORE}, "skill-gate", {"code-search"}),
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, **EXPLORE}, None, set()),
    ]),
    ("an explorer without the server's tools passes with the note, and owes nothing after it", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE}, "skill-gate", {"code-search"}),
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src  # code search unreachable"}, **EXPLORE}, None, set()),
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg bar src"}, **EXPLORE}, None, set()),
    ]),
    ("an explorer searches freely where its session's config dir registers no code-search server", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE, "config": "bare"}, None, set()),
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, **EXPLORE, "config": "bare"}, None, set()),
    ]),
    ("an explorer waits where a plugin of its session's config dir provides the server", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE, "config": "plugged"}, "skill-gate", {"code-search"}),
    ]),
    ("an explorer waits where the repository shares the server in its .mcp.json", [
        ("pre_shell", {"tool": "Bash", "fields": {"command": "rg foo src"}, **EXPLORE, "config": "bare", "cwd": "shared"}, "skill-gate", {"code-search"}),
    ]),
    ("an explorer searches freely where the repository names no code-search server", [
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, **EXPLORE, "cwd": "no-index"}, None, set()),
    ]),
    ("any other agent searches freely", [
        ("pre_shell", "grep -rn foo src", None, set()),
        ("pre_read", {"tool": "Grep", "fields": {"pattern": "foo"}, "agent": "sub1"}, None, set()),
    ]),
]
