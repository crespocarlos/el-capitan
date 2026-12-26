#!/usr/bin/env bash
# The shell guard: the `pre_shell` rule (contract.json). It reads the event once and normalises the command once
# (lib/hook.sh), then runs each rule below in its own subshell, cheapest first; the first objection denies, naming
# that rule's off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is skipped with one stderr line;
# credentials handles its own failures and denies the commands it scans when it cannot scan them.
# Everywhere: source-edit, credentials, and too-complex (a command the parser cannot read);
# `owner-only`, `launchers`, `destructive-git`, `pr-draft`, `commit-format` and the demoted `local-pr-ref` and `pr-repo` run
# before it, in `elcap hook`'s own process (`shell-guard-py`, which parses the command first and denies too-complex alike);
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

# The commits the loaded `git push` publishes, as gitleaks `--log-opts`, in REVS: every local branch and tag for
# `--all`, `--branches`, `--tags`, `--mirror`, the matching refspec `:`, a glob refspec, and a push naming no refspec in
# a repo whose config pushes more than the current branch (`push.default=matching`, a `remote.<name>.push`); else the
# local side of each refspec after the remote (`tag <name>` is that tag; `:dst` and `--delete` publish nothing), or the
# current branch when none is named; minus what any remote has. A local side that names no commit denies.
push_revs() {
  local word only=0 skip=0 remote=0 tag=0 named=0 src sha wide="--branches --tags --not --remotes"
  REVS=""
  for word in ${GIT_ARGS[@]+"${GIT_ARGS[@]}"}; do
    if [ "$skip" = 1 ]; then skip=0; continue; fi
    case "$only$word" in
      0--) only=1; continue ;;
      0--all | 0--branches | 0--tags | 0--mirror) REVS=$wide; return 0 ;;
      0-d | 0--delete) REVS=""; return 0 ;;
      0-o | 0--push-option | 0--repo | 0--receive-pack | 0--exec) skip=1; continue ;;
      0-*) continue ;;
    esac
    if [ "$remote" = 0 ]; then remote=1; continue; fi
    if [ "$tag" = 0 ] && [ "$word" = tag ]; then tag=1; continue; fi
    src=${word#+}
    case "$src" in : | *'*'*) REVS=$wide; return 0 ;; esac  # the matching refspec and a glob publish many branches
    if [ "$tag" = 1 ]; then src=refs/tags/$word tag=0; else src=${src%%:*}; fi
    named=1
    [ -n "$src" ] || continue
    sha=$(git -C "$REPO" rev-parse --verify -q "$src^{commit}") \
      || deny "Push blocked: '$word' names no local branch, tag or commit in $REPO, so the secret scan cannot tell what this push publishes. Push a local ref by name."
    REVS=${REVS:+$REVS }$sha  # gitleaks splits on each space: an empty word makes its git fail, and it exits 0
  done
  if [ "$named" = 0 ]; then
    case "$(git -C "$REPO" config --get push.default 2>/dev/null)" in matching) REVS=$wide; return 0 ;; esac
    if git -C "$REPO" config --get-regexp '^remote\..*\.push$' >/dev/null 2>&1; then REVS=$wide; return 0; fi
    REVS=HEAD
  fi
  [ -z "$REVS" ] || REVS+=" --not --remotes"
}

# `hook_git_added ARGS...` failed: deny the commit with the git command and git's message, read by running it again.
deny_unread() {
  local said
  said=$(hook_git_added "$@" 2>&1 >/dev/null) || :
  deny "Commit blocked: the secret scan could not read what this command commits, so it was not checked: ${said%%$'\n'*}. Stage only paths inside this repository, then commit."
}

# The staged additions a commit creates. During a merge, `AUTO_MERGE` is Git's automatic result; only
# its difference from the index was written by conflict resolution, so scanning it avoids re-scanning
# either already-committed parent. Without that tree, fall back to the full staged diff.
credential_diff() {
  local auto
  if git -C "$REPO" rev-parse -q --verify MERGE_HEAD >/dev/null 2>&1; then
    auto=$(git -C "$REPO" rev-parse -q --verify AUTO_MERGE) || auto=""
    [ -z "$auto" ] || { git -C "$REPO" diff --cached -U0 "$auto" --; return; }
  fi
  git -C "$REPO" diff --cached -U0
}

# A secret in what `git commit` records (the index, the working tree with `-a`, what a `git add` in the same command
# stages, resolved in that segment's directory), or in the commits `git push` and `gh pr create` publish
# (`push_revs`; the current branch for `gh pr create`), scanned by gitleaks.
# Without gitleaks, or when a scan cannot run, only those commands are denied; a failed git read names git's message.
rule_credentials() {
  local i=0 k commits="" adds="" pushes="" added="" staged gitleaks rc
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    if hook_gh && [ "$GH_CMD $GH_SUB" = "pr create" ]; then pushes+=" $((i - 1))"; fi
    hook_git || continue
    case "$GIT_SUB" in commit) commits+=" $((i - 1))" ;; add) adds+=" $((i - 1))" ;; push) pushes+=" $((i - 1))" ;; esac
  done
  [ -n "$commits$pushes" ] || return 0
  gitleaks=$(command -v gitleaks || echo "$HOME/.agent/bin/gitleaks")
  [ -x "$gitleaks" ] || deny "Blocked: gitleaks is not installed, so this commit or push cannot be scanned for secrets. Run install.sh."
  # A gitleaks exit other than 0 or 3 ends the rule with an error, and `rule` denies the command. A commit whose index
  # git cannot read is not scanned (one stderr line): the push scan still runs before anything is published.
  for k in $pushes; do
    hook_seg "$k"
    REVS="HEAD --not --remotes"
    if hook_git; then hook_repo "$GIT_TREE"; [ -z "$REPO" ] || push_revs; else hook_repo "$SEG_DIR"; fi
    [ -n "$REPO" ] && [ -n "$REVS" ] || continue
    rc=0
    "$gitleaks" git --no-banner --exit-code 3 -l error --log-opts="$REVS" "$REPO" >/dev/null 2>&1 || rc=$?
    [ "$rc" != 3 ] || deny 'Push blocked: a commit this push publishes, not yet on any remote, contains a credential-like token or private key (gitleaks). Remove it from history; rotate it if it was real.'
    [ "$rc" = 0 ] || return 1
  done
  [ -n "$commits" ] || return 0
  for k in $adds $commits; do
    hook_seg "$k"
    hook_git
    hook_repo "$GIT_TREE"
    [ -n "$REPO" ] || continue
    if [ "$GIT_SUB" = add ]; then
      added+=$'\n'$(hook_git_added "$REPO" yes ${GIT_ARGS[@]+"${GIT_ARGS[@]}"}) || deny_unread "$REPO" yes ${GIT_ARGS[@]+"${GIT_ARGS[@]}"}
      continue
    fi
    if ! staged=$(credential_diff 2>/dev/null); then
      printf 'shell: credentials: cannot read the git index in %s; this commit is not scanned\n' "$REPO" >&3
      continue
    fi
    added+=$'\n'$(hook_plus_lines <<<"$staged")
    if hook_git_arg '^(--all|-[A-Za-z]*a[A-Za-z]*)$'; then added+=$'\n'$(hook_git_added "$REPO" no) || deny_unread "$REPO" no; fi
  done
  rc=0
  printf '%s\n' "$added" | "$gitleaks" stdin --no-banner --exit-code 3 -l error >/dev/null 2>&1 || rc=$?
  [ "$rc" != 3 ] || deny 'Commit blocked: changes being committed contain a credential-like token or private key (gitleaks). Remove it; rotate it if it was real.'
  [ "$rc" = 0 ] || return 1
}

# Run rule $1 in its own subshell unless its off switch is set ($2: the switch's suffix); deny on its objection.
# A rule that fails is skipped with one stderr line, except credentials, which fails closed.
# A rule's own stderr is discarded; a line it means to show goes to fd 3. The substitution stands alone, not in an
# `||` list: bash 5.2 ignores `set -e` inside a substitution there, so errexit would hold on one platform only.
rule() {
  local out rc switch=EL_CAPITAN_GUARD_$2
  [ "${!switch:-}" != off ] || return 0
  out=$(set -e; "rule_${1//-/_}" 3>&2 2>/dev/null)
  rc=$?
  HOOK_NAME=$1
  [ -z "$out" ] || hook_deny "$out"
  [ "$rc" = 0 ] || [ "$1" != credentials ] || hook_deny "Blocked: the secret scan failed (exit $rc), so this commit or push was not checked."
  [ "$rc" = 0 ] || printf '%s: rule %s failed (exit %s); skipped\n' shell "$1" "$rc" >&2
}

HOOK_NAME=too-complex
hook_segments "$cmd"
[ -z "$HOOK_UNPARSED" ] || hook_deny "Blocked: the guard could not parse this command $HOOK_UNPARSED."
rule source-edit SOURCE_EDIT
rule credentials CREDENTIALS
hook_allow
