#!/usr/bin/env python3
"""The next-step table: which step follows a completed stage, given the facts the resolver read.

`core/task/next-steps.json` keys rules by `<workflow>.<stage>.<outcome>`; a key holds one rule, a list, or `same_as`
another key. A rule names one outcome (`command`, `human`, `decide` or `none`) and a reason; all but one carry a `when`
guard on `FACTS`, and the most specific matching rule wins. `core/task/task_next.py` reads the facts.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

# Beside `transitions.json`, which is the other asset the pipeline reads as data rather than prose.
STEP_TABLE = Path(__file__).resolve().parent.parent / "core" / "task" / "next-steps.json"
# The workflows the `crew` skill declares. A key may omit the workflow when exactly one holds
# the stage, which is how a `crew review` caller names `review.block` without repeating `build`.
WORKFLOWS = ("build", "respond")
# What a `when` guard may test, each read by `task_next.Facts`: the task's head status ("" with none), whether its PR
# (with no task, a PR review checked out here) is open, the review's verdict, whether no task exists, whether the spec
# has phases left open (a program), and whether the addressed review recorded a fix.
FACTS = ("status", "pr_open", "verdict", "no_task", "phases_open", "fixed")
OUTCOMES = ("command", "human", "decide", "none")
# A rule's `chain: true` runs its command at once, with no stop: never a command behind a gate (Gate 2 is in it).
GATED = ("crew open pr",)
# The gates (glossary): the two build approvals and crew-resolve's one approval; a diagram arrow names one or a rule key.
GATES = ("Gate 1", "Gate 2", "approval gate")
TAKES_SUBJECT = ("crew spec", "crew resolve PR")  # the commands a caller's `subject` (an issue, a PR) is the argument of
# The review stage per mode: a code or spec review's key carries the verdict it derived (`VERDICT_STAGES`), so a BLOCK
# or INCOMPLETE answers before the task's status does; the other modes' rules guard on facts.
STAGE_BY_MODE = {"self": "review", "changes": "review", "pr": "review.pr", "spec": "review-spec", "idea": "review.idea"}
VERDICT_STAGES = ("review", "review-spec")


class Stage(StrEnum):
    """A stage a skill names to `crew_next_step` when it ends in no stage tool."""

    ADDRESS = "address"
    REVIEW_AUTO = "review-auto"
    COMMIT = "commit"
    RESOLVE = "resolve"
    ISSUE = "issue"
    IMPLEMENT = "implement"
    IMPLEMENT_FAILED = "implement-failed"
    SPEC = "spec"
    CHANGE = "change"  # a code change made outside a crew workflow


def stage_key(mode: str, word: str) -> str:
    """The key a review of `mode` with verdict `word` ("" for none) answers with."""
    stage = STAGE_BY_MODE.get(mode)
    if stage is None:
        raise ValueError(f"no next-step stage for mode {mode!r}: {', '.join(sorted(STAGE_BY_MODE))}")
    return f"build.{stage}.{(word or 'pass').lower()}" if stage in VERDICT_STAGES else f"build.{stage}"


def load_table(path: Path = STEP_TABLE) -> dict[str, list[dict]]:
    """The validated rules: each key three-part, mapped to its rules from least to most specific (an alias to its target's)."""
    return load(path)[0]


def state_steps(path: Path = STEP_TABLE) -> dict[str, str]:
    """The `state` map: the rule key answering each task state (IMPLEMENTING is decided in `task_next`)."""
    return load(path)[1]


def load(path: Path) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """The validated `rules` and `state` objects; every key `state` maps to is a rule the table holds."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from None
    rules = validated_rules(data.get("rules"), path)
    states = data.get("state", {})
    if not isinstance(states, dict):
        raise ValueError(f"{path.name}: `state` maps a task state to a rule key")
    for state, key in states.items():
        if key not in rules:
            raise ValueError(f"state.{state}: {key} is not a rule in {path.name}")
    return rules, states


def validated_rules(rules: object, path: Path) -> dict[str, list[dict]]:
    """`rules`, each value a list, when every key is three-part, every rule valid and every alias names a key with
    rules of its own (no chain, so no cycle)."""
    if not isinstance(rules, dict) or not rules:
        raise ValueError(f"{path.name} needs a non-empty `rules` object")
    table: dict[str, list[dict]] = {}
    aliases = {key: value["same_as"] for key, value in rules.items() if isinstance(value, dict) and "same_as" in value}
    for key, value in rules.items():
        check_key(key)
        if key in aliases:
            continue
        variants = value if isinstance(value, list) else [value]
        for rule in variants:
            check_rule(key, rule)
        check_guards(key, variants)
        table[key] = sorted(variants, key=lambda rule: len(rule.get("when", {})))
    for key, target in aliases.items():
        if target not in table or target in aliases:
            raise ValueError(f"{key}: `same_as` names {target}, which is not a key with rules of its own")
        table[key] = table[target]
    return table


def check_key(key: str) -> None:
    """A key is `<workflow>.<stage>.<outcome>`, its workflow one of `WORKFLOWS`."""
    try:
        workflow, stage, outcome = key.split(".")
    except ValueError:
        raise ValueError(f"{key}: a rule key is <workflow>.<stage>.<outcome>") from None
    if workflow not in WORKFLOWS:
        raise ValueError(f"{key}: workflow must be one of {', '.join(WORKFLOWS)}")
    if not stage or not outcome:
        raise ValueError(f"{key}: stage and outcome cannot be empty")


def check_rule(key: str, rule: object) -> None:
    """A rule is an object with a `why`, one outcome, a `when` testing only `FACTS`, and `chain` only on a command no
    gate holds."""
    if not isinstance(rule, dict) or not rule.get("why"):
        raise ValueError(f"{key}: a rule needs a `why`")
    outcomes = [name for name in OUTCOMES if rule.get(name)]
    if len(outcomes) != 1:
        raise ValueError(f"{key}: a rule names {outcomes or 'no outcome'}; keep one of {', '.join(OUTCOMES)}")
    if rule.get("chain") and (not rule.get("command") or rule["command"] in GATED):
        raise ValueError(f"{key}: `chain` runs a command with no stop; it never names a gated one or another outcome")
    when = rule.get("when", {})
    if not isinstance(when, dict) or set(when) - set(FACTS):
        raise ValueError(f"{key}: `when` tests only {', '.join(FACTS)}; got {when}")


def check_guards(key: str, rules: list[dict]) -> None:
    """Exactly one rule without `when` (so any facts get an answer), and no two guards that can both match unless one
    holds every condition of the other and more (that more specific one then wins)."""
    if sum(not rule.get("when") for rule in rules) != 1:
        raise ValueError(f"{key}: exactly one rule has no `when`, the answer when no guard matches")
    guards = [rule["when"] for rule in rules if rule.get("when")]
    for index, first in enumerate(guards):
        for second in guards[index + 1 :]:
            compatible = all(first[fact] == second[fact] for fact in set(first) & set(second))
            nested = first.items() < second.items() or second.items() < first.items()
            if compatible and not nested:
                raise ValueError(f"{key}: the guards {first} and {second} can both match and neither is more specific")


def resolve(rules: dict[str, list[dict]], key: str) -> list[dict]:
    """The rules for `key`, or ValueError naming the gap and what the table answers."""
    if key in rules:
        return rules[key]
    if key.count(".") == 1:
        matches = [candidate for candidate in rules if candidate.endswith(f".{key}")]
        if len(matches) == 1:
            return rules[matches[0]]
        if matches:
            raise ValueError(f"{key} is ambiguous; name the workflow: {', '.join(sorted(matches))}")
        raise ValueError(f"no next step defined for {key}; known stages: {', '.join(known_stages(rules))}")
    raise ValueError(f"no next step defined for {key}; known keys: {', '.join(sorted(rules))}")


def pick(rules: list[dict], fact: Callable[[str], object]) -> dict:
    """The most specific rule whose every `when` condition equals `fact(name)`; a fact is read only when a guard tests it."""
    return next(rule for rule in reversed(rules) if all(fact(name) == value for name, value in rule.get("when", {}).items()))


def known_stages(rules: dict) -> list[str]:
    """Every `<stage>.<outcome>` the table answers, without its workflow."""
    return sorted({".".join(candidate.split(".")[1:]) for candidate in rules})


def sentence(rule: dict, subject: str = "") -> str:
    """The text a reply prints for this rule: a command (`subject` its argument), a person's action, a decision, or
    that nothing follows."""
    if rule.get("command"):
        argument = subject if rule["command"] in TAKES_SUBJECT else ""
        return f"run `{' '.join(filter(None, (rule['command'], argument)))}` to continue"
    if rule.get("human"):
        return str(rule["human"])
    if rule.get("decide"):
        return f"decide: {rule['decide']}"
    return f"none: {rule['none']}"
