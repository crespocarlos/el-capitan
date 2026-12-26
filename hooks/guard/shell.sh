#!/usr/bin/env bash
# The shell guard: the `pre_shell` rule (contract.json). It reads the event once and normalises the command once
# (lib/hook.sh), then runs each rule below in its own subshell, cheapest first; the first objection denies, naming
# that rule's off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that crashes is skipped with one stderr line;
# credentials handles its own failures and denies the commands it scans when it cannot scan them.
# Everywhere: owner-only, launchers, destructive-git, pr-draft, commit-format, source-edit, credentials, and too-complex (a
# command the parser cannot read); a deny rule matches the command's prefix and misses
# `git -C <tree>`, the cwd and a write's target, which these parse. Demoted (`DEMOTED`): they run only where the
# harness's manifest declares no deny rule that holds in this mode (`deny_rules` false in the event); elsewhere its
# own deny and ask rules hold them.
# shellcheck disable=SC2329 # `rule` calls each `rule_*` function by a built name, and they call the helpers
set -uo pipefail
HOOK_NAME=shell
# shellcheck source=../lib/hook.sh
. "$(dirname "$0")/../lib/hook.sh"
hook_input
cmd=$(hook_field command)
[ -n "$cmd" ] || hook_allow
HOOK_SUBJECT=$cmd
DEMOTED="local-pr-ref:LOCAL_PR_REF pr-repo:PR_REPO"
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

# `elcap doctor --mcp` (any `--m*` word, an abbreviation argparse accepts): the MCP role map, which sets every
# read-only agent's allowlist, so only the owner runs it, in their own terminal. Found by file name behind an
# interpreter, a wrapper, `sh -c` or `$(...)`.
rule_owner_only() {
  case "$cmd" in *--m*) ;; *) return 0 ;; esac
  local i=0 tool word
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    tool=""
    for word in "${SEG_WORDS[@]}"; do
      if [ -z "$tool" ]; then
        case "${word##*/}" in elcap_doctor.py) tool=doctor ;; elcap) tool=elcap ;; esac
        continue
      fi
      if [ "$tool" = elcap ]; then
        [ "$word" = doctor ] && tool=doctor || tool=""
        continue
      fi
      case "$word" in --m*) deny "Owner only: elcap doctor --mcp writes the MCP role map, which sets every read-only agent's allowlist; report the fix, and the owner runs it in their own terminal." ;; esac
    done
  done
}

# `reset --hard`, `clean` with force, and force pushes (`-f`, `--force`, a `+ref`, also next to
# `--force-with-lease`; `--force-if-includes` without a lease).
rule_destructive_git() {
  local i=0 force='^(--force|-[A-Za-z]*f[A-Za-z]*)$'
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    hook_git || continue
    case "$GIT_SUB" in
      reset) if hook_git_arg '^--hard$'; then deny 'Destructive git command blocked: git reset --hard discards uncommitted work.'; fi ;;
      clean) if hook_git_arg "$force"; then deny 'Destructive git command blocked: git clean with force deletes untracked files.'; fi ;;
      push)
        if hook_git_arg "$force" || hook_git_arg '^\+.+$' \
          || { hook_git_arg '^--force-if-includes$' && ! hook_git_arg '^--force-with-lease(=.*)?$'; }; then
          deny 'Force push blocked. Use --force-with-lease alone, or ask the user to confirm.'
        fi ;;
    esac
  done
}

# Demoted: `gh pr checkout` puts a PR into the working checkout, so a review reads the author's tree.
rule_local_pr_ref() {
  local i=0
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    if hook_gh && [ "$GH_CMD" = pr ]; then
      # shellcheck disable=SC2016 # the backticks and $ in the message are literal text
      case "$GH_SUB" in checkout | co) deny 'Pulling a PR into the local checkout is blocked. Read it with `gh pr diff <n>` and `gh api "repos/<owner>/<repo>/contents/<path>?ref=<headSHA>"`.' ;; esac
    fi
  done
}

# Demoted: `gh pr create` without `--repo` in a repository with an `upstream` remote, whose target is implied.
rule_pr_repo() {
  local i=0 word named
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    hook_gh && [ "$GH_CMD $GH_SUB" = "pr create" ] || continue
    named=0
    for word in "${SEG_WORDS[@]}"; do case "$word" in --repo | --repo=* | -R*) named=1 ;; esac; done
    hook_repo "$SEG_DIR"
    if [ "$named" = 0 ] && [ -n "$REPO" ] && git -C "$REPO" remote get-url upstream >/dev/null 2>&1; then
      deny 'PR blocked: an upstream remote exists, so pass --repo explicitly. Target upstream unless the user chose origin.'
    fi
  done
}

# A PR created by an agent must stay a draft until the user asks to mark it ready.
rule_pr_draft() {
  local i=0 word skip=0 draft undo
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    hook_gh || continue
    if [ "$GH_CMD $GH_SUB" = "pr ready" ]; then
      undo=0
      for word in "${GH_ARGS[@]}"; do [ "$word" != --undo ] || undo=1; done
      [ "$undo" = 1 ] && continue
      deny 'PR blocked: mark it ready only after the user explicitly asks.'
    fi
    [ "$GH_CMD $GH_SUB" = "pr create" ] || continue
    skip=0
    draft=0
    for word in "${GH_ARGS[@]}"; do
      if [ "$skip" = 1 ]; then skip=0; continue; fi
      [ "$word" = -- ] && break
      case "$word" in
        -d | --draft) draft=1 ;;
        -a | --assignee | -B | --base | -b | --body | -F | --body-file | -H | --head | -l | --label | -m | --milestone | --project | --recover | -r | --reviewer | --repo | --template | -t | --title)
          skip=1 ;;
      esac
    done
    [ "$draft" = 1 ] || deny 'PR blocked: open it as a draft. The user must ask before it is marked ready.'
  done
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

# A commit subject in a repository whose own history is Conventional Commits (at least 14 of its last 20 subjects)
# must be one too: `type(scope): summary`, at most 72 characters, no trailing period. Read from `-m`/`--message`
# (a `$(cat <<EOF ...)` heredoc included) or `-F`/`--file`; a reused message (`-C`, `-c`, `--fixup`, `--squash`,
# `--no-edit`) and a message from an editor are not checked. Elsewhere the repository's own format holds.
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

# The command a segment runs, behind any runner, its options, assignments and durations: `elcap <command>` through the
# launcher under ~/.agent/bin (any spelling of HOME, relative to the segment's directory, or found on PATH) or `-m elcap_`
# is denied; an agent calls the MCP tools instead. The commands marked `agent_shell` in tools.json stay open (install's
# list beside this lib, else the checkout's catalog), and so do plain `elcap` and `elcap --help`.
rule_launchers() {
  case "$cmd" in *elcap*) ;; *) return 0 ;; esac
  local i=0 j word path open sub
  open=$(cat "$HOOK_LIB/agent-shell.txt" 2>/dev/null || jq -er '.tools[] | select(.agent_shell) | .name' "$HOOK_LIB/../../src/tools.json")
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    j=0
    while [ "$j" -lt "${#SEG_WORDS[@]}" ]; do
      word=${SEG_WORDS[$j]}
      j=$((j + 1))
      case "$word" in -m) case "${SEG_WORDS[$j]:-}" in core.*elcap_* | harness.*elcap_* | lib.*elcap_* | scripts.*elcap_* | tools.*elcap_*) deny "Blocked: -m ${SEG_WORDS[$j]} is el-capitan's code; use the elcap MCP tool." ;; esac ;; esac
      case "${word##*/}" in python* | bash | sh | zsh | env | exec | nohup | timeout | uv | run | xargs | -* | *=* | [0-9]*) continue ;; esac
      break
    done
    case "$word" in /* | '~'/* | '$'*) path=$word ;; */*) path=$SEG_DIR/${word#./} ;; *) path=$(command -v -- "$word" 2>/dev/null || true) ;; esac
    case "$path" in */.agent/bin/elcap) ;; *) continue ;; esac
    sub=${SEG_WORDS[$j]:-}
    case "$sub" in '' | -*) continue ;; esac
    grep -qxF -- "$sub" <<<"$open" || deny "Blocked: elcap $sub is an el-capitan command; use the elcap MCP tool."
  done
}

# Run rule $1 in its own subshell unless its off switch is set ($2: the switch's suffix); deny on its objection.
# A rule that fails is skipped with one stderr line, except credentials and launchers, which fail closed.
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
  [ "$rc" = 0 ] || [ "$1" != launchers ] || hook_deny "Blocked: the launchers check failed (exit $rc), so this command was not checked."
  [ "$rc" = 0 ] || printf '%s: rule %s failed (exit %s); skipped\n' shell "$1" "$rc" >&2
}

HOOK_NAME=too-complex
hook_segments "$cmd"
[ -z "$HOOK_UNPARSED" ] || hook_deny "Blocked: the guard could not parse this command $HOOK_UNPARSED."
rule owner-only OWNER_ONLY
rule launchers LAUNCHERS
rule destructive-git DESTRUCTIVE_GIT
rule pr-draft PR_DRAFT
rule commit-format COMMIT_FORMAT
rule source-edit SOURCE_EDIT
if [ "$HOOK_DENY_RULES" = 0 ]; then
  for pair in $DEMOTED; do rule "${pair%:*}" "${pair#*:}"; done
fi
rule credentials CREDENTIALS
hook_allow
