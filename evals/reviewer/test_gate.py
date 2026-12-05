"""`gate.py` and the `live.py --general` arm: the rule a general reviewer must pass to replace the lens personas, and
the session it runs in. Offline: no session starts. A separate file because `gate.py` is a new module with its own
rule; `test_reviewer_eval.py` covers cases and scoring."""

from __future__ import annotations

import gate
import live
import pytest
from score import GENERAL, PERSONAS, PLAIN, load_cases

CASES = [case for case in load_cases() if case.lens in PERSONAS]


def every(hit: bool, arms: tuple[str, ...] = (GENERAL, *PERSONAS)) -> dict[str, dict[str, list[bool]]]:
    """Each arm's single run on its cases (the general arm on all), all caught or all missed."""
    return {arm: {case.id: [hit] for case in CASES if arm == GENERAL or case.lens == arm} for arm in arms}


def test_the_general_arm_runs_reviewer_general_on_every_lens_case() -> None:
    """Would catch the general arm dispatching each case's own persona, which would measure the personas twice."""
    for lens in PERSONAS:
        case = next(case for case in CASES if case.lens == lens)
        assert live.command("claude", case, GENERAL)[-1] == "reviewer-general"


def test_ties_pass_and_a_lower_lens_fails() -> None:
    """Would catch a gate that averages over all lenses, letting one lens's loss hide behind another's gain."""
    assert gate.gate(every(True), CASES, set())[0] == 0
    found = every(True)
    lens = PERSONAS[1]
    for case in CASES:
        if case.lens == lens:
            found[GENERAL][case.id] = [False]
    code, lines = gate.gate(found, CASES, set())
    assert code == 1
    assert any(line.startswith(f"{lens} in-sample:") and line.endswith("FAIL") for line in lines)


def test_a_case_only_plain_caught_is_lost_even_when_rates_tie() -> None:
    """Would catch a gate that checks rates only: a specialist-free catch the general reviewer misses must still fail."""
    found = every(False)
    found[PLAIN] = {CASES[0].id: [True]}
    code, lines = gate.gate(found, CASES, set())
    assert code == 1 and any(line.startswith(f"lost: {CASES[0].id}") for line in lines)


def test_blind_cases_are_judged_apart_and_a_missing_arm_is_incomplete() -> None:
    """Would catch blind cases pooled with in-sample ones (a tuned gain hides a blind loss) or a missing persona read
    as a pass."""
    blind = {CASES[0].id}
    found = every(True)
    found[GENERAL][CASES[0].id] = [False]
    lines = gate.gate(found, CASES, blind)[1]
    assert f"{CASES[0].lens} blind: general 0.00, persona 1.00 (1 cases) FAIL" in lines
    del found[CASES[0].lens]
    assert gate.gate(found, CASES, blind)[0] == 2


def test_a_run_dir_without_the_reply_adds_no_miss() -> None:
    """Would catch merging run dirs where a case recorded in only one dir counts a miss for each other dir; a tainted
    reply must still count as a miss."""
    row = {"run_numbers": [1, 2], "cases": {"a": [True, False], "b": [False, False]}, "missing": ["a run-2", "b run-1"]}
    assert gate.recorded(row) == {"a": [True], "b": [False]}
    # A keyword miss the judge stored as caught is a catch; one it stored as missed stays a miss.
    row["audit"] = {"b/run-2": "caught", "a/run-1": "missed"}
    assert gate.recorded(row) == {"a": [True], "b": [True]}


@pytest.mark.parametrize("general_hit", [True, False])
def test_rerun_lists_single_run_disagreements_only(general_hit: bool) -> None:
    """Would catch reruns spent where both arms agree, or skipped where one run decides against the persona."""
    found = every(True)
    found[GENERAL][CASES[0].id] = [general_hit]
    rerun = gate.gate(found, CASES, set())[1][-2]
    assert rerun == ("rerun: none" if general_hit else f"rerun: {CASES[0].id}")
    found[GENERAL][CASES[0].id] = [general_hit, general_hit]
    assert gate.gate(found, CASES, set())[1][-2] == "rerun: none"
