#!/usr/bin/env bash
# The `session_start` refresh rule: re-render each installed agent file (the read-only agents with the MCP servers)
# that no longer matches its source in the installed checkout and the mcp config (`harness_install refresh`), so a
# `git pull`, a persona edit or a config change reaches this session without a re-install. The Python code is a copy,
# not an editable install, so it warns when the checkout's HEAD moved past the installed revision. Never blocks: every
# path exits 0; one line when it rewrote files, found the code stale, or failed.
set -uo pipefail
py="$HOME/.agent/venv/bin/python"
[ -x "$py" ] && [ -f "$HOME/.agent/install-manifest.json" ] || exit 0
err=$(mktemp) || exit 0
out=$("$py" -m crew.harness.install.harness_install refresh "$HOME" 2>"$err") || \
  printf 'agents-refresh: %s\n' "$(head -n 1 "$err")" >&2
rm -f "$err"
[ -n "$out" ] && printf '%s\n' "$out"
exit 0
