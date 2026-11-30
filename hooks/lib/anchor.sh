#!/usr/bin/env bash
# The pipeline anchor line, computed in one place.
#
# `spec-status-reconcile.sh` computes it once at `SessionStart` and caches it; `mode-anchor.sh` prints
# the cached line each turn instead of resolving the task again. The cache records the `SPEC.md` it
# describes, so a newer spec — an approval, a status write — invalidates it and the next turn
# recomputes. A gate stays visible within the session, while an idle turn costs one `-nt` check
# instead of three commands. A branch switch is picked up at the next `SessionStart`.
# shellcheck shell=bash

ANCHOR_CACHE="$HOME/.agent/.anchor"

# Print the anchor line for the active task, or nothing when there is none. A user-turn hook must
# never block a turn, so every failure here is a silent no-op by design (crew-lint: allow-swallow);
# task-context's stderr goes to the file ANCHOR_ERRORS names, for the session start to report.
anchor_line() {
  local task title status branch
  task=$(~/.agent/bin/crew-tool.py task-context --field task_dir 2>"${ANCHOR_ERRORS:-/dev/null}") || return 0   # crew-lint: allow-swallow
  [ -n "$task" ] || return 0
  [ -f "$task/SPEC.md" ] || return 0
  # The title: the first non-blank line after the frontmatter, whose boundary is `task_status.front_lines`'s (a first
  # line of exactly `---`, closed by the next such line).
  title=$(awk '{ sub(/\r$/, ""); line[NR] = $0 }
    END { start = 1; if (line[1] == "---") for (i = 2; i <= NR; i++) if (line[i] == "---") { start = i + 1; break }
          for (i = start; i <= NR; i++) if (line[i] ~ /[^ \t]/) { print line[i]; exit } }' "$task/SPEC.md" | sed 's/^#* *//' | tr -d '"\]\n[:cntrl:]')
  # Single reader for `status:` (crew-ls owns the contract). An empty value means the spec has no
  # status set — the anchor says so rather than silently emitting nothing.
  status=$(~/.agent/bin/crew-ls.py --status-file "$task/SPEC.md" 2>/dev/null | tr -d '[:space:]"\][:cntrl:]')   # crew-lint: allow-swallow
  [ -n "$status" ] || status=unset
  branch=$(~/.agent/bin/crew-tool.py repo-facts --field branch 2>/dev/null) || branch=""   # crew-lint: allow-swallow
  printf '[CREW: task="%s" status=%s branch="%s" task_dir="%s"]\n' \
    "$title" "$status" "${branch//\"/}" "${task//\"/}"
}

# Recompute, store, and print the anchor. The file is `<line>` then `<spec path>`, so the freshness
# check needs no parsing; with no active task the cache is removed.
anchor_refresh() {
  local line spec
  line=$(anchor_line)
  spec=$(anchor_field task_dir "$line")
  mkdir -p "$(dirname "$ANCHOR_CACHE")" 2>/dev/null || return 0
  if [ -n "$line" ]; then
    printf '%s\n%s\n' "$line" "$spec" > "$ANCHOR_CACHE"
  else
    rm -f "$ANCHOR_CACHE"
  fi
  printf '%s\n' "$line"
}

# The value of one quoted field (`task_dir`, `branch`, `task`) of an anchor line, or "".
anchor_field() {
  sed -n "s/.* $1=\"\([^\"]*\)\".*/\1/p" <<<"$2"
}

# The line for a task that could not be resolved ($1 the reason), with its remedy.
unknown_task() {
  printf 'spec-status: active task unknown (%s); run `crew doctor` from a terminal\n' "$1"
}

# Session-start awareness from an anchor line ($1): the active task's slug, state and next step as
# `crew-task.py next-step` resolves them, and a saved handoff. With no task, a task-context error in the file
# $2 names is reported, unless the session is outside a checkout. $3 `bare` leaves out the next step.
active_task() {
  local task found slug status next failure
  task=$(anchor_field task_dir "$1")
  if [ -z "$task" ]; then
    failure=$(grep -m1 '^error ' "$2" 2>/dev/null) || return 0
    case "$failure" in "error not_a_repo"*) ;; *) unknown_task "${failure#error }" ;; esac
    return 0
  fi
  if ! found=$(~/.agent/bin/crew-task.py next-step "$task" 2>"$2"); then
    # A traceback has no `error:` line; its last line names the exception.
    failure=$(sed -n 's/^error: //p' "$2" | head -n 1)
    unknown_task "${failure:-$(tail -n 1 "$2")}"
    return 0
  fi
  # A non-whitespace separator, so an empty field is kept rather than merged with the next.
  IFS=$'\x1f' read -r slug status next <<<"$(jq -r '[.slug, .status, .next] | join("\u001f")' <<<"$found")"
  [ -n "$status" ] || return 0
  [ "${3:-}" = bare ] && next=""
  printf 'Active task: **%s** (%s).%s\n' "$slug" "$status" "${next:+ Next: $next.}"
  [ -f "$task/HANDOFF.md" ] && printf 'Handoff saved — run `crew handoff resume`.\n'
  return 0
}

# The cached anchor while its spec is unchanged, otherwise a fresh one.
anchor_current() {
  local line spec
  if [ -f "$ANCHOR_CACHE" ]; then
    line=$(sed -n 1p "$ANCHOR_CACHE")
    spec=$(sed -n 2p "$ANCHOR_CACHE")
    if [ -n "$line" ] && [ -n "$spec" ] && [ -f "$spec" ] && [ "$ANCHOR_CACHE" -nt "$spec" ]; then
      printf '%s\n' "$line"
      return 0
    fi
  fi
  anchor_refresh
}
