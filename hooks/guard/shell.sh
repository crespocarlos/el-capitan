#!/usr/bin/env bash
# The shell guard: the `pre_shell` rule (contract.json). It reads the event once and normalises the command once
# (lib/hook.sh), then runs each rule below in its own subshell, cheapest first; the first objection denies, naming
# that rule's off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is skipped with one stderr line.
# Everywhere: source-edit, and too-complex (a command the parser cannot read);
# `owner-only`, `launchers`, `destructive-git`, `pr-draft`, `commit-format` and the demoted `local-pr-ref` and `pr-repo` run
# before it, in `elcap hook`'s own process (`shell-guard-py`, which parses the command first and denies too-complex alike),
# and `credentials` after it (`shell-credentials-py`, which fails closed);
# a deny rule matches the command's prefix and misses `git -C <tree>`, the cwd and a write's target, which these parse.
# shellcheck disable=SC2329 # `rule` calls each `rule_*` function by a built name, and they call the helpers
set -uo pipefail
HOOK_NAME=shell
# shellcheck source=../lib/hook.sh
. "$(dirname "$0")/../lib/hook.sh"
hook_input
cmd=$(hook_field command)
[ -n "$cmd" ] || hook_allow
HOOK_SUBJECT=$cmd
# A rule's objection: its message on stdout, and the rule's subshell ends.
deny() {
  printf '%s\n' "$1"
  exit 0
}

# Every operand of the loaded segment (its words after the command, options left out); `--` ends the options, and
# each option named in $1 (a `|`-separated list) takes the next word as its value.
operands() {
  local j=1 only=0 valued="|${1:-}|"
  OPS=()
  while [ "$j" -lt "${#SEG_WORDS[@]}" ]; do
    case "$only${SEG_WORDS[$j]}" in
      0--) only=1 ;;
      0-?*) case "$valued" in *"|${SEG_WORDS[$j]}|"*) j=$((j + 1)) ;; esac ;;
      *) [ -z "${SEG_WORDS[$j]}" ] || OPS+=("${SEG_WORDS[$j]}") ;;
    esac
    j=$((j + 1))
  done
}

# Deny when $1, resolved against $2, is an existing tracked file of its checkout; a scratch or new file is not. $3,
# when set, is appended to the denial.
guarded() {
  local dir
  hook_path "$1" "$2"
  [ -f "$HOOK_PATH" ] || return 0
  dir=$(cd "${HOOK_PATH%/*}/" && pwd -P) || return 0
  if git --literal-pathspecs -C "$dir" ls-files --error-unmatch -- "${HOOK_PATH##*/}" >/dev/null 2>&1; then
    deny "Shell rewrite blocked: '$1' is a tracked file. Use the Edit or Write tool; shell writes are for scratch and new files.${3:+ $3}"
  fi
}

# Every harness: a `>`/`>>` redirect, `tee`, `sed -i` or `perl -i` onto a tracked file, or a
# `python -c`, `node -e`, `perl -e` snippet or heredoc that writes one. A Python snippet is parsed, never run
# (`lib/py_write_targets.py`), so only a write's target counts; Node, Perl and a Python snippet that does not parse
# count any quoted literal.
rule_source_edit() {
  local i=0 j word snippet pattern candidates candidate parsed remedy q="[\"']" write py_write
  write="write_(text|bytes)[[:space:]]*\(|open[[:space:]]*\(.*$q([wax+]+b?|r\+b?)$q|os\.(replace|rename)[[:space:]]*\(|shutil\.(copy|move)"
  write+="|(writeFile|appendFile|copyFile|rename)(Sync)?[[:space:]]*\(|createWriteStream|open[^;]*${q}[[:space:]]*\+?>"
  py_write="subprocess|os\.(open|write|system|popen)[[:space:]]*\(|fileinput|(exec|eval|getattr|__import__)[[:space:]]*\("
  while [ "$i" -lt "${#HOOK_REDIRS[@]}" ]; do
    hook_redir "$i"
    i=$((i + 1))
    guarded "$REDIR_PATH" "$REDIR_DIR"
  done
  i=0
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    OPS=()
    case "${SEG_WORDS[0]##*/}" in
      tee) operands ;;
      sed | perl) for word in "${SEG_WORDS[@]:1}"; do
          if [[ $word =~ ^(-[nEprsuzlaw]*i|--in-place) ]]; then operands '-e|-f|--expression|--file'; break; fi
        done ;;
    esac
    for word in ${OPS[@]+"${OPS[@]}"}; do guarded "$word" "$SEG_DIR"; done
    case "${SEG_WORDS[0]##*/}" in python | python[0-9]* | node | nodejs | perl) ;; *) continue ;; esac
    snippet=$SEG_BODY
    j=1
    while [ "$j" -lt "${#SEG_WORDS[@]}" ]; do
      case "${SEG_WORDS[$j]}" in
        -c | -e | -E | -p | --eval | --print | -[A-Za-z]*[ce]) snippet+=$'\n'"${SEG_WORDS[$((j + 1))]:-}" ;;
      esac
      j=$((j + 1))
    done
    pattern=$write
    case "${SEG_WORDS[0]##*/}" in python*) pattern+="|$py_write" ;; esac
    if [ -z "$snippet" ] || ! grep -Eq -- "$pattern" <<<"$snippet"; then continue; fi
    parsed=3
    case "${SEG_WORDS[0]##*/}" in
      python*) parsed=0; candidates=$(python3 -I "$HOOK_LIB/py_write_targets.py" <<<"$snippet" 2>/dev/null) || parsed=$? ;;  # elcap-lint: allow-swallow
    esac
    if [ "$parsed" -eq 4 ]; then
      deny "Shell rewrite blocked: a Python snippet string holds too many words to check for a tracked file. Use the Edit or Write tool, or a shorter string."
    fi
    if [ "$parsed" -ne 0 ]; then
      candidates=$(grep -oE "\"[^\"]+\"|'[^']+'" <<<"$snippet" | sed -e 's/^.//' -e 's/.$//') || candidates=""
    fi
    while IFS= read -r candidate; do
      remedy=""
      # A tab-led line is a word inside a command or code string (`py_write_targets.py`).
      if [ "${candidate:0:1}" = $'\t' ]; then
        candidate=${candidate:1}
        remedy="A command string naming a tracked file counts as a write; to read it, pass a list argv such as subprocess.run(['wc','-l','<path>'])."
      fi
      candidate=${candidate#"${candidate%%[!+<> ]*}"}
      [ -z "$candidate" ] || guarded "$candidate" "$SEG_DIR" "$remedy"
    done <<<"$candidates"
  done
}

# Run rule $1 in its own subshell unless its off switch is set ($2: the switch's suffix); deny on its objection.
# A rule that fails is skipped with one stderr line.
# A rule's own stderr is discarded; a line it means to show goes to fd 3. The substitution stands alone, not in an
# `||` list: bash 5.2 ignores `set -e` inside a substitution there, so errexit would hold on one platform only.
rule() {
  local out rc switch=EL_CAPITAN_GUARD_$2
  [ "${!switch:-}" != off ] || return 0
  out=$(set -e; "rule_${1//-/_}" 3>&2 2>/dev/null)
  rc=$?
  HOOK_NAME=$1
  [ -z "$out" ] || hook_deny "$out"
  [ "$rc" = 0 ] || printf '%s: rule %s failed (exit %s); skipped\n' shell "$1" "$rc" >&2
}

HOOK_NAME=too-complex
hook_segments "$cmd"
[ -z "$HOOK_UNPARSED" ] || hook_deny "Blocked: the guard could not parse this command $HOOK_UNPARSED."
rule source-edit SOURCE_EDIT
hook_allow
