#!/usr/bin/env bash
# Run the test suite in the project's dev environment (the `dev` group of pyproject.toml, pinned in uv.lock).
# Usage: bash evals/test.sh [-n auto] [pytest arguments]   (needs uv)
# Every test fails after 60 s, so a hung test is a named failure, not a silent wait; a later `--timeout N`
# overrides it. Tests run offline: an install into a throwaway HOME reuses this uv cache and interpreter.
# Under `-n`, an idle worker steals queued tests from a busy one (`--dist worksteal`), so a run of slow neighbours
# in collection order never ends up serial on one worker; a later `--dist` overrides it.
# `--changed [BASE]` (first argument) runs only the suites the change since BASE (default origin/main) reaches,
# as `changed_tests.py` selects them: a local fast tier; CI and the change's verification run everything.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
command -v uv >/dev/null 2>&1 || { echo "test.sh: install uv to run the suite" >&2; exit 2; }
if [ "${1:-}" = "--changed" ]; then
    shift
    base=origin/main
    if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then base=$1; shift; fi
    suites=$(python3 -I evals/changed_tests.py "$base") || exit 2
    if [ -n "$suites" ]; then
        echo "test.sh: --changed since $base runs $(printf '%s\n' "$suites" | wc -l | tr -d ' ') suite(s)" >&2
        # shellcheck disable=SC2086 # one path per line, none with spaces
        set -- "$@" $suites
    else
        echo "test.sh: --changed found no change since $base; running every suite" >&2
    fi
fi
uv sync --frozen --managed-python --quiet
UV_CACHE_DIR="$(uv cache dir)" UV_PYTHON_INSTALL_DIR="$(uv python dir)" UV_OFFLINE=1 \
    exec uv run --frozen --managed-python pytest --timeout 60 --dist worksteal "$@"
