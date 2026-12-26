#!/usr/bin/env bash
# The bash `rule_commit_format` of `hooks/guard/shell.sh` as it was before the rule moved to Python, kept as it was so
# `test_guard_commit_format.py` can require the same verdicts. The last pull request of the port deletes this file.
# Usage: legacy_commit_format.sh HOOK_ROOT CWD COMMANDS_FILE (NUL-separated commands); prints each verdict, NUL-terminated.
# shellcheck disable=SC2329 # `rule_commit_format` calls the helpers
set -uo pipefail
HOOK_NAME=shell
HOOK_CWD=$2
# shellcheck source=../hooks/lib/hook.sh
. "$1/hooks/lib/hook.sh"

# The one deliberate difference from the rule as it ran: `hook_seg` leaves a newline inside a word as the jq record
# separator (\036), so `${message%%$'\n'*}` never cut a multi-line `-m` and the whole message was judged as the subject
# (a long or period-ended body denied a conforming commit). The Python rule cuts at the newline, as the rule's comment says;
# here the word carries a real newline too.
eval "hook_seg_records() $(declare -f hook_seg | tail -n +2)"
hook_seg() {
  local k=0
  hook_seg_records "$1"
  while [ "$k" -lt "${#SEG_WORDS[@]}" ]; do
    SEG_WORDS[k]=${SEG_WORDS[k]//$'\036'/$'\n'}
    k=$((k + 1))
  done
}

deny() {
  printf '%s\n' "$1"
  exit 0
}

CONVENTIONAL='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^)]+\))?!?: [^ ].*'
# Subjects git or a tool writes, never held to the format.
GENERATED_SUBJECT='^(Merge |Revert "|fixup! |squash! |amend! )'

# The first line of the heredoc that follows `commit` in the raw command: the message of `-m "$(cat <<'EOF' ...)"`,
# which the parser flattens into one word.
heredoc_subject() {
  printf '%s\n' "$cmd" | awk '
    !seen && /commit/ { seen = 1 }
    seen && !delim && match($0, /<<-?[ \t]*["'"'"']?[A-Za-z_][A-Za-z0-9_]*/) {
      delim = substr($0, RSTART, RLENGTH); sub(/^<<-?[ \t]*["'"'"']?/, "", delim); next
    }
    delim && $0 ~ "^[ \t]*" delim "[ \t]*$" { exit }
    delim && /[^ \t]/ { sub(/^[ \t]+/, ""); print; exit }'
}

# How many of the repository's last 20 non-merge subjects are Conventional Commits, as `<matching> <total>`.
history_format() {
  local subjects
  subjects=$(git -C "$1" log -20 --no-merges --format=%s 2>/dev/null) || subjects=""
  [ -n "$subjects" ] || { printf '0 0\n'; return; }
  printf '%s %s\n' "$(grep -cE "$CONVENTIONAL" <<<"$subjects" || true)" "$(grep -c . <<<"$subjects")"
}

rule_commit_format() {
  local i=0 j word next message source subject counts matching total
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    hook_git && [ "$GIT_SUB" = commit ] || continue
    message="" source=""
    j=0
    while [ "$j" -lt "${#GIT_ARGS[@]}" ]; do
      word=${GIT_ARGS[$j]}
      next=${GIT_ARGS[$((j + 1))]:-}
      j=$((j + 1))
      case "$word" in
        --) break ;;
        -C | -c | --reuse-message* | --reedit-message* | --fixup* | --squash* | --no-edit) source=reuse; break ;;
        --message=*) [ -n "$source" ] || { message=${word#--message=}; source=m; } ;;
        --message) [ -n "$source" ] || { message=$next; source=m; }; j=$((j + 1)) ;;
        --file=*) [ -n "$source" ] || { message=${word#--file=}; source=F; } ;;
        --file) [ -n "$source" ] || { message=$next; source=F; }; j=$((j + 1)) ;;
        --*) ;;
        -*m) [ -n "$source" ] || { message=$next; source=m; }; j=$((j + 1)) ;;
        -*m?*) [ -n "$source" ] || { message=${word#*m}; source=m; } ;;
        -*F) [ -n "$source" ] || { message=$next; source=F; }; j=$((j + 1)) ;;
        -*[Cc]*) source=reuse; break ;;
      esac
    done
    # shellcheck disable=SC2016 # `$(` in a pattern below is the literal text of a command substitution
    case "$source" in
      m) case "$message" in '$('*'<<'*) subject=$(heredoc_subject) ;; *) subject=${message%%$'\n'*} ;; esac ;;
      F)
        [ "$message" != - ] || continue
        hook_path "$message" "$SEG_DIR"
        [ -f "$HOOK_PATH" ] || continue
        subject=$(grep -m1 -v '^[[:space:]]*\(#.*\)\{0,1\}$' "$HOOK_PATH" || true) ;;
      *) continue ;;
    esac
    subject=${subject#"${subject%%[![:space:]]*}"}
    subject=${subject%"${subject##*[![:space:]]}"}
    [ -n "$subject" ] || continue
    [[ ! "$subject" =~ $GENERATED_SUBJECT ]] || continue
    case "$subject" in '$'*) continue ;; esac  # a variable or substitution the guard cannot read
    counts=$(history_format "$GIT_TREE")
    matching=${counts% *} total=${counts#* }
    [ "$total" -ge 10 ] && [ $((matching * 20)) -ge $((total * 14)) ] || continue
    if [[ ! "$subject" =~ $CONVENTIONAL ]] || [ "${#subject}" -gt 72 ] || [ "${subject%.}" != "$subject" ]; then
      deny "Commit blocked: this repository's history uses Conventional Commits ($matching of its last $total subjects), and '$subject' is not one. Write \`<type>(<optional scope>): <imperative summary>\` (feat, fix, docs, refactor, perf, test, build, ci, chore, revert), at most 72 characters, no trailing period, then commit again."
    fi
  done
}

while IFS= read -r -d '' cmd; do
  hook_segments "$cmd"
  out=$(set -e; rule_commit_format 3>&2 2>/dev/null)
  printf '%s\0' "$out"
done <"$3"
