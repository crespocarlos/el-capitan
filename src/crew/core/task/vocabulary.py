"""The task vocabulary: the `## Status` states, spelled as `task_status.STATES` spells them for the py39 guard."""

from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    DRAFTING = "DRAFTING"
    APPROVED = "APPROVED"
    IMPLEMENTING = "IMPLEMENTING"
    ON_HOLD = "ON-HOLD"
    DONE = "DONE"
    ABANDONED = "ABANDONED"  # a user-only side state, never a transition's target
