#!/usr/bin/env python3
"""The pipeline against a plain agent on closed issues of another repository (#138).

Each case is an issue a merged PR fixed with unit tests. Both arms start from the PR's base commit in one dedicated
worktree and get the issue's title and body; neither sees the fix. Afterwards the fix PR's own test files (the hidden
tests) are checked out over the arm's change and run.

- `plain`: Claude Code with the target repository's own `AGENTS.md`/`CLAUDE.md` and nothing of el-capitan: user
  settings (hooks), skills, and MCP servers are off (`PLAIN_FLAGS`).
- `crew`: the same session with the installed el-capitan setup, asked to review its change and address the review.

    uv run python evals/pipeline/arms.py prepare <cases.json>          # fill each case's base and hidden tests
    uv run python evals/pipeline/arms.py run <cases.json> --worktree <path> [--arm plain|crew] [--case <id> ...]
        [--model sonnet] [--budget 5] [--total-budget 30]
    uv run python evals/pipeline/arms.py blind <run dir>               # diffs as A/B for a human defect review
    uv run python evals/pipeline/arms.py report <run dir> [--out artifacts/evals/<name>.md]

Runs live under `~/.agent/evals/arms/<cases stem>[-<model>]/<case>/<arm>/`: `result.json` (the session's cost, tokens, turns and
duration), `change.diff`, `tests.log` and `outcome.json`. Spends one headless session per case and arm, so it runs by
hand, never in CI. Neither arm has a human in the loop, so interventions are zero by construction; the report says so.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from crew.lib.runtime import RuntimePaths

ARMS = ("plain", "crew")
PLAIN_FLAGS = ["--setting-sources", "project,local", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands"]
UNIT_TEST = re.compile(r"(\.test\.[jt]sx?$|/__tests__/.+\.[jt]sx?$)")
SETUP_TIMEOUT, SESSION_TIMEOUT, TEST_TIMEOUT = 3600, 5400, 1800  # seconds
TASK = """Fix this GitHub issue of {repo} in the current checkout. Change the code and add or update unit tests for the
fix; run the relevant tests. No human is available during this task: make each decision yourself and finish.

Issue #{number}: {title}

{body}
"""
# The skills are named: inside a task prompt, "review your changes" reads as a self-check and loads no review skill.
CREW_STEPS = """
When the fix is done and its tests pass, use the crew-review skill to review your local changes, then the
crew-address-review skill to address its findings: fix each finding you judge real, and leave the others with a
one-line reason. Do not commit."""
PLAIN_STEPS = "\nDo not commit."


def sh(argv: list[str], cwd: Path, timeout: float, log: Path | None = None) -> subprocess.CompletedProcess:
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    if log:
        log.write_text(f"$ {' '.join(argv)}\nexit {done.returncode}\n{done.stdout}\n{done.stderr}", encoding="utf-8")
    return done


def gh_json(*argv: str) -> dict:
    done = subprocess.run(["gh", *argv], capture_output=True, text=True, timeout=120)
    if done.returncode:
        raise SystemExit(f"arms: gh {' '.join(argv)} failed: {done.stderr.strip()}")
    return json.loads(done.stdout)


def prepare(path: Path) -> None:
    """Fill each case's `base` (the fix's parent), `fix` (its merge commit), `tests` (its unit test files) and the
    issue's `title` and `body`, from `repo`, `issue` and `fix_pr`; a case already filled is kept."""
    cases = json.loads(path.read_text(encoding="utf-8"))
    for case in cases:
        if case.get("base") and case.get("tests"):
            continue
        pr = gh_json("pr", "view", str(case["fix_pr"]), "--repo", case["repo"], "--json", "mergeCommit,files,state")
        if pr["state"] != "MERGED":
            raise SystemExit(f"arms: {case['id']}: PR {case['fix_pr']} is {pr['state']}")
        issue = gh_json("issue", "view", str(case["issue"]), "--repo", case["repo"], "--json", "title,body")
        case["fix"] = pr["mergeCommit"]["oid"]
        case["base"] = case["fix"] + "^"
        case["tests"] = sorted(file["path"] for file in pr["files"] if UNIT_TEST.search(file["path"]))
        case["title"], case["body"] = issue["title"], issue["body"]
        if not case["tests"]:
            raise SystemExit(f"arms: {case['id']}: PR {case['fix_pr']} changes no unit test file")
    path.write_text(json.dumps(cases, indent=1) + "\n", encoding="utf-8")


def reset(worktree: Path, commit: str) -> None:
    """The worktree at `commit` with no change and no untracked file; ignored files (dependencies, builds) stay."""
    for argv in (["checkout", "-q", "--detach", "--force", commit], ["reset", "-q", "--hard", commit], ["clean", "-q", "-fd"]):
        done = sh(["git", *argv], worktree, 600)
        if done.returncode:
            raise SystemExit(f"arms: git {' '.join(argv)} in {worktree}: {done.stderr.strip()}")


def session(case: dict, arm: str, worktree: Path, budget: float, model: str, out: Path) -> dict:
    prompt = TASK.format(repo=case["repo"], number=case["issue"], title=case["title"], body=case["body"]) + (CREW_STEPS if arm == "crew" else PLAIN_STEPS)
    argv = ["claude", "-p", "--output-format", "json", "--permission-mode", "acceptEdits", "--allowedTools", "Bash", "--max-budget-usd", str(budget)]
    argv += ["--model", model] if model else []  # the same model for both arms, so the comparison stays fair
    argv += PLAIN_FLAGS if arm == "plain" else []
    start = time.time()
    try:
        done = sh([*argv, prompt], worktree, SESSION_TIMEOUT)
        result = json.loads(done.stdout) if done.stdout.strip().startswith("{") else {"error": done.stderr[-2000:], "exit": done.returncode}
    except subprocess.TimeoutExpired:
        result = {"error": f"no answer in {SESSION_TIMEOUT} s"}
    result["wall_seconds"] = round(time.time() - start)
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def reviews_of(worktree: Path, since: float) -> int:
    """The crew reviews of `worktree` started at or after `since`: review folders whose manifest names it as `root`."""
    found = 0
    for manifest in RuntimePaths.default().reviews.glob("*/*/manifest.json"):
        try:
            if manifest.stat().st_mtime >= since and json.loads(manifest.read_text(encoding="utf-8")).get("root") == str(worktree):
                found += 1
        except (OSError, ValueError):
            continue
    return found


def change(worktree: Path, base: str) -> str:
    sh(["git", "add", "-A", "-N"], worktree, 600)  # untracked files into the diff, nothing staged
    return sh(["git", "diff", base], worktree, 600).stdout


def hidden_tests(case: dict, worktree: Path, out: Path) -> bool:
    """The fix PR's unit test files over the arm's change, run with the case's test command; True when they pass."""
    if sh(["git", "checkout", case["fix"], "--", *case["tests"]], worktree, 600).returncode:
        return False
    command = case.get("test_command") or ["node", "scripts/jest", "--ci"]
    try:
        return sh([*command, *case["tests"]], worktree, TEST_TIMEOUT, out / "tests.log").returncode == 0
    except subprocess.TimeoutExpired:
        (out / "tests.log").write_text(f"no result in {TEST_TIMEOUT} s\n", encoding="utf-8")
        return False


def spent(root: Path) -> float:
    """The summed cost of every recorded session under `root`."""
    paths = root.glob("*/*/outcome.json") if root.is_dir() else []
    return sum(json.loads(path.read_text(encoding="utf-8")).get("cost_usd") or 0 for path in paths)


def run(path: Path, worktree: Path, arms: list[str], only: list[str], budget: float, model: str = "", total: float = 0) -> None:
    """Each case's arms in turn; with `total`, no session starts once the run's recorded cost reaches it."""
    cases = [case for case in json.loads(path.read_text(encoding="utf-8")) if not only or case["id"] in only]
    root = RuntimePaths.default().agent / "evals" / "arms" / (path.stem + (f"-{model}" if model else ""))  # one model per report
    for case in cases:
        if not case.get("base"):
            raise SystemExit(f"arms: {case['id']} has no base: run prepare first")
        for arm in arms:
            out = root / case["id"] / arm
            if (out / "outcome.json").is_file():
                print(f"{case['id']} {arm}: recorded, skipped")
                continue
            if total and (cost := spent(root)) >= total:
                print(f"stopped: ${cost:.2f} spent reaches the --total-budget ${total:.2f}; {case['id']} {arm} and later not run")
                return
            out.mkdir(parents=True, exist_ok=True)
            reset(worktree, case["base"])
            setup = case.get("setup") or ["node", "scripts/kbn", "bootstrap"]  # Kibana's AGENTS.md setup step
            if sh(setup, worktree, SETUP_TIMEOUT, out / "setup.log").returncode:
                raise SystemExit(f"arms: {case['id']}: setup failed, see {out / 'setup.log'}")
            started = time.time()
            result = session(case, arm, worktree, budget, model, out)
            reviews = reviews_of(worktree, started)
            (out / "change.diff").write_text(change(worktree, case["base"]), encoding="utf-8")
            passed = hidden_tests(case, worktree, out)
            outcome = {"tests_pass": passed, "cost_usd": result.get("total_cost_usd"), "turns": result.get("num_turns"), "reviews": reviews,
                       "usage": result.get("usage"), "wall_seconds": result["wall_seconds"], "error": result.get("error") or result.get("is_error")}
            (out / "outcome.json").write_text(json.dumps(outcome, indent=1) + "\n", encoding="utf-8")
            skipped = " (WARNING: no crew review ran)" if arm == "crew" and not reviews else ""
            print(f"{case['id']} {arm}: tests {'pass' if passed else 'fail'}, ${outcome['cost_usd']}, {outcome['wall_seconds']} s{skipped}")
            reset(worktree, case["base"])


def blind(root: Path, seed: int = 138) -> Path:
    """Per case, the two arms' diffs as `A.diff` and `B.diff` in a random order, a sheet to count the defects a
    human finds in each, and the order in `blind.key.json`."""
    order: dict[str, dict[str, str]] = {}
    lines = [
        "# Blind defect review",
        "",
        "Per case, read `A.diff` and `B.diff` and count the defects in each (a bug, a missed requirement, a broken",
        "convention a reviewer would block on). Leave the key closed until done.",
        "",
    ]
    for case in sorted(p for p in root.iterdir() if p.is_dir() and all((p / arm / "change.diff").is_file() for arm in ARMS)):
        arms = list(ARMS)
        random.Random(f"{seed}:{case.name}").shuffle(arms)  # noqa: S311 - a reproducible order, not a secret
        order[case.name] = dict(zip("AB", arms, strict=True))
        for letter, arm in order[case.name].items():
            (case / f"{letter}.diff").write_text((case / arm / "change.diff").read_text(encoding="utf-8"), encoding="utf-8")
        lines += [f"## {case.name}", "", "A defects:", "B defects:", "notes:", ""]
    (root / "blind.key.json").write_text(json.dumps(order, indent=1) + "\n", encoding="utf-8")
    (root / "blind.md").write_text("\n".join(lines), encoding="utf-8")
    return root / "blind.md"


def defects(root: Path) -> dict[str, dict[str, int]]:
    """Case → arm → the defects counted in `blind.md`; a case not counted yet is absent."""
    sheet, key = root / "blind.md", root / "blind.key.json"
    if not sheet.is_file() or not key.is_file():
        return {}
    order, found = json.loads(key.read_text(encoding="utf-8")), {}
    for block in re.split(r"^## ", sheet.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]:
        name = block.splitlines()[0].strip()
        counts = {letter: re.search(rf"^{letter} defects:[ \t]*(\d+)", block, re.MULTILINE) for letter in "AB"}
        if name in order and all(counts.values()):
            found[name] = {order[name][letter]: int(match.group(1)) for letter, match in counts.items() if match}
    return found


def report(root: Path) -> str:
    rows = {arm: [] for arm in ARMS}
    for case in sorted(p for p in root.iterdir() if p.is_dir()):
        for arm in ARMS:
            if (case / arm / "outcome.json").is_file():
                rows[arm].append({"case": case.name, **json.loads((case / arm / "outcome.json").read_text(encoding="utf-8"))})
    counted = defects(root)
    both = sorted({row["case"] for row in rows["plain"]} & {row["case"] for row in rows["crew"]})
    unreviewed = [row["case"] for row in rows["crew"] if row["case"] in both and not row.get("reviews")]
    lines = [f"# Pipeline against a plain agent: {root.name}, {date.today().isoformat()}", "",
             f"Cases with both arms recorded: {len(both)}. Interventions: 0 in both arms by construction (headless, no human).",
             f"Crew arms where no crew review ran (not the pipeline): {', '.join(unreviewed) or 'none'}.", "",
             "| Arm | Hidden tests pass | Cost (USD) | Output tokens | Wall time (min) | Defects found by a human |", "|---|---|---|---|---|---|"]
    for arm in ARMS:
        kept = [row for row in rows[arm] if row["case"] in both]
        cost = sum(row.get("cost_usd") or 0 for row in kept)
        tokens = sum(((row.get("usage") or {}).get("output_tokens") or 0) for row in kept)
        minutes = sum(row.get("wall_seconds") or 0 for row in kept) / 60
        found = [counted[case][arm] for case in both if case in counted]
        human = f"{sum(found)} over {len(found)} cases" if found else "not counted yet"
        lines.append(f"| {arm} | {sum(row['tests_pass'] for row in kept)}/{len(kept)} | {cost:.2f} | {tokens} | {minutes:.0f} | {human} |")
    lines += ["", "| Case | plain tests | crew tests | plain $ | crew $ |", "|---|---|---|---|---|"]
    for case in both:
        plain, crew = (next(row for row in rows[arm] if row["case"] == case) for arm in ARMS)
        tests = " | ".join("pass" if row["tests_pass"] else "fail" for row in (plain, crew))
        lines.append(f"| {case} | {tests} | {plain.get('cost_usd') or 0:.2f} | {crew.get('cost_usd') or 0:.2f} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("cases", type=Path)
    running = commands.add_parser("run")
    running.add_argument("cases", type=Path)
    running.add_argument("--worktree", type=Path, required=True)
    running.add_argument("--arm", choices=ARMS, action="append")
    running.add_argument("--case", action="append", default=[], help="run only this case (repeatable)")
    running.add_argument("--budget", type=float, default=5.0, help="USD cap per session")
    running.add_argument("--model", default="", help="the model both arms run on, e.g. sonnet (default: the account's)")
    running.add_argument("--total-budget", type=float, default=0, help="USD: start no session once the run has spent this")
    commands.add_parser("blind").add_argument("root", type=Path)
    reporting = commands.add_parser("report")
    reporting.add_argument("root", type=Path)
    reporting.add_argument("--out", type=Path)
    options = parser.parse_args(argv)
    if options.command == "prepare":
        prepare(options.cases)
    elif options.command == "run":
        run(options.cases, options.worktree.resolve(), options.arm or list(ARMS), options.case, options.budget, options.model, options.total_budget)
    elif options.command == "blind":
        print(blind(options.root))
    else:
        text = report(options.root)
        if options.out:
            options.out.parent.mkdir(parents=True, exist_ok=True)
            options.out.write_text(text, encoding="utf-8")
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
