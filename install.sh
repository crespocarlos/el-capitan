#!/bin/bash
set -e

# Usage: install.sh [--dry-run] [--sandbox] [--claude-config-dir DIR ...]   install or upgrade from this checkout
#        install.sh --uninstall [--dry-run]                     remove what install created; ~/.agent data stays
# When `addon/` holds rules, skills or agents, install asks whether to install them beside core's, where one with a core
# file's name replaces it. The answer is recorded in ~/.agent/install-manifest.json (`addon`): the default of the next
# question, what a run with no terminal uses, and what the session-start refresh, elcap doctor and --uninstall read.
# --dry-run writes nothing in HOME and needs no network. With ~/.agent/venv, it runs the install's own steps with their
# writes off and lists each write, merge, backup and deletion by path (`[dry-run] <verb> <path>`); before the first
# install (no venv), it builds none and prints one line per step instead. Every Claude config dir gets the settings merge,
# the agents link and the skills: ~/.claude, $CLAUDE_CONFIG_DIR when set, and each --claude-config-dir
# (repeatable). They are recorded in ~/.agent/install-manifest.json, and a later install covers them too.
# --sandbox turns Claude Code's sandbox on in each settings.json (filesystem and network limits for Bash and its children).
usage() {
  cat <<'USAGE'
Usage: install.sh [--dry-run] [--sandbox] [--claude-config-dir DIR ...]
       install.sh --uninstall [--dry-run]
       install.sh --help

Installs el-capitan from this checkout into Claude Code, Codex and Cursor, or upgrades an installed copy.
When the checkout's addon/ folder holds add-ons, it asks whether to install them too.

  --dry-run             write nothing and list what would be written, merged, backed up or deleted
  --claude-config-dir   another Claude config dir to install into (repeatable); ~/.claude is always covered
  --sandbox             turn Claude Code's sandbox on in each settings.json
  --uninstall           remove what install created; ~/.agent data stays
  -h, --help            print this text

Needs git, gh (signed in) and uv. After it finishes, open a git repository in your agent and say
"review my branch". `docs/install.md` covers what is written where.
USAGE
}
DRY_RUN=0
SANDBOX=()
UNINSTALL=0
ARGS=("$@")
EXTRA_CONFIG_DIRS=()
ADDON_FLAGS=()  # the answer about addon/ for the Python steps; empty when nobody was asked
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --dry-run) DRY_RUN=1 ;;
    --uninstall) UNINSTALL=1 ;;
    --sandbox) SANDBOX=(--sandbox) ;;
    --claude-config-dir)
      if [ $# -lt 2 ] || [ -z "$2" ]; then echo "error: --claude-config-dir needs a directory" >&2; exit 1; fi
      EXTRA_CONFIG_DIRS+=("$2")
      shift ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
  shift
done
if [ "$UNINSTALL" -eq 1 ] && [ "${#EXTRA_CONFIG_DIRS[@]}" -gt 0 ]; then
  echo "error: --claude-config-dir is an install option; --uninstall reverses every config dir the manifest records" >&2
  exit 1
fi
if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then EXTRA_CONFIG_DIRS+=("$CLAUDE_CONFIG_DIR"); fi

# Every dependency is checked before anything is written: the guard hooks fail closed, so a missing
# tool would turn a finished install into a blocked shell. uv provides the interpreter (CPython 3.12+).
preflight() {
  local dep missing=""
  for dep in git gh uv; do
    command -v "$dep" >/dev/null 2>&1 || missing="$missing $dep"
  done
  if [ -n "$missing" ]; then
    echo "error: el-capitan needs git, gh and uv; missing:$missing. Nothing was installed." >&2
    exit 1
  fi
}
preflight

# Run as `bash -c "$(curl ...)"`, there is no file and no checkout next to it: clone one and re-run
# the installer from there, because every link it writes points into the checkout.
source_file="${BASH_SOURCE[0]:-}"
if [ -z "$source_file" ] || [ ! -f "$source_file" ] \
  || [ ! -d "$(dirname "$source_file")/src" ]; then
  checkout="${EL_CAPITAN_HOME:-$HOME/el-capitan}"
  if [ -f "$checkout/install.sh" ] && [ -f "$checkout/src/tools.json" ]; then
    echo "Using the existing checkout at $checkout (not updated; run git -C $checkout pull to upgrade)"
  elif [ "$UNINSTALL" -eq 1 ]; then
    echo "error: no el-capitan checkout at $checkout to uninstall from; run its install.sh --uninstall. Nothing was changed." >&2
    exit 1
  elif [ -e "$checkout" ]; then
    echo "error: $checkout exists and is not an el-capitan checkout; set EL_CAPITAN_HOME to another path. Nothing was installed." >&2
    exit 1
  elif [ "$DRY_RUN" -eq 1 ]; then
    echo "  [dry-run] clone ${EL_CAPITAN_REPO_URL:-https://github.com/crespocarlos/el-capitan.git} to $checkout, then install from there"
    exit 0
  elif ! git clone --quiet "${EL_CAPITAN_REPO_URL:-https://github.com/crespocarlos/el-capitan.git}" "$checkout"; then
    echo "error: could not clone el-capitan to $checkout. Nothing was installed." >&2
    exit 1
  fi
  exec bash "$checkout/install.sh" "${ARGS[@]}"
fi

SCRIPT_DIR="$(cd "$(dirname "$source_file")" && pwd)"
AGENT_HOME="${ELCAP_AGENT_HOME:-$HOME/.agent}"
FAILED=0
COMPLETED=0
SCRATCH=""  # a dry run's temporary directory, outside HOME
# `set -e` stops at the first failing step; say so, so a stopped run never reads as a finished one.
trap 'status=$?; [ -z "$SCRATCH" ] || rm -rf "$SCRATCH"; if [ "$COMPLETED" -eq 0 ] && [ "$status" -ne 0 ]; then echo "Install INCOMPLETE (exit $status) — fix the error above and re-run install.sh." >&2; fi' EXIT

# el-capitan's environment: ~/.agent/venv, built from pyproject.toml and uv.lock on a uv-managed CPython 3.12+.
# Every Python step below runs on it; ~/.agent/bin links its `elcap` launcher. The package is
# installed as a copy (not editable), so switching or deleting this checkout never breaks the tools.
VENV="$AGENT_HOME/venv"
PY="$VENV/bin/python"
DRY_FLAG=()
COARSE=0
if [ "$UNINSTALL" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  if ! UV_PROJECT_ENVIRONMENT="$VENV" uv sync --project "$SCRIPT_DIR" --frozen --no-dev --managed-python --no-editable \
    --reinstall-package el-capitan --quiet; then
    echo "error: could not build $VENV (uv sync --frozen); see the lines above." >&2
    exit 1
  fi
elif [ "$UNINSTALL" -eq 0 ]; then
  DRY_FLAG=(--dry-run)
  echo "  [dry-run] build $VENV from uv.lock (uv sync --frozen)"
  # The dry run takes the real steps with their writes off, on this checkout's code (what the sync would install) and
  # the venv's dependencies, writing no bytecode. Before the first install there is no venv, and building one would
  # write uv's cache and a CPython into HOME: each Python step prints one line instead.
  export PYTHONPATH="$SCRIPT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1
  if [ ! -x "$PY" ]; then
    COARSE=1
    echo "  no $VENV yet, so the Python steps print one line each: run --dry-run again after the first install for the per-path list"
  fi
fi
# uv's cache lives in HOME: a dry run's uv calls (`uv python find` below) use a temporary one that uv removes.
if [ "$DRY_RUN" -eq 1 ]; then export UV_NO_CACHE=1; fi

# gitleaks: the shell guard's credentials rule scans commits and pushes with it, and denies them without it. A pinned
# release binary checked against its SHA-256 (scripts/install-bin.sh), unless one is already on PATH.
if [ "$UNINSTALL" -eq 0 ] && ! command -v gitleaks >/dev/null 2>&1 && [ ! -x "$HOME/.agent/bin/gitleaks" ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  [dry-run] install the pinned gitleaks into ~/.agent/bin"
  elif ! bash "$SCRIPT_DIR/scripts/install-bin.sh" gitleaks "$AGENT_HOME/bin" >/dev/null; then
    echo "  WARN: gitleaks is not installed, so the shell guard denies commits and pushes; re-run install.sh" >&2
  fi
fi
[ -x "$PY" ] || PY=$(uv python find '>=3.12') || { echo "error: no Python 3.12+ (uv python install 3.12)" >&2; exit 1; }

# Wrapper: print action in dry-run, execute otherwise.
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  [dry-run] $*"
  else
    "$@"
  fi
}
# A Python step, or its one line in a dry run with no venv to run it on.
py_step() {
  local line="$1"
  shift
  if [ "$COARSE" -eq 1 ]; then echo "  [dry-run] $line"; else "$@"; fi
}
# Delete a file or link; a dry run prints `[dry-run] delete <path>`, the verb the install fixture checks.
delete() {
  if [ "$DRY_RUN" -eq 1 ]; then echo "  [dry-run] delete $1"; else rm -f "$1"; fi
}

# `--uninstall` (`harness.install.uninstall`, this checkout's code on the venv's dependencies): the settings entries install
# recorded as added and the managed blocks first, then the links into the recorded checkout and the directories install
# created. ~/.agent data and backups stay.
if [ "$UNINSTALL" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then echo "Dry-run: el-capitan uninstall (no changes will be made)"; else echo "Uninstalling el-capitan"; fi
  echo "  Source: $SCRIPT_DIR"
  dry=()
  [ "$DRY_RUN" -eq 1 ] && dry=(--dry-run)
  status=0
  PYTHONPATH="$SCRIPT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1 "$PY" -m harness.install.uninstall "$HOME" "$SCRIPT_DIR" "${dry[@]}" || status=$?
  for backup in "$HOME"/.claude/*.bak.* "$HOME"/.cursor/hooks.json.bak.*; do
    if [ -e "$backup" ]; then echo "  Kept a backup install made: $backup"; fi
  done
  COMPLETED=1
  if [ "$status" -ne 0 ]; then
    echo "Uninstall INCOMPLETE (exit $status) — see the lines above." >&2
    exit "$status"
  fi
  if [ "$DRY_RUN" -eq 1 ]; then echo "Dry-run finished; nothing was changed."; exit 0; fi
  echo "Uninstalled. ~/.agent (journal, memory) stays; delete it yourself if you want it gone."
  exit 0
fi


# `elcap`, the one command that fronts the rest, is all ~/.agent/bin receives: its launcher in the venv
# (pyproject.toml `[project.scripts]`).
link_catalog_commands() {
  local dest="$1"
  run mkdir -p "$dest"
  run ln -sf "$VENV/bin/elcap" "$dest/elcap"
}

# Remove links this installer created into the tool tree or the venv whose basename is not `elcap`: their
# targets still exist, so `prune_broken_symlinks` leaves them behind (every earlier `elcap-*.py` and `crew-*.py`
# launcher). Only those links are touched, so a user's own file in the same directory is safe.
prune_retired_tool_links() {
  local dir="$1" link target name
  [[ -d "$dir" ]] || return 0
  shopt -s nullglob
  for link in "$dir"/*; do
    [[ -L "$link" ]] || continue
    target=$(readlink "$link")
    [[ "$target" == "$SCRIPT_DIR/src/"* || "$target" == "$VENV/bin/"* ]] || continue
    name=$(basename "$link")
    [[ "$name" == "elcap" ]] && continue
    [ "$DRY_RUN" -eq 1 ] || echo "  Removing retired link: $name"
    delete "$link"
  done
  shopt -u nullglob
}

if [ "$DRY_RUN" -eq 1 ]; then
  echo "Dry-run: el-capitan install (no changes will be made)"
else
  echo "Installing el-capitan — personal agentic engineering orchestrator"
fi
echo "  Source: $SCRIPT_DIR"

# Ask about addon/ when it holds anything; Enter keeps the recorded answer (no on a first install). With no terminal,
# nobody can answer: the recorded one stands.
ask_addons() {
  local state recorded items hint reply
  state=$("$PY" -m harness.install.install_blocks addon "$HOME" "$SCRIPT_DIR") || return 1
  recorded=${state%%$'\n'*}
  items=${state#*$'\n'}
  if [ "$items" = "$state" ] || [ -z "$items" ]; then return 0; fi
  echo "  Add-ons in addon/: $items"
  if [ ! -t 0 ]; then
    echo "  add-ons: $recorded (no terminal to ask in; run install.sh in one to change it)"
    return 0
  fi
  if [ "$recorded" = yes ]; then hint="Y/n"; else hint="y/N"; fi
  while true; do
    read -r -p "  Install them too? [$hint] " reply || reply=""
    case "${reply:-$recorded}" in
      [Yy] | [Yy][Ee][Ss]) ADDON_FLAGS=(--addon); return 0 ;;
      [Nn] | [Nn][Oo]) ADDON_FLAGS=(--no-addon); return 0 ;;
      *) echo "  Answer y or n." ;;
    esac
  done
}
ask_addons

run mkdir -p "$AGENT_HOME/journal" "$AGENT_HOME/bin"
# The directories install links into (`install_blocks.LINKS`), and the record of which it created and
# from which checkout, in ~/.agent/install-manifest.json: `--uninstall` removes only those.
py_step "create the install directories and record them in ~/.agent/install-manifest.json" \
  env ELCAP_AGENT_HOME="$AGENT_HOME" "$PY" -m harness.install.install_blocks prepare "$HOME" "$SCRIPT_DIR" "${EXTRA_CONFIG_DIRS[@]}" "${DRY_FLAG[@]}"
# The Claude config dirs, ~/.claude first: the recorded ones and those this run names.
CONFIG_DIRS=()
while IFS= read -r config_dir; do
  [ -n "$config_dir" ] && CONFIG_DIRS+=("$config_dir")
done < <("$PY" -m harness.install.install_blocks config-dirs "$HOME" "${EXTRA_CONFIG_DIRS[@]}")
if [ "${#CONFIG_DIRS[@]}" -eq 0 ]; then
  echo "error: could not list the Claude config dirs (python -m harness.install.install_blocks config-dirs)" >&2
  exit 1
fi
# With a channel such as Telegram set up and no answer saved yet, ask once whose sessions may send phone alerts.
py_step "ask about phone alerts when a channel such as Telegram is set up" \
  "$PY" -m harness.install.ask_alerts "$HOME" "${EXTRA_CONFIG_DIRS[@]}" "${DRY_FLAG[@]}"

# Prune broken symlinks in a directory (symlinks whose target no longer exists).
# Only removes symlinks that point into SCRIPT_DIR, so hand-placed files are safe.
prune_broken_symlinks() {
  local dir="$1"
  [[ -d "$dir" ]] || return 0
  local link target
  shopt -s nullglob
  for link in "$dir"/*; do
    [[ -L "$link" ]] || continue
    target=$(readlink "$link")
    # Only manage symlinks that point into this repo
    [[ "$target" == "$SCRIPT_DIR"* ]] || continue
    if [ ! -e "$link" ]; then
      [ "$DRY_RUN" -eq 1 ] || echo "  Removing stale symlink: $(basename "$link")"
      delete "$link"
    fi
  done
  shopt -u nullglob
}

run mkdir -p "$HOME/.claude" "$HOME/.codex" "$AGENT_HOME"
py_step "upsert the memory and rule-import blocks in ~/.claude/CLAUDE.md and ~/.codex/AGENTS.md" \
  "$PY" -m harness.install.install_blocks upsert "$HOME" "$SCRIPT_DIR" ${ADDON_FLAGS[@]+"${ADDON_FLAGS[@]}"} "${DRY_FLAG[@]}"

# Claude Code's settings: the claude-code adapter's fragment (hooks running `elcap hook`, and permissions) merged into
# each config dir's settings.json rather than linked. What the merge adds (absent before) is recorded in the install
# manifest, per config dir; uninstall removes only that.
# el-capitan memory is the one memory store: Claude Code's auto-memory goes off in a dir (`autoMemoryEnabled:
# false`) only once none of its entries is left to import, so nothing it remembered is lost.
SETTINGS_SRC="$AGENT_HOME/state/claude-settings.json"
ELCAP_MEM=("$VENV/bin/elcap" mem)
if [ "$DRY_RUN" -eq 1 ]; then
  echo "  [dry-run] write $SETTINGS_SRC"
  SCRATCH=$(mktemp -d)
  SETTINGS_SRC="$SCRATCH/claude-settings.json"
  ELCAP_MEM=("$PY" -m tools.elcap_mem)
else
  mkdir -p "$AGENT_HOME/state"
fi
[ "$COARSE" -eq 1 ] || "$PY" -m harness.install.harness_install show claude-code .claude/settings.json "$HOME" "$SCRIPT_DIR" >"$SETTINGS_SRC"
for config_dir in "${CONFIG_DIRS[@]}"; do
  SETTINGS_DEST="$config_dir/settings.json"
  if [ "$COARSE" -eq 1 ]; then
    echo "  [dry-run] merge el-capitan's hooks and permissions into $SETTINGS_DEST"
    continue
  fi
  memory_flag=()
  check_status=0
  left=$("${ELCAP_MEM[@]}" import-claude --check --config-dir "$config_dir" 2>&1) || check_status=$?
  pending=$(grep -c '^not imported:' <<< "$left" || true)
  review=$(grep -c '^review ' <<< "$left" || true)
  if [ "$check_status" -eq 0 ]; then
    memory_flag=(--auto-memory-off)
  elif [ "$check_status" -eq 1 ]; then
    if [ "$pending" -gt 0 ]; then
      echo "  auto-memory left on in $config_dir: Claude memory entries to import: $pending."
      echo "    Run ~/.agent/bin/elcap mem import-claude --config-dir $config_dir, import the drafts, then re-run install.sh."
    fi
    if [ "$review" -gt 0 ]; then
      echo "  auto-memory left on in $config_dir: Claude memory entries for your review: $review."
      echo "    ~/.agent/bin/elcap mem import-claude --check --config-dir $config_dir lists them: decide, then delete or move each file."
    fi
  else
    echo "  auto-memory left on in $config_dir: could not check its Claude memory entries: ${left%%$'\n'*}" >&2
  fi
  if ! "$PY" -m harness.install.merge_claude_settings "$SETTINGS_SRC" "$SETTINGS_DEST" --manifest "$HOME" "${memory_flag[@]}" ${SANDBOX[@]+"${SANDBOX[@]}"} "${DRY_FLAG[@]}"; then
    echo "  ERROR: settings.json merge failed — hooks may not be registered" >&2
    echo "  Run manually: $PY -m harness.install.merge_claude_settings $SETTINGS_SRC $SETTINGS_DEST --manifest $HOME" >&2
    FAILED=1
  fi
  # ~/.claude's servers live in ~/.claude.json (the adapter writes it); a config dir named by CLAUDE_CONFIG_DIR reads
  # <dir>/.claude.json, ~/.claude included, so write that too where it exists or this run names it.
  # A dry run may compare dirs it has not created yet: those compare by path.
  if { [ "$(cd "$config_dir" 2>/dev/null && pwd -P || echo "$config_dir")" != "$(cd "$HOME/.claude" 2>/dev/null && pwd -P || echo "$HOME/.claude")" ] \
      || [ -f "$config_dir/.claude.json" ] || [ "${CLAUDE_CONFIG_DIR:-}" = "$config_dir" ]; } \
    && ! "$PY" -m harness.install.harness_install servers "$config_dir/.claude.json" "$HOME" "${DRY_FLAG[@]}"; then
    echo "  ERROR: the el-capitan MCP servers were not registered in $config_dir/.claude.json" >&2
    FAILED=1
  fi
done

# What every harness reads, rendered by its adapter (harness, harness_install apply): Claude Code's rules, agents
# and skills under ~/.claude, Cursor's hooks (~/.cursor/hooks.json) and agents, the Cursor CLI's deny tokens,
# Codex's files, the neutral home every adapter links from (~/.agent/skills, ~/.agent/references), and the hook rules copied into ~/.agent/hooks, so the
# rules, their contract and the registrations change together, only here. It runs after the settings merge, so the
# layout before the adapters loses its registrations before its scripts.
if ! py_step "install every adapter's rendered files (rules, agents, skills, hooks, MCP servers)" \
  "$PY" -m harness.install.harness_install apply "$HOME" "$SCRIPT_DIR" ${ADDON_FLAGS[@]+"${ADDON_FLAGS[@]}"} "${DRY_FLAG[@]}"; then
  echo "  ERROR: the harness files were not installed (python -m harness.install.harness_install apply)" >&2
  FAILED=1
fi

# `agents` and `skills` of every other config dir: a directory link into ~/.claude when the dir has none (an earlier
# install's link into ~/.cursor is replaced). When it is a real directory (another tool syncs into it), one link per
# el-capitan entry inside it (one the install manifest records as rendered into ~/.claude, never the user's own entries
# there), leaving its other entries alone. An el-capitan entry's link into an earlier
# layout (~/.cursor/{skills,agents}/<name>, this checkout) is repointed; anything else of an entry's name (a link
# elsewhere, a file) is the user's, kept with a line. Uninstall removes only the links named after their ~/.claude entry.
link_config_entries() {
  local target="$1/$2" source="$HOME/.claude/$2" manifest="$HOME/.agent/install-manifest.json" name link
  if [ -L "$target" ] && [ "$(readlink "$target")" = "$HOME/.cursor/$2" ]; then delete "$target"; fi
  if [ -L "$target" ]; then
    [ "$(readlink "$target")" = "$source" ] || echo "  kept $target: your link to $(readlink "$target"); el-capitan $2 are not linked there"
    return 0
  fi
  if [ ! -e "$target" ]; then
    run ln -s "$source" "$target"
    return 0
  fi
  if [ ! -d "$target" ]; then
    echo "  kept $target: not a directory; el-capitan $2 are not linked there"
    return 0
  fi
  shopt -s nullglob
  # What harness_install rendered there (core's entries and each enabled add-on's), by the manifest's `rendered`.
  while IFS= read -r name; do
    link="$target/$name"
    if [ -L "$link" ] && [ "$(readlink "$link")" = "$source/$name" ]; then continue; fi
    case "$(readlink "$link" 2>/dev/null)" in
      "$HOME/.cursor/skills/$name" | "$HOME/.cursor/agents/$name" | "$SCRIPT_DIR"/*) delete "$link" ;;
    esac
    if [ -e "$link" ] || [ -L "$link" ]; then
      echo "  kept $link: yours; the el-capitan entry $name is not linked there"
      continue
    fi
    run ln -s "$source/$name" "$link"
  done < <([ ! -f "$manifest" ] || "$PY" -I -c '
import json, sys
try:
    rendered = json.load(open(sys.argv[1])).get("rendered") or []
except (OSError, ValueError, AttributeError):
    rendered = []
for entry in rendered:
    if isinstance(entry, str) and entry.startswith(sys.argv[2]) and "/" not in entry[len(sys.argv[2]):]:
        print(entry[len(sys.argv[2]):])' "$manifest" ".claude/$2/")
  # A link left dangling by an entry the checkout no longer has; a dry run, whose ~/.claude links are not rewritten
  # yet, lists only those.
  for link in "$target"/*; do
    name=$(basename "$link")
    if [ -L "$link" ] && [ ! -e "$link" ] && [ ! -e "$SCRIPT_DIR/$2/$name" ] && [ "$(readlink "$link")" = "$source/$name" ]; then delete "$link"; fi
  done
  shopt -u nullglob
}
for config_dir in "${CONFIG_DIRS[@]:1}"; do
  link_config_entries "$config_dir" agents
  link_config_entries "$config_dir" skills
done

# Retired: the template links earlier installs made in ~/.agent, each into a checkout's `.agent/`. The spec templates
# live only in the plan-style skill's references/. A link of that shape is removed; anything else is the user's.
for f in _SPEC_TEMPLATE.md _BUG_SPEC_TEMPLATE.md _JOURNAL_TEMPLATE.md _MEMORY_TEMPLATE.md; do
  if [ -L ~/.agent/"$f" ] && [[ "$(readlink ~/.agent/"$f")" == */.agent/"$f" ]]; then
    [ "$DRY_RUN" -eq 1 ] || echo "  Removing retired link: ~/.agent/$f"
    delete ~/.agent/"$f"
  fi
done
# ~/.agent/bin
link_catalog_commands ~/.agent/bin
prune_retired_tool_links ~/.agent/bin
prune_broken_symlinks ~/.agent/bin
if [ ! -d "$HOME/.agent/memory/.git" ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  [dry-run] create the memory store $HOME/.agent/memory (elcap mem init)"
  else
    ELCAP_MEMORY_DIR="$HOME/.agent/memory" "$VENV/bin/elcap" mem init
  fi
fi

echo ""
if [ "$FAILED" -eq 1 ]; then
  COMPLETED=1
  echo "Install INCOMPLETE — see errors above. Hooks or settings may not be registered." >&2
  exit 1
fi
if [ "$DRY_RUN" -eq 1 ]; then
  COMPLETED=1
  echo "Dry-run finished; nothing was changed."
  exit 0
fi
# With ~/.agent/bin off PATH: the command that works now, and the line that makes `elcap` alone work. Install edits no
# shell startup file. macOS opens bash as a login shell, which reads ~/.bash_profile and not ~/.bashrc.
path_hint() {
  local file
  case ":$PATH:" in *":$HOME/.agent/bin:"* | *":$HOME/.agent/bin/:"*) return 0 ;; esac
  case "$(basename "${SHELL:-}")" in
    zsh) file="${ZDOTDIR:-$HOME}/.zshrc" ;;
    bash) if [ "$(uname)" = Darwin ]; then file="$HOME/.bash_profile"; else file="$HOME/.bashrc"; fi ;;
    *) file="your shell's startup file (in its own syntax)" ;;
  esac
  echo "  Check it: ~/.agent/bin/elcap doctor"
  echo "  To type \`elcap\` alone, add this line to $file and open a new terminal:"
  # shellcheck disable=SC2016  # the line is printed for the user's shell to expand
  echo '    export PATH="$HOME/.agent/bin:$PATH"'
}

echo "Done. Installed el-capitan for the harnesses listed above."
echo "  Claude config dirs: ${CONFIG_DIRS[*]}"
echo "  Journal:  ~/.agent/journal/ (monthly files, not tracked by git)"
if command -v codex >/dev/null 2>&1; then
  echo "  Codex: its hooks run only after you review them once in the Codex CLI's /hooks (open \`codex\` in a terminal)."
fi
path_hint
COMPLETED=1
