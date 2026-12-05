#!/usr/bin/env python3
"""The gate a general reviewer must pass before it replaces the lens personas.

    uv run python evals/reviewer/gate.py <run dir> [<run dir> ...] [--audit [--yes-spend]]

`--audit` first sends each keyword miss of the personas and the general reviewer to `score.py`'s judge (the same
rules and `audit.json` as `score.py --audit`; a dry count without `--yes-spend`), so wording decides no case for either
side. Merges the recorded replies of every run dir (a case's runs from all of them), then holds `reviewer-general` to:

1. **Per lens, no lower recall.** On each lens's cases, its catch rate is at least that lens's persona's, separately
   on the in-sample cases and on the blind ones (`build_blind.py`, written without seeing its prompt).
2. **No lost case.** Every case any persona or the plain arm caught in some run, the general reviewer catches in at
   least half of its runs.

It prints one line per lens and each lost case, then `rerun:` the cases whose verdict rests on one run and differs
between the general reviewer and the persona (pass them to `live.py --case`). Exit 0 when the gate passes, 1 when it
fails, 2 when the general reviewer or a persona has no recorded reply for a lens.
"""

from __future__ import annotations

import sys
from pathlib import Path

from score import GENERAL, PERSONAS, PLAIN, Case, Miss, audit, load_cases, pre_block, record, replies, tally

HERE = Path(__file__).resolve().parent


def blind_ids() -> set[str]:
    """The ids `build_blind.py` writes; none when it is absent."""
    try:
        import build_blind  # optional: the blind cases may not be built yet
    except ImportError:
        return set()
    return {str(case["id"]) for case in build_blind.CASES}


def recorded(row: dict) -> dict[str, list[bool]]:
    """A `tally` row's catches without the runs it has no reply for: in one run dir that is a miss, but across dirs a
    case recorded in only one of them would otherwise count a miss for each other dir. A tainted reply stays a miss.
    A miss the judge stored as `caught` (`--audit`) counts as a catch, for every judged arm alike."""
    missing, judged = set(row["missing"]), row.get("audit") or {}
    return {case_id: [hit or judged.get(f"{case_id}/run-{n}") == "caught"
                      for n, hit in zip(row["run_numbers"], hits, strict=True) if f"{case_id} run-{n}" not in missing]
            for case_id, hits in row["cases"].items()}


def unjudged(run_dir: Path, cases: list[Case]) -> dict[str, list[Miss]]:
    """Per judged arm (the personas and the general reviewer), each keyword miss with no stored verdict whose reply a
    judge can read: recorded, untainted, not a failure record, with a valid block or written before the block existed.
    The plain arm is left out: its replies have no block, and a plain catch only ever adds a case the gate guards."""
    from live import FAILED  # imported here: `live` imports `score`, which this module imports first

    found: dict[str, list[Miss]] = {}
    for arm, row in tally(run_dir, cases).items():
        if arm == PLAIN:
            continue
        for case in cases:
            hits = row["cases"].get(case.id)
            if hits is None:
                continue
            got = replies(run_dir, arm, case)
            runs = tuple(n for n, hit in zip(row["run_numbers"], hits, strict=True)
                         if not hit and f"{case.id}/run-{n}" not in row["audit"] and n in got and not got[n][1]
                         and not got[n][0].startswith(FAILED)
                         and (record(got[n][0], arm) is not None or pre_block(got[n][0])))
            if runs:
                found.setdefault(arm, []).append(Miss("UNAUDITED", case.id, runs))
    return found


def merged(run_dirs: list[Path], cases: list[Case]) -> dict[str, dict[str, list[bool]]]:
    """Arm → case → every recorded run's catch, across the run dirs."""
    found: dict[str, dict[str, list[bool]]] = {}
    for run_dir in run_dirs:
        for arm, row in tally(run_dir, cases).items():
            for case_id, hits in recorded(row).items():
                found.setdefault(arm, {}).setdefault(case_id, []).extend(hits)
    return found


def rate(hits: dict[str, list[bool]], ids: list[str]) -> float | None:
    """Mean over the cases of each case's share of caught runs; None when no case has a run."""
    shares = [sum(hits[case_id]) / len(hits[case_id]) for case_id in ids if hits.get(case_id)]
    return sum(shares) / len(shares) if shares else None


def gate(found: dict[str, dict[str, list[bool]]], cases: list[Case], blind: set[str]) -> tuple[int, list[str]]:
    general = found.get(GENERAL, {})
    lines, code = [], 0
    for lens in PERSONAS:
        own = found.get(lens, {})
        for part, ids in (("in-sample", [c.id for c in cases if c.lens == lens and c.id not in blind]),
                          ("blind", [c.id for c in cases if c.lens == lens and c.id in blind])):
            if not ids:
                continue
            mine, theirs = rate(general, ids), rate(own, ids)
            if mine is None or theirs is None:
                lines.append(f"{lens} {part}: not recorded (general {mine}, persona {theirs})")
                code = max(code, 2)
                continue
            verdict = "pass" if mine >= theirs else "FAIL"
            code = max(code, 1 if verdict == "FAIL" else 0)
            lines.append(f"{lens} {part}: general {mine:.2f}, persona {theirs:.2f} ({len(ids)} cases) {verdict}")
    others = [arm for arm in (*PERSONAS, PLAIN) if arm in found]
    for case in cases:
        caught_by = [arm for arm in others if any(found[arm].get(case.id, []))]
        runs = general.get(case.id, [])
        if caught_by and runs and sum(runs) * 2 < len(runs):
            lines.append(f"lost: {case.id} ({case.lens}), caught by {', '.join(caught_by)}; general {sum(runs)}/{len(runs)}")
            code = max(code, 1)
    rerun = [case.id for case in cases if len(general.get(case.id, [])) == 1
             and found.get(case.lens, {}).get(case.id) is not None
             and general[case.id][0] != (sum(found[case.lens][case.id]) * 2 >= len(found[case.lens][case.id]))]
    lines.append(f"rerun: {' '.join(rerun) or 'none'}")
    lines.append(f"gate: {('pass', 'FAIL', 'incomplete')[code]}")
    return code, lines


def main(argv: list[str]) -> int:
    flags = {arg for arg in argv if arg.startswith("--")}
    run_dirs = [Path(arg) for arg in argv if not arg.startswith("--")]
    if flags - {"--audit", "--yes-spend"} or not run_dirs or not all(path.is_dir() for path in run_dirs):
        print("usage: gate.py <run dir> [<run dir> ...] [--audit [--yes-spend]]", file=sys.stderr)
        return 2
    cases = load_cases()
    if "--audit" in flags:
        for run_dir in run_dirs:
            if code := audit(run_dir, cases, unjudged(run_dir, cases), "claude", "--yes-spend" in flags):
                return code
    code, lines = gate(merged(run_dirs, cases), cases, blind_ids())
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
