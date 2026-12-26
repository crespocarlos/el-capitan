#!/usr/bin/env bash
# The bash rules of hooks/guard/shell.sh as they stood before they moved to Python (destructive-git, pr-draft,
# local-pr-ref, pr-repo), kept for tests/test_guard_git_rules.py, which compares them with the Python rules. The one change:
# the two loops over `GH_ARGS` are written `${GH_ARGS[@]+"${GH_ARGS[@]}"}`. The original `"${GH_ARGS[@]}"` is an unbound
# variable under `set -u` in bash 3.2 (macOS /bin/bash) when `gh pr create` or `gh pr ready` has no further word, so there
# the rule crashed and was skipped, and the bare command passed; bash 4.4 and later denied it. The Python rule denies it.
# The last pull request of the port deletes this file with that test.
# shellcheck shell=bash disable=SC2329

deny() {
  printf '%s\n' "$1"
  exit 0
}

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

rule_pr_draft() {
  local i=0 word skip=0 draft undo
  while [ "$i" -lt "${#HOOK_SEGS[@]}" ]; do
    hook_seg "$i"
    i=$((i + 1))
    hook_gh || continue
    if [ "$GH_CMD $GH_SUB" = "pr ready" ]; then
      undo=0
      for word in ${GH_ARGS[@]+"${GH_ARGS[@]}"}; do [ "$word" != --undo ] || undo=1; done
      [ "$undo" = 1 ] && continue
      deny 'PR blocked: mark it ready only after the user explicitly asks.'
    fi
    [ "$GH_CMD $GH_SUB" = "pr create" ] || continue
    skip=0
    draft=0
    for word in ${GH_ARGS[@]+"${GH_ARGS[@]}"}; do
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
