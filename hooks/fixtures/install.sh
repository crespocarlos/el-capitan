#!/usr/bin/env bash
# install.sh migration and idempotency, against a throwaway HOME with a legacy layout.
set -euo pipefail
exec </dev/null   # no terminal, so install asks nothing; the add-on rows below give it one
root=$(cd "$(dirname "$0")/../.." && pwd)
# One scratch directory holds every throwaway HOME and config dir, so one trap removes them all.
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
fresh_dir() { mkdir "$scratch/$1" && printf '%s' "$scratch/$1"; }
home=$(fresh_dir home)
# A config dir from the caller's environment would be installed into: only the rows below name one.
unset ELCAP_MEMORY_DIR ELCAP_JOURNAL_DIR ELCAP_TASK_DIR CLAUDE_CONFIG_DIR CLAUDE_CODE_DISABLE_AUTO_MEMORY
# Every throwaway HOME builds its venv offline, from this uv cache and interpreter (one sync warms them).
UV_CACHE_DIR=$(uv cache dir) UV_PYTHON_INSTALL_DIR=$(uv python dir)
export UV_CACHE_DIR UV_PYTHON_INSTALL_DIR
UV_PROJECT_ENVIRONMENT="$scratch/warm" uv sync --project "$root" --frozen --no-dev --managed-python --quiet
export UV_OFFLINE=1
# gitleaks on PATH, so install fetches nothing; scripts/install-bin.sh is the download it skips.
mkdir "$scratch/bin" && printf '#!/bin/sh\nexit 0\n' > "$scratch/bin/gitleaks" && chmod +x "$scratch/bin/gitleaks"
export PATH="$scratch/bin:$PATH"

# Legacy layout: real ~/.claude/agents|skills directories holding the user's own agent and skill, and the older
# ~/.cursor/rules symlink form pointing at $root/rules, and the retired Cursor plugin, which no manifest records, with an
# agent link into it.
plugin="$home/.cursor/plugins/local/el-capitan"
mkdir -p "$home/.claude/agents" "$home/.claude/skills/my-skill" "$home/.cursor/agents" "$plugin/.cursor-plugin" "$plugin/hooks"
printf '{"name": "el-capitan"}\n' > "$plugin/.cursor-plugin/plugin.json"
printf '{"version": 1, "hooks": {}}\n' > "$plugin/hooks/hooks.json"
printf -- '---\nname: my-custom-agent\n---\n' > "$home/.claude/agents/my-custom-agent.md"
printf -- '---\nname: my-skill\n---\n' > "$home/.claude/skills/my-skill/SKILL.md"
ln -s "$root/rules" "$home/.cursor/rules"
ln -s "$home/.cursor/plugins/local/el-capitan/agents/elcap-builder.md" "$home/.cursor/agents/elcap-builder.md"
printf '# Mine\n\n@AGENTS.md\n' > "$home/.claude/CLAUDE.md"
chmod 644 "$home/.claude/CLAUDE.md"
# The layout before the el-capitan skill: the orchestrator rule, imported by the block, and the renamed orchestrator skills.
mkdir -p "$home/.claude/el-capitan"
ln -s "$root/rules/elcap-orchestrator.mdc" "$home/.claude/el-capitan/elcap-orchestrator.md"
printf '\n<!-- el-capitan:imports -->\n@~/.claude/el-capitan/elcap-orchestrator.md\n<!-- /el-capitan:imports -->\n' >> "$home/.claude/CLAUDE.md"
ln -s "$root/skills/elcap-reviewer" "$home/.claude/skills/elcap-reviewer"
ln -s "$root/skills/elcap-specwriter" "$home/.claude/skills/elcap-specwriter"
# The layout before the neutral sources: a link into the checkout's `.claude/hooks/lib`, which moved to `hooks/lib`.
ln -s "$root/.claude/hooks/lib" "$home/.claude/lib"
# The retired template links, each into a checkout's `.agent/`.
mkdir -p "$home/.agent"
for f in _SPEC_TEMPLATE.md _BUG_SPEC_TEMPLATE.md _JOURNAL_TEMPLATE.md _MEMORY_TEMPLATE.md; do ln -s "$root/.agent/$f" "$home/.agent/$f"; done

# Every path under HOME with its size and mtime (`path<TAB>size<TAB>mtime`, of the entry itself, never a link's target).
snapshot() {
  python3 - "$home" <<'PY'
import os, sys
home = sys.argv[1]
for top, dirs, files in os.walk(home):
    for name in sorted(dirs + files):
        path = os.path.join(top, name)
        stat = os.lstat(path)
        print(f"{os.path.relpath(path, home)}\t{stat.st_size}\t{stat.st_mtime_ns}")
PY
}
# A dry run writes nothing in HOME. Before any venv exists it builds none (no uv cache, no CPython, no network) and
# prints one line per Python step; with the venv, it lists by path every file, link and folder the real install deletes.
# uv's cache follows HOME here, as on a user's machine: this fixture's UV_CACHE_DIR would hide a write into it.
snapshot > "$scratch/before.txt"
env -u UV_CACHE_DIR -u XDG_CACHE_HOME HOME="$home" bash "$root/install.sh" --dry-run > "$scratch/coarse.txt"
snapshot | diff "$scratch/before.txt" -
grep -q 'run --dry-run again after the first install' "$scratch/coarse.txt"
UV_PROJECT_ENVIRONMENT="$home/.agent/venv" uv sync --project "$root" --frozen --no-dev --managed-python --no-editable --quiet
snapshot > "$scratch/before.txt"
env -u UV_CACHE_DIR -u XDG_CACHE_HOME HOME="$home" bash "$root/install.sh" --dry-run > "$scratch/dry-run.txt"
snapshot | diff "$scratch/before.txt" -
HOME="$home" bash "$root/install.sh" >/dev/null
python3 - "$home" "$scratch/before.txt" "$scratch/dry-run.txt" <<'PY'
import os, re, sys
from pathlib import Path
home, dry = Path(sys.argv[1]), Path(sys.argv[3]).read_text()
before = [line.split("\t")[0] for line in Path(sys.argv[2]).read_text().splitlines()]
listed = {Path(path) for path in re.findall(r"\[dry-run\] delete (\S+)", dry)}
gone = [home / rel for rel in before if not os.path.lexists(home / rel)]
unlisted = [str(path) for path in gone if not ({path, *path.parents} & listed)]
assert gone and not unlisted, f"deleted by install but not listed by --dry-run: {unlisted}"
PY
if grep -q 'elcap-orchestrator' "$home/.claude/CLAUDE.md"; then exit 1; fi
test ! -L "$home/.claude/el-capitan/elcap-orchestrator.md" && test ! -L "$home/.claude/skills/elcap-reviewer" && test ! -L "$home/.claude/skills/elcap-specwriter"
test ! -L "$home/.claude/lib"                               # a link into a moved checkout path is retired
if compgen -G "$home/.agent/_*TEMPLATE*" >/dev/null; then exit 1; fi   # so are the template links
# Each harness's skills link into the neutral home, which links into this checkout.
test "$(readlink "$home/.claude/skills/journal-entry")" = "$home/.agent/skills/journal-entry" && test "$(readlink "$home/.agent/skills/journal-entry")" = "$root/skills/journal-entry"
test "$(readlink "$home/.agent/references")" = "$root/agents/references" && test "$(readlink "$home/.cursor/agents/references")" = "$home/.agent/references"
test -f "$home/.claude/agents/my-custom-agent.md"          # user agent stays loadable
test -L "$home/.claude/agents/elcap-builder.md" && test -f "$home/.cursor/agents/elcap-builder.md" && test ! -L "$home/.cursor/agents/elcap-builder.md"
test ! -e "$home/.cursor/plugins/local"                    # the unrecorded plugin and the folders it alone filled
# Every relative link of every installed skill and reference resolves in each harness; every skill an agent preloads is
# installed for Claude Code, and its body is in the Cursor and Codex agent files (neither preloads); an orchestrator is
# a skill, never an agent.
python3 - "$home" <<'PY'
import re, sys
from pathlib import Path
home = Path(sys.argv[1])
cursor_agents = home / ".cursor" / "agents"
assert not (home / ".claude/agents/lens-review.md").exists() and not (cursor_agents / "lens-review.md").exists()
for base in (".agent/skills", ".claude/skills", ".cursor/skills", ".agents/skills"):
    files = [*(home / base).glob("*/SKILL.md"), *(home / base).glob("*/references/*.md")]
    assert files, base
    for path in files:
        links = [link for link in re.findall(r"\]\(([^)#\s]+)", path.read_text(encoding="utf-8")) if "://" not in link and not link.startswith("mailto:")]
        missing = [link for link in links if not (path.parent / link).exists()]
        assert not missing, f"{path}: links that do not resolve: {missing}"
for agent in (home / ".claude/agents").glob("elcap-*.md"):
    listed = re.findall(r"^  - ([\w-]+)$", agent.read_text(encoding="utf-8").split("\n---\n", 1)[0], re.M)
    assert all((home / ".claude/skills" / name / "SKILL.md").is_file() for name in listed), (agent, listed)
    heads = [(home / ".claude/skills" / name / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[1].strip().splitlines()[0] for name in listed]
    for rendered in (cursor_agents / agent.name, home / ".codex/agents" / f"{agent.stem}.toml"):
        assert all(head in rendered.read_text(encoding="utf-8") for head in heads), (rendered, heads)
PY
test -f "$home/.claude/skills/my-skill/SKILL.md"           # user skill stays loadable
test ! -e "$home/.cursor/rules"                            # the old rules link is retired
test -d "$root/rules" && test ! -L "$root/rules"           # repo not linked into itself
# GNU first: GNU `stat -f` is a valid filesystem query that prints a block and exits 0, so the BSD
# spelling cannot go first. BSD stat rejects `-c` and falls through to `-f '%OLp'`.
test "$(stat -c '%a' "$home/.claude/CLAUDE.md" 2>/dev/null || stat -f '%OLp' "$home/.claude/CLAUDE.md")" = 644

# A dangling symlink the installer did not create must survive: pruning is limited to links whose
# target is inside this repo. A user's link into an unmounted volume looks exactly like a stale one.
mkdir -p "$home/.claude/hooks"
ln -s "$home/unmounted/user-hook.sh" "$home/.claude/hooks/user-owned.sh"
ln -s "$root/hooks/gone-script.sh" "$home/.claude/hooks/repo-owned.sh"
HOME="$home" bash "$root/install.sh" >/dev/null
test -L "$home/.claude/hooks/user-owned.sh"                # user link kept
test ! -e "$home/.claude/hooks/repo-owned.sh" || test ! -L "$home/.claude/hooks/repo-owned.sh"

# Second run must not duplicate hooks or lose the restored add-ons.
before=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({k:len(v) for k,v in sorted(d['hooks'].items())}))" "$home/.claude/settings.json")
HOME="$home" bash "$root/install.sh" >/dev/null
after=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({k:len(v) for k,v in sorted(d['hooks'].items())}))" "$home/.claude/settings.json")
test "$before" = "$after"
test -f "$home/.claude/agents/my-custom-agent.md"

# The narrowed allowlist with deny rules for the demoted forms and no ask rule; the sandbox only with --sandbox; the Cursor
# CLI's deny tokens added to its config when it has one.
printf '{"permissions": {"deny": ["Shell(curl)"]}}\n' > "$home/.cursor/cli-config.json"
HOME="$home" bash "$root/install.sh" --sandbox >/dev/null
python3 - "$home" <<'PY'
import json, sys
home = sys.argv[1]
settings = json.load(open(f"{home}/.claude/settings.json"))
permissions = settings["permissions"]
assert not {"Bash(git *)", "Bash(gh *)", "Bash(sed *)", "Bash(cp *)", "Bash(mv *)", "Bash(curl *)", "Bash(source *)"} & set(permissions["allow"])
assert permissions["deny"] == ["Bash(gh pr checkout*)", "Bash(gh pr co *)"] and "ask" not in permissions
assert settings["sandbox"] == {"enabled": True}
deny = json.load(open(f"{home}/.cursor/cli-config.json"))["permissions"]["deny"]
assert "Shell(curl)" in deny and "Shell(git:reset --hard*)" in deny, deny
PY

# A user hook in an event this installer also uses must survive the merge.
python3 - "$home/.claude/settings.json" <<'PY'
import json, sys
path = sys.argv[1]
data = json.load(open(path))
data.setdefault("hooks", {}).setdefault("Stop", []).append(
    {"hooks": [{"type": "command", "command": "bash \"$HOME/my-own-stop-hook.sh\""}]})
json.dump(data, open(path, "w"), indent=2)
PY
HOME="$home" bash "$root/install.sh" >/dev/null
grep -q 'my-own-stop-hook.sh' "$home/.claude/settings.json"

# A retired hook in an event the template no longer has is dropped too, with the event left empty.
python3 - "$home/.claude/settings.json" "$home/.cursor/hooks.json" <<'PY'
import json, os, sys
for path, entry in zip(sys.argv[1:], ({"hooks": [{"type": "command", "command": "bash \"$HOME/.claude/hooks/session-event.sh\" end"}]},
                                      {"command": "bash \"$HOME/.claude/hooks/session-event.sh\" end"})):
    data = json.load(open(path)) if os.path.exists(path) else {"version": 1, "hooks": {"stop": [{"command": "bash mine.sh"}]}}
    data["hooks"]["SessionEnd" if "settings" in path else "sessionEnd"] = [entry]
    json.dump(data, open(path, "w"), indent=2)
PY
HOME="$home" bash "$root/install.sh" >/dev/null
if grep -qe 'session-event.sh' -e '"SessionEnd"' -e '"sessionEnd"' "$home/.claude/settings.json" "$home/.cursor/hooks.json"; then exit 1; fi

# A skill deleted from the repo leaves no folder behind, not even one holding its dangling reference links.
mkdir -p "$home/.cursor/skills/elcap-gone/references"
ln -s "$root/skills/elcap-gone/SKILL.md" "$home/.cursor/skills/elcap-gone/SKILL.md"
ln -s "$root/skills/elcap-gone/references/policy.md" "$home/.cursor/skills/elcap-gone/references/policy.md"
HOME="$home" bash "$root/install.sh" >/dev/null
test ! -e "$home/.cursor/skills/elcap-gone"
# The earlier per-command launchers (`crew-*.py`, `elcap-*.py`): their links in ~/.agent/bin go, and a settings
# registration of `crew-hook.py` or `elcap-hook.py`, and an MCP registration of `elcap-mcp.py`, are replaced by
# `elcap hook` and `elcap mcp <server>`.
ln -s "$home/.agent/venv/bin/crew-mem.py" "$home/.agent/bin/crew-mem.py"
ln -s "$home/.agent/venv/bin/elcap-mem.py" "$home/.agent/bin/elcap-mem.py"
python3 - "$home" <<'PY'
import json, os, sys
path = f"{sys.argv[1]}/.claude/settings.json"
data = json.load(open(path))
for old in ("crew-hook.py", "elcap-hook.py"):
    data["hooks"].setdefault("SessionStart", []).append({"hooks": [{"type": "command", "command": f"\"$HOME/.agent/bin/{old}\" claude-code SessionStart"}]})
json.dump(data, open(path, "w"), indent=2)
path = f"{sys.argv[1]}/.claude.json"
data = json.load(open(path)) if os.path.exists(path) else {}
data.setdefault("mcpServers", {})["elcap"] = {"command": f"{sys.argv[1]}/.agent/bin/elcap-mcp.py", "args": ["elcap"]}
json.dump(data, open(path, "w"), indent=2)
PY
HOME="$home" bash "$root/install.sh" >/dev/null
test ! -L "$home/.agent/bin/crew-mem.py" && test ! -L "$home/.agent/bin/elcap-mem.py"
if grep -qE '(crew|elcap)-hook.py' "$home/.claude/settings.json"; then exit 1; fi
grep -qE 'bin/elcap[\\]?" hook claude-code' "$home/.claude/settings.json"
python3 - "$home" <<'PY'
import json, sys
server = json.load(open(f"{sys.argv[1]}/.claude.json"))["mcpServers"]["elcap"]
assert server["command"].endswith("/.agent/bin/elcap") and server["args"] == ["mcp", "elcap"], server
PY
test "$(ls "$home/.agent/bin" | grep -c '\.py$')" -eq 0
# References moved out of a live skill: the stale links go at any depth and in names with spaces, with the
# folders they alone filled; the user's file beside one and the user's own empty folder stay.
refs="$home/.cursor/skills/plan-style/references"
mkdir -p "$refs/old notes/deep" "$refs/drafts"
ln -s "$root/skills/plan-style/references/x.md" "$refs/x.md"
ln -s "$root/skills/plan-style/references/old notes/deep/y z.md" "$refs/old notes/deep/y z.md"
printf 'mine\n' > "$refs/mine.md"
HOME="$home" bash "$root/install.sh" >/dev/null
test ! -L "$refs/x.md" && test ! -e "$refs/old notes" && test -f "$refs/mine.md" && test -d "$refs/drafts"
test -L "$refs/plan-template.md"
rm -r "$refs/mine.md" "$refs/drafts"

# The add-ons in addon/: with no terminal and no recorded answer they stay out; in a terminal install asks, Enter keeps
# the last answer (no at first), a typo asks again, and a no takes them out.
answer() {  # $1 the lines typed, $2 the default the question shows; prints what install printed
  HOME="$home" python3 - "$root/install.sh" "$1" "$2" <<'PY'
import os, pty, sys
script, typed, default = sys.argv[1:]
child, terminal = pty.fork()
if child == 0:
    os.execvp("bash", ["bash", script])
os.write(terminal, typed.encode())
shown = b""
while True:
    try:
        chunk = os.read(terminal, 4096)
    except OSError:  # Linux reports the closed terminal as an error
        break
    if not chunk:
        break
    shown += chunk
assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 0, shown.decode()
assert f"Install them too? [{default}]" in shown.decode(), shown.decode()
PY
}
e2e="$home/.claude/skills/e2e"
test ! -L "$e2e"
answer $'\n' y/N && test ! -L "$e2e"
answer $'maybe\ny\n' y/N && test -L "$e2e" && grep -q 'el-capitan/owner.md' "$home/.claude/CLAUDE.md"
answer $'\n' Y/n && test -L "$e2e"
HOME="$home" bash "$root/install.sh" >/dev/null && test -L "$e2e"   # nobody to ask: the yes stands
# A Telegram bot is there now: install also asks about phone alerts, once, and never without a terminal.
bot="$home/.claude/channels/telegram"
mkdir -p "$bot" && echo 'TELEGRAM_BOT_TOKEN=x' > "$bot/.env" && echo '{"allowFrom": ["1"]}' > "$bot/access.json"
HOME="$home" bash "$root/install.sh" >/dev/null && test ! -e "$home/.agent/config.json"
answer $'n\ny\nn\ny\nn\n' Y/n && test ! -L "$e2e"
python3 - "$home/.agent/config.json" <<'PY'
import json, sys
alerts = json.load(open(sys.argv[1]))["alerts"]
assert alerts == {"to": {"telegram": "~/.claude/channels/telegram"}, "from": ["~/.codex"]}, alerts
PY
echo '{"alerts": {"to": {}, "from": []}}' > "$home/.agent/config.json"   # a no is kept, and install says how to undo it
HOME="$home" bash "$root/install.sh" | grep 'Phone alerts do not use Telegram' >/dev/null
rm -r "$home/.claude/channels" "$home/.agent/config.json"
if grep -q 'el-capitan/owner.md' "$home/.claude/CLAUDE.md"; then exit 1; fi

# Merge scripts: idempotent, preserve foreign hooks, and fail loudly on bad input.
counts() {
  python3 - "$1" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
print(json.dumps({k: len(v) for k, v in sorted(data["hooks"].items())}))
PY
}
"$home/.agent/venv/bin/python" -m harness.install.harness_install show claude-code .claude/settings.json "$home" "$root" > "$home/fragment.json"
cp "$home/fragment.json" "$home/merge.json"
"$home/.agent/venv/bin/python" -m harness.install.merge_claude_settings "$home/fragment.json" "$home/merge.json" >/dev/null
first=$(counts "$home/merge.json")
"$home/.agent/venv/bin/python" -m harness.install.merge_claude_settings "$home/fragment.json" "$home/merge.json" >/dev/null
test "$first" = "$(counts "$home/merge.json")"

# A hook this repository retired must be removed from an existing install: the guard files fail
# closed, so a leftover registration would deny every command once its script is gone. A user hook that
# merely shares a retired file name must survive — the match is the managed path, not the basename.
python3 - "$home/merge.json" <<'PY'
import json, sys
path = sys.argv[1]
data = json.load(open(path))
data["hooks"].setdefault("PreToolUse", []).append({"hooks": [
    {"type": "command", "command": "bash \"$HOME/.claude/hooks/block-destructive-git.sh\""},
    {"type": "command", "command": "bash \"$HOME/myhooks/session-start.sh\""},
    {"type": "command", "command": "bash \"$HOME/.claude/hooks/my-own-hook.sh\""}]})
json.dump(data, open(path, "w"), indent=2)
PY
"$home/.agent/venv/bin/python" -m harness.install.merge_claude_settings "$home/fragment.json" "$home/merge.json" >/dev/null
if grep -q 'block-destructive-git.sh' "$home/merge.json"; then exit 1; fi
grep -q 'myhooks/session-start.sh' "$home/merge.json"
grep -q 'my-own-hook.sh' "$home/merge.json"
python3 - "$home/merge.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
commands = [h["command"] for entries in data["hooks"].values() for e in entries for h in e.get("hooks", [])]
assert any("elcap\" hook claude-code PreToolUse" in c for c in commands), "the PreToolUse entry point is not registered"
assert any("elcap\" hook claude-code SessionStart" in c for c in commands), "the SessionStart entry point is not registered"
PY
printf '{bad' > "$home/broken.json"
if "$home/.agent/venv/bin/python" -m harness.install.merge_claude_settings "$home/fragment.json" "$home/broken.json" >/dev/null 2>&1; then exit 1; fi
test "$(cat "$home/broken.json")" = '{bad'

# Dry-run must change nothing, over an install.
snapshot > "$scratch/before.txt"
env -u UV_CACHE_DIR -u XDG_CACHE_HOME HOME="$home" bash "$root/install.sh" --dry-run >/dev/null
snapshot | diff "$scratch/before.txt" -

# Uninstall round trip: a HOME holding the user's own CLAUDE.md, settings, Cursor hooks and agent is
# installed into and uninstalled from, and equals its snapshot again, except ~/.agent (data that stays)
# and the settings backup the merge wrote. `--uninstall --dry-run` changes nothing. The user's rule
# `Bash(git *)` and SessionStart hook equal template entries, and survive: uninstall removes only what
# install recorded as added. `Bash(ls:*)` is the legacy spelling of the template's `Bash(ls *)`: install
# keeps the user's spelling, adds no second rule, and records nothing for it.
round=$(fresh_dir round)
mkdir -p "$round/.claude" "$round/.cursor/agents"
printf '# Mine\n\n@AGENTS.md\n' > "$round/.claude/CLAUDE.md"
printf -- '---\nname: mine\n---\n' > "$round/.cursor/agents/mine.md"
ln -s "$round/unmounted/hook.sh" "$round/.cursor/agents/dangling.md"
python3 - "$round" <<'PY'
import json, sys
home = sys.argv[1]
reconcile = {"type": "command", "command": "\"$HOME/.agent/bin/elcap\" hook claude-code SessionStart"}
for path, data in ((f"{home}/.claude/settings.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "bash mine.sh"}]}],
                                                                 "SessionStart": [{"hooks": [reconcile]}]},
                                                       "permissions": {"allow": ["Bash(my-own *)", "Bash(git *)", "Bash(ls:*)"]}}),
                   (f"{home}/.cursor/hooks.json", {"version": 1, "hooks": {"stop": [{"command": "bash mine.sh"}]}})):
    with open(path, "w") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
PY
tree_state() {
  (cd "$1" && find . ! -path './Library*' ! -path './.agent' ! -path './.agent/*' ! -name '*.json.bak.*' | sort | while IFS= read -r p; do
    if [ -L "$p" ]; then echo "$p -> $(readlink "$p")"; elif [ -f "$p" ]; then echo "$p $(cksum < "$p")"; else echo "$p/"; fi
  done)
}
pristine=$(tree_state "$round")
mode() { stat -c '%a' "$1" 2>/dev/null || stat -f '%OLp' "$1"; }
settings_mode=$(mode "$round/.claude/settings.json")
HOME="$round" bash "$root/install.sh" >/dev/null
grep -q '"Bash(ls:\*)"' "$round/.claude/settings.json"
if grep -q '"Bash(ls \*)"' "$round/.claude/settings.json"; then exit 1; fi
# The record-keeping hooks are merged (and, by the pristine check below, removed again by uninstall).
python3 - "$round" <<'PY'
import json, sys
home = sys.argv[1]
claude, cursor = json.load(open(f"{home}/.claude/settings.json"))["hooks"], json.load(open(f"{home}/.cursor/hooks.json"))["hooks"]
def has(entries, command, matcher=None):
    return any(command in hook.get("command", "") and (matcher is None or entry.get("matcher") == matcher)
               for entry in entries for hook in entry.get("hooks", [entry]))
assert has(claude["PostToolUse"], "elcap\" hook claude-code PostToolUse", "Bash|Write|Edit|Skill|mcp__.*sourcerer.*") and has(claude["SubagentStop"], "elcap\" hook claude-code SubagentStop")
assert has(cursor["subagentStop"], "elcap\" hook cursor subagentStop") and has(cursor["stop"], "bash mine.sh")
PY
installed=$(tree_state "$round")
HOME="$round" bash "$root/install.sh" --uninstall --dry-run >/dev/null
test "$installed" = "$(tree_state "$round")"
HOME="$round" bash "$root/install.sh" --uninstall >/dev/null
test "$pristine" = "$(tree_state "$round")"
test "$settings_mode" = "$(mode "$round/.claude/settings.json")"   # the file keeps its mode
test -d "$round/.agent/memory"                              # data stays

# Uninstall unregisters before it deletes. An unreadable settings file stops it before any change; odd but
# valid shapes are skipped with a warning.
odd=$(fresh_dir odd)
HOME="$odd" bash "$root/install.sh" >/dev/null
links=$(find "$odd" -type l | wc -l | tr -d ' ')
cp "$odd/.claude/settings.json" "$odd/settings.good"
printf '{bad' > "$odd/.claude/settings.json"
if HOME="$odd" bash "$root/install.sh" --uninstall >/dev/null 2>&1; then exit 1; fi
test "$links" = "$(find "$odd" -type l | wc -l | tr -d ' ')"
python3 - "$odd" <<'PY'
import json, sys
home = sys.argv[1]
claude = json.load(open(f"{home}/settings.good"))
claude["hooks"]["SubagentStop"] = {"x": 1}
claude["hooks"]["PreToolUse"].append("a string")
json.dump(claude, open(f"{home}/.claude/settings.json", "w"))
PY
HOME="$odd" bash "$root/install.sh" --uninstall > "$odd/out"
grep -q 'warning: ~/.claude/settings.json: hooks.SubagentStop is not a list' "$odd/out"
python3 -c 'import json, sys; assert json.load(open(sys.argv[1]))["hooks"]["SubagentStop"] == {"x": 1}' "$odd/.claude/settings.json"

# A settings.json that is a link (dotfiles) keeps its link; a rule install added that the template has
# since dropped is named when it goes.
linked=$(fresh_dir linked)
mkdir -p "$linked/.claude" "$linked/dotfiles"
ln -s "$linked/dotfiles/settings.json" "$linked/.claude/settings.json"
HOME="$linked" bash "$root/install.sh" >/dev/null
python3 - "$linked" <<'PY'
import json, sys
home = sys.argv[1]
for path, change in ((f"{home}/.agent/install-manifest.json", lambda d: d["claude_settings"]["rules"]["allow"].append("Bash(retired-tool *)")),
                     (f"{home}/.claude/settings.json", lambda d: d["permissions"]["allow"].append("Bash(retired-tool *)"))):
    data = json.load(open(path))
    change(data)
    json.dump(data, open(path, "w"))
PY
HOME="$linked" bash "$root/install.sh" --uninstall > "$linked/out"
grep -q 'no longer has: Bash(retired-tool \*)' "$linked/out"
test -L "$linked/.claude/settings.json" && test "$(cat "$linked/dotfiles/settings.json")" = '{}'

# A rule an earlier install added and the template dropped (the old SPEC.md ask rules) goes on the next install,
# and the manifest forgets it; the user's own ask rule, never recorded, stays through install and uninstall.
retire=$(fresh_dir retire)
HOME="$retire" bash "$root/install.sh" >/dev/null
python3 - "$retire" <<'PY'
import json, sys
home = sys.argv[1]
old = ["Write(~/.agent/tasks/*/SPEC.md)", "Edit(~/.agent/tasks/*/SPEC.md)"]
for path, change in ((f"{home}/.agent/install-manifest.json", lambda d: d["claude_settings"].setdefault("rules", {}).__setitem__("ask", list(old))),
                     (f"{home}/.claude/settings.json", lambda d: d["permissions"].__setitem__("ask", old + ["Edit(~/my/**)"]))):
    data = json.load(open(path))
    change(data)
    json.dump(data, open(path, "w"))
PY
HOME="$retire" bash "$root/install.sh" >/dev/null
python3 - "$retire" <<'PY'
import json, sys
home = sys.argv[1]
ask = json.load(open(f"{home}/.claude/settings.json"))["permissions"].get("ask")
assert ask == ["Edit(~/my/**)"], ask
recorded = json.load(open(f"{home}/.agent/install-manifest.json"))["claude_settings"].get("rules", {})
assert not recorded.get("ask"), recorded
PY
HOME="$retire" bash "$root/install.sh" --uninstall >/dev/null
python3 -c 'import json, sys; p = json.load(open(sys.argv[1]))["permissions"]; assert p == {"ask": ["Edit(~/my/**)"]}, p' "$retire/.claude/settings.json"

# Other Claude config dirs, from $CLAUDE_CONFIG_DIR and two --claude-config-dir: each gets the settings
# merge and the el-capitan agents and skills, never a CLAUDE.md block. What is the user's is kept and named: a real
# `agents` dir with its own agent and a link under an el-capitan agent's name, a `skills` link into dotfiles, a real
# `skills` dir with `synced` and a link under an el-capitan skill's name. A later plain run covers the recorded
# dirs and drops one that is gone; uninstall restores every dir and removes the one install created.
two=$(fresh_dir two)
cfg=$(fresh_dir cfg)
c2=$(fresh_dir c2)
mkdir -p "$cfg/agents" "$cfg/dotfiles/skills/mine" "$c2/skills/synced" "$c2/mine"
printf -- '---\nname: myagent\n---\n' > "$cfg/agents/myagent.md"
printf -- '---\nname: elcap-builder\n---\nMINE\n' > "$cfg/dotfiles/my-builder.md"
ln -s "$cfg/dotfiles/my-builder.md" "$cfg/agents/elcap-builder.md"
ln -s "$cfg/dotfiles/skills" "$cfg/skills"
printf -- '---\nname: synced\n---\n' > "$c2/skills/synced/SKILL.md"
ln -s "$c2/mine" "$c2/skills/repo-memory"
python3 -c 'import json, sys; open(sys.argv[1], "w").write(json.dumps({"permissions": {"allow": ["Bash(mine *)"], "additionalDirectories": ["~/mine"]}}, indent=2) + "\n")' "$cfg/settings.json"
pristine_two=$(tree_state "$two")
pristine_cfg=$(tree_state "$cfg")
pristine_c2=$(tree_state "$c2")
ln -s "$two/.cursor/skills/journal-entry" "$c2/skills/journal-entry"   # an earlier layout's link: repointed, and uninstall takes it
CLAUDE_CONFIG_DIR="$cfg" HOME="$two" bash "$root/install.sh" --claude-config-dir "$two/c1" --claude-config-dir "$c2" > "$two.out"
for dir in "$two/.claude" "$cfg" "$two/c1" "$c2"; do grep -q 'claude-code PreToolUse' "$dir/settings.json"; done
# Each other config dir reads its MCP servers from its own .claude.json; ~/.claude's are in ~/.claude.json.
for file in "$two/.claude.json" "$cfg/.claude.json" "$two/c1/.claude.json" "$c2/.claude.json"; do
  python3 -c 'import json, sys; assert set(json.load(open(sys.argv[1]))["mcpServers"]) == {"elcap", "elcap-ops"}' "$file"
done
test ! -e "$two/.claude/.claude.json"
grep -q 'Bash(mine \*)' "$cfg/settings.json"
# The task directory is merged beside the user's own directory, as an absolute path under HOME, with its
# Edit rule; the pristine check after uninstall below proves both come out again and the user's `~/mine` stays.
python3 - "$cfg/settings.json" "$two" <<'PY'
import json, sys
permissions = json.load(open(sys.argv[1]))["permissions"]
assert permissions["additionalDirectories"] == ["~/mine", f"{sys.argv[2]}/.agent/reviews"], permissions
PY
# The blocks go into ~/.claude/CLAUDE.md only: Claude Code reads the user CLAUDE.md from there.
grep -q 'el-capitan:imports' "$two/.claude/CLAUDE.md" && test ! -e "$cfg/CLAUDE.md" && test ! -e "$c2/CLAUDE.md"
test "$(readlink "$two/c1/agents")" = "$two/.claude/agents" && test "$(readlink "$two/c1/skills")" = "$two/.claude/skills"
test -f "$cfg/agents/myagent.md" && test "$(readlink "$cfg/agents/elcap-builder.md")" = "$cfg/dotfiles/my-builder.md"
test "$(readlink "$cfg/agents/pr-resolver.md")" = "$two/.claude/agents/pr-resolver.md"
test "$(readlink "$cfg/skills")" = "$cfg/dotfiles/skills" && test ! -e "$cfg/dotfiles/skills/repo-memory"
test "$(readlink "$c2/skills/repo-memory")" = "$c2/mine" && test -f "$c2/skills/synced/SKILL.md"
test "$(readlink "$c2/skills/commit")" = "$two/.claude/skills/commit" && test "$(readlink "$c2/agents")" = "$two/.claude/agents"
test "$(readlink "$c2/skills/journal-entry")" = "$two/.claude/skills/journal-entry" && test "$(readlink "$c2/skills/lens-review")" = "$two/.claude/skills/lens-review"
if grep -q "kept $c2/skills/journal-entry" "$two.out"; then exit 1; fi
grep -q "kept $cfg/agents/elcap-builder.md" "$two.out" && grep -q "kept $cfg/skills" "$two.out"
grep -q "kept $c2/skills/repo-memory" "$two.out"
rm -r "$two/c1"
rm "$c2/settings.json"
HOME="$two" bash "$root/install.sh" > "$two.out"
grep -q "dropped $two/c1" "$two.out" && test ! -e "$two/c1"
grep -qE 'elcap[\\]?" hook' "$c2/settings.json" && grep -qE 'elcap[\\]?" hook' "$cfg/settings.json"
if HOME="$two" bash "$root/install.sh" --uninstall --claude-config-dir "$c2" >/dev/null 2>&1; then exit 1; fi
rm -f "$two"/.claude/*.bak.*   # the second run's backups stay by design and keep the dirs
HOME="$two" bash "$root/install.sh" --uninstall >/dev/null
test "$pristine_two" = "$(tree_state "$two")"
test "$pristine_cfg" = "$(tree_state "$cfg")"
test "$pristine_c2" = "$(tree_state "$c2")"

# Auto-memory goes off only after the move: an entry to import and one for review keep the key out and
# print both ways forward; with none left, `autoMemoryEnabled: false` is written. (Keeping a user's value and
# removing the key on uninstall are the merger's: test_install_blocks.py `test_settings_merge`.)
mem=$(fresh_dir mem)
# Neither the claude-code manifest nor the checkout's project settings carries the key itself.
if grep -q autoMemoryEnabled "$root/src/harness/targets/claude-code.json" "$root/.claude/settings.json"; then exit 1; fi
# The checkout's project settings register no hooks, so neither harness loads a second copy of them.
python3 -c 'import json, sys; assert "hooks" not in json.load(open(sys.argv[1]))' "$root/.claude/settings.json"
auto_memory() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("autoMemoryEnabled"))' "$1"; }
folder=$(printf '%s' "$mem" | tr -c 'A-Za-z0-9' '-')
mkdir -p "$mem/.claude/projects/$folder/memory" "$mem/.claude/projects/-gone/memory"
printf -- '---\ntype: feedback\n---\nA lesson.\n' > "$mem/.claude/projects/$folder/memory/feedback_lesson.md"
printf -- '---\ntype: feedback\n---\nAnother lesson.\n' > "$mem/.claude/projects/-gone/memory/feedback_gone.md"
HOME="$mem" bash "$root/install.sh" > "$mem/out"
grep -q "Run ~/.agent/bin/elcap mem import-claude --config-dir $mem/.claude," "$mem/out"
grep -q "for your review: 1" "$mem/out"
test "$(auto_memory "$mem/.claude/settings.json")" = None
rm -r "$mem/.claude/projects"
HOME="$mem" bash "$root/install.sh" > "$mem/out"
test "$(auto_memory "$mem/.claude/settings.json")" = False
if grep -q 'import-claude' "$mem/out"; then exit 1; fi

# Preflight and the README `bash -c "$(curl ...)"` form: an empty cwd, a fake HOME, no checkout next
# to the script, and no network (the clone reads a local copy of this tree).
bare=$(fresh_dir bare)
bash_bin=$(command -v bash)
script=$(cat "$root/install.sh")
mkdir -p "$bare/cwd" "$bare/nogh"
for tool in python3 git dirname basename cat mkdir; do ln -s "$(command -v "$tool")" "$bare/nogh/$tool"; done
# macOS's system python3 writes its bytecode cache under ~/Library/Caches on any run; that is the
# interpreter, not the installer.
snapshot() { (cd "$1" && find . ! -path './Library*' | sort); }
refuses() {  # $1 fake HOME, $2 PATH, $3 expected text, then the command after `bash`
  local fake="$1" path="$2" expected="$3" before
  shift 3
  mkdir -p "$fake"
  before=$(snapshot "$fake")
  if (cd "$bare/cwd" && HOME="$fake" PATH="$path" "$bash_bin" "$@" >/dev/null 2>"$bare/err"); then exit 1; fi
  grep -q "$expected" "$bare/err"
  test "$(wc -l < "$bare/err" | tr -d ' ')" = 1           # one line
  test "$before" = "$(snapshot "$fake")"                  # nothing written
  test -z "$(ls -A "$bare/cwd")"
}
refuses "$bare/h1" "$bare/nogh" 'missing: gh uv' -c "$script"
refuses "$bare/h2" "$bare/nogh" 'missing: gh uv' "$root/install.sh"
mkdir -p "$bare/h4/el-capitan" && touch "$bare/h4/el-capitan/notes.txt"
refuses "$bare/h4" "$PATH" 'not an el-capitan checkout' -c "$script"
(cd "$bare/cwd" && HOME="$bare/h5" EL_CAPITAN_REPO_URL="file://$bare/missing" "$bash_bin" -c "$script" >/dev/null 2>&1) && exit 1
test ! -e "$bare/h5/el-capitan" && test ! -e "$bare/h5/.agent"

# A clone of this tree, working-tree changes included, stands in for GitHub.
python3 - "$root" "$bare/src" <<'PY'
import os, shutil, subprocess, sys
root, dest = sys.argv[1], sys.argv[2]
names = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"], check=True, capture_output=True, text=True).stdout.split("\0")
for name in filter(None, names):
    source = os.path.join(root, name)
    if os.path.lexists(source):
        os.makedirs(os.path.dirname(os.path.join(dest, name)), exist_ok=True)
        shutil.copy2(source, os.path.join(dest, name), follow_symlinks=False)
PY
git -C "$bare/src" init -q
git -C "$bare/src" add -A
git -C "$bare/src" -c user.name=fixture -c user.email=fixture@example.invalid -c commit.gpgsign=false commit -qm tree --no-verify
(cd "$bare/cwd" && HOME="$bare/h6" EL_CAPITAN_REPO_URL="file://$bare/src" "$bash_bin" -c "$script" > "$bare/out")
test -f "$bare/h6/el-capitan/install.sh"
# The launchers run on the venv's uv-managed CPython 3.12+, which holds its own copy of the clone's package.
case "$(readlink "$bare/h6/.agent/bin/elcap")" in "$bare/h6/.agent/venv/bin/"*) ;; *) exit 1 ;; esac
"$bare/h6/.agent/bin/elcap" mem --help >/dev/null
"$bare/h6/.agent/venv/bin/python" -c 'import sys, core; assert sys.version_info >= (3, 12) and "/h6/.agent/venv/" in core.__file__'
grep -q '^Done. Installed' "$bare/out"
test -z "$(ls -A "$bare/cwd")"
# A second curl-mode run reuses the checkout instead of cloning over it, and says it was not updated.
(cd "$bare/cwd" && HOME="$bare/h6" SHELL=/bin/zsh ZDOTDIR='' EL_CAPITAN_REPO_URL="file://$bare/missing" "$bash_bin" -c "$script" > "$bare/out")
grep -qF "Using the existing checkout at $bare/h6/el-capitan (not updated; run git -C $bare/h6/el-capitan pull to upgrade)" "$bare/out"
# With ~/.agent/bin off PATH the run ends with the command that works now and the line to add; on PATH it prints neither.
# shellcheck disable=SC2016  # the printed line, unexpanded
path_line='export PATH="$HOME/.agent/bin:$PATH"'
grep -qF 'Check it: ~/.agent/bin/elcap doctor' "$bare/out"
grep -qF "add this line to $bare/h6/.zshrc" "$bare/out" && grep -qF "$path_line" "$bare/out"
HOME="$bare/h6" SHELL=/usr/bin/fish bash "$bare/h6/el-capitan/install.sh" > "$bare/out"
grep -qF "add this line to your shell's startup file" "$bare/out" && grep -qF "$path_line" "$bare/out"
HOME="$bare/h6" PATH="$bare/h6/.agent/bin:$PATH" bash "$bare/h6/el-capitan/install.sh" > "$bare/out"
if grep -qF -e "$path_line" -e 'elcap doctor' "$bare/out"; then exit 1; fi

# Uninstall from a moved checkout: the manifest names the install's checkout, so its dangling links go.
cp -R "$bare/src" "$bare/a"
HOME="$bare/h7" bash "$bare/a/install.sh" >/dev/null
mv "$bare/a" "$bare/a-moved"
HOME="$bare/h7" bash "$bare/a-moved/install.sh" --uninstall >/dev/null
test ! -e "$bare/h7/.claude" && test -z "$(find "$bare/h7/.agent" -maxdepth 2 -type l)"
# Installed from A, then from B, which lacks one of A's skills: uninstall from either removes every link.
cp -R "$bare/src" "$bare/c1" && cp -R "$bare/src" "$bare/c2"
rm -rf "$bare/c2/skills/$(ls "$bare/c2/skills" | head -1)"
for from in c1 c2; do
  HOME="$bare/h9-$from" bash "$bare/c1/install.sh" >/dev/null
  HOME="$bare/h9-$from" bash "$bare/c2/install.sh" >/dev/null
  HOME="$bare/h9-$from" bash "$bare/$from/install.sh" --uninstall >/dev/null
  test ! -e "$bare/h9-$from/.claude" && test ! -e "$bare/h9-$from/.cursor"
  test -z "$(find "$bare/h9-$from/.agent" -maxdepth 2 -type l)"
done
# Without a manifest, links into another checkout that exists stop the run, and nothing is removed.
cp -R "$bare/src" "$bare/b"
HOME="$bare/h8" bash "$bare/b/install.sh" >/dev/null
rm "$bare/h8/.agent/install-manifest.json"
if HOME="$bare/h8" bash "$root/install.sh" --uninstall > "$bare/out" 2>&1; then exit 1; fi
grep -qF "installed from $(cd "$bare/b" && pwd -P); run $(cd "$bare/b" && pwd -P)/install.sh --uninstall" "$bare/out"
test -L "$bare/h8/.agent/bin/elcap" && grep -qE 'elcap[\\]?" hook' "$bare/h8/.cursor/hooks.json"

# The summary prints only after every step: a failing step ends the run without it.
if [ "$(id -u)" = 0 ]; then
  echo "skip: failing install step: root writes through mode 000, so no step fails" >&2
else
  chmod 000 "$bare/h6/.claude"
  if (HOME="$bare/h6" bash "$root/install.sh" > "$bare/out" 2>&1); then chmod 755 "$bare/h6/.claude"; exit 1; fi
  chmod 755 "$bare/h6/.claude"
  if grep -q '^Done. Installed' "$bare/out"; then exit 1; fi
  grep -q 'Install INCOMPLETE' "$bare/out"
fi
