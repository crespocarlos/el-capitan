#!/usr/bin/env python3
"""The next-step table: one answer per completed stage, read by the report footer.

The table is `task/next-steps.json`, keyed by `<workflow>.<stage>.<outcome>`: which command runs
after a stage. `review_render.footer` reads it here, so the report's `> Next:` line is data.
A skill's own trailer is prose (`lint_handoff`).
"""

from __future__ import annotations

import json
from pathlib import Path

# Beside `transitions.json`, which is the other asset the pipeline reads as data rather than prose.
STEP_TABLE = Path(__file__).resolve().parent.parent / "core" / "task" / "next-steps.json"
# The workflows the `crew` skill declares. A key may omit the workflow when exactly one holds
# the stage, which is how a `crew review` caller names `review.block` without repeating `build`.
WORKFLOWS = ("build", "respond")


def load_table(path: Path = STEP_TABLE) -> dict:
    """The validated rule table: every key three-part, every value naming an outcome and a reason."""
    return load(path)[0]


def state_steps(path: Path = STEP_TABLE) -> dict[str, str]:
    """The `state` map: the rule key answering each task state at session start (IMPLEMENTING is decided in code)."""
    return load(path)[1]


def review_step(key: str, status: str, path: Path = STEP_TABLE) -> str:
    """The rule key a review's footer answers with: `after_review[key][status]` when the task's `status` has moved past
    the stage `key` names, else `key` itself."""
    return load(path)[2].get(key, {}).get(status, key)


def load(path: Path) -> tuple[dict, dict[str, str], dict[str, dict[str, str]]]:
    """The validated `rules`, `state` and `after_review` objects; every key they map to is a rule the table holds."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from None
    rules = validated_rules(path, data.get("rules"))
    states, after = data.get("state", {}), data.get("after_review", {})
    if not isinstance(states, dict) or not isinstance(after, dict) or not all(isinstance(row, dict) for row in after.values()):
        raise ValueError(f"{path.name}: `state` maps a task state to a rule key, `after_review` a rule key to such a map")
    named = [(f"state.{state}", key) for state, key in states.items()]
    named += [(f"after_review.{stage}", stage) for stage in after]
    named += [(f"after_review.{stage}.{state}", key) for stage, row in after.items() for state, key in row.items()]
    for where, key in named:
        if key not in rules:
            raise ValueError(f"{where}: {key} is not a rule in {path.name}")
    return rules, states, after


def validated_rules(path: Path, rules: object) -> dict:
    """`rules` when every key is three-part and every value names one outcome and a reason."""
    if not isinstance(rules, dict) or not rules:
        raise ValueError(f"{path.name} needs a non-empty `rules` object")
    for key, rule in rules.items():
        try:
            workflow, stage, outcome = key.split(".")
        except ValueError:
            raise ValueError(f"{key}: a rule key is <workflow>.<stage>.<outcome>") from None
        if workflow not in WORKFLOWS:
            raise ValueError(f"{key}: workflow must be one of {', '.join(WORKFLOWS)}")
        if not stage or not outcome:
            raise ValueError(f"{key}: stage and outcome cannot be empty")
        if not isinstance(rule, dict) or not rule.get("why"):
            raise ValueError(f"{key}: a rule needs a `why`")
        outcomes = [name for name in ("command", "human", "decide") if rule.get(name)]
        if not outcomes:
            raise ValueError(f"{key}: a rule needs one of command, human, or decide")
        if len(outcomes) > 1:
            raise ValueError(f"{key}: a rule names {outcomes}; keep one of command, human, or decide")
    return rules


def resolve(rules: dict, key: str) -> dict:
    """The rule for `key`, or ValueError naming what would have matched the stage."""
    if key in rules:
        return rules[key]
    if key.count(".") == 1:
        matches = [candidate for candidate in rules if candidate.endswith(f".{key}")]
        if len(matches) == 1:
            return rules[matches[0]]
        if matches:
            raise ValueError(f"{key} is ambiguous; name the workflow: {', '.join(sorted(matches))}")
        raise ValueError(f"no rule for {key}; known stages: {', '.join(known_stages(rules))}")
    raise ValueError(f"no rule for {key}; known keys: {', '.join(sorted(rules))}")


def known_stages(rules: dict) -> list[str]:
    """Every `<stage>.<outcome>` the table answers, without its workflow."""
    return sorted({".".join(candidate.split(".")[1:]) for candidate in rules})


def sentence(rule: dict) -> str:
    """The text a reply prints for this rule: a command, a person's action, or a decision."""
    if rule.get("command"):
        return f"run `{rule['command']}` to continue"
    if rule.get("human"):
        return str(rule["human"])
    return f"decide: {rule['decide']}"


def next_sentence(key: str) -> str:
    """The sentence for `key` from the shipped table; ValueError when the table has no answer."""
    return sentence(resolve(load_table(), key))
