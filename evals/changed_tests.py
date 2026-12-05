"""Print the test files a change reaches, for `test.sh --changed`: a fast local tier, never CI's.

A test file is selected when it changed, or when its text names a changed file: a Python module by its
stem (`review_plan`) or the stem of any `src/crew` module importing it, any other file by its repo path
or its skill, agent or hook folder. `__init__` stems are too common to match and are skipped. A change to
shared test or build plumbing selects every suite. An empty change prints nothing, and test.sh then
runs everything, so the tier never reports a pass it did not earn.
Usage: python3 evals/changed_tests.py [BASE]   (BASE defaults to origin/main)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A change here can break any suite.
EVERYTHING = ("evals/conftest.py", "evals/test.sh", "evals/pyproject.toml", "evals/uv.lock", "pyproject.toml", "uv.lock", "evals/tools/cli_runner.py")
FOLDERS = ("skills", "agents", "hooks", "rules", "addons")


def git(*args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True)
    return [line for line in done.stdout.splitlines() if line]


def changed(base: str) -> set[str]:
    """Committed since the merge base, staged, unstaged and untracked paths."""
    fork = git("merge-base", "HEAD", base)[0]
    paths = git("diff", "--name-only", fork) + git("ls-files", "--others", "--exclude-standard")
    return set(paths)


def tokens(path: str) -> set[str]:
    """What a test's text would name to reach `path`."""
    found = {path}
    if path.endswith(".py"):
        found.add(Path(path).stem)
    parts = path.split("/")
    if parts[0] in FOLDERS and len(parts) > 2:  # a folder, an item, a file
        found.add(parts[-2] if parts[0] == "addons" else parts[1])
    return found


IMPORT = re.compile(r"^\s*(?:from\s+[\w.]*\b(\w+)\s+import\s+([\w, ()]+)|import\s+([\w.]+))", re.MULTILINE)


def importers(stems: set[str]) -> set[str]:
    """`stems` plus every `src/crew` module that imports one of them, transitively."""
    sources = {path.stem: path.read_text(encoding="utf-8", errors="replace") for path in (ROOT / "src/crew").rglob("*.py")}
    named = {
        stem: {word for match in IMPORT.finditer(text) for group in match.groups() if group for word in re.findall(r"\w+", group)}
        for stem, text in sources.items()
    }
    reached, frontier = set(stems), set(stems)
    while frontier:
        frontier = {stem for stem, words in named.items() if stem not in reached and words & frontier}
        reached |= frontier
    return reached


def selected(paths: set[str]) -> list[str]:
    tests = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "evals").rglob("test_*.py"))
    if any(path in EVERYTHING for path in paths):
        return tests
    wanted = set().union(*(tokens(path) for path in paths)) if paths else set()
    wanted |= importers({Path(path).stem for path in paths if path.startswith("src/crew/") and path.endswith(".py")})
    wanted.discard("__init__")
    picked = []
    for test in tests:
        text = (ROOT / test).read_text(encoding="utf-8", errors="replace")
        if test in paths or any(token in text for token in wanted):
            picked.append(test)
    return picked


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    try:
        paths = changed(base)
    except (subprocess.CalledProcessError, IndexError) as error:
        print(f"changed_tests: cannot diff against {base}: {error}", file=sys.stderr)
        return 2
    print("\n".join(selected(paths)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
