"""Neutral host operations consumed by task and review state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class HostError:
    """A host operation failure without provider-specific wording."""

    operation: str
    message: str


@dataclass(frozen=True)
class Repository:
    owner: str
    name: str
    url: str


@dataclass(frozen=True)
class ChangeRequest:
    number: int
    url: str
    head: str


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    conclusion: str


@dataclass(frozen=True)
class ReviewThread:
    identifier: str
    body: str
    resolved: bool


class Host(Protocol):
    """The provider-neutral boundary for repository and change-request work."""

    def repository(self) -> Repository | HostError: ...
    def change_request(self, number: int) -> ChangeRequest | HostError: ...
    def default_branch(self) -> str | HostError: ...
    def checks(self, head: str) -> list[Check] | HostError: ...
    def review_threads(self, number: int) -> list[ReviewThread] | HostError: ...
    def fetch_compare(self, base: str, head: str) -> str | HostError: ...
    def push(self, head: str) -> None | HostError: ...
    def close(self, number: int) -> None | HostError: ...
