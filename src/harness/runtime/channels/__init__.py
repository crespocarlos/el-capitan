"""Where a phone alert can go. A channel is one module here and its line in CHANNELS; the alert, install's questions and
the doctor know only this interface. `where` is the channel's own value in `alerts.to` of ~/.agent/config.json, such as
the folder that holds its credentials, never a credential itself."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from harness.runtime.channels import telegram


class Channel(Protocol):
    """Every failure is a ValueError whose text names no credential: it is logged and shown."""

    LABEL: str  # its name in a question or a message

    def find(self, folders: list[Path], environ: Mapping[str, str]) -> list[Path]:
        """Each `where` on this machine that is ready to send, given the Claude config folders."""
        ...

    def check(self, where: str) -> None:
        """A ValueError when `where` lacks what a send needs."""
        ...

    def send(self, where: str, text: str) -> tuple[object, str]:
        """Send `text`: what `update` needs to change that message, or None when the channel cannot, and which recipients
        it missed, if any. A ValueError when it reached no one."""
        ...

    def update(self, where: str, sent: object, text: str) -> None:
        """Replace the text of the message `send` returned."""
        ...


CHANNELS: dict[str, Channel] = {"telegram": telegram}


def channel(name: str) -> Channel:
    if name not in CHANNELS:
        raise ValueError(f"no alert channel is named {name!r}; there is {', '.join(sorted(CHANNELS))}")
    return CHANNELS[name]
