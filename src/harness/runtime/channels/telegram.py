"""Telegram as an alert channel (`harness.runtime.channels`), through the bot Claude Code's Telegram plugin set up: its
folder holds the token and the allowed chats. It only sends; it never reads the bot's messages, so it does not disturb
a session that does."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

LABEL: str = "Telegram"


def find(folders: list[Path], environ: Mapping[str, str]) -> list[Path]:
    """The plugin's folders with a bot ready to send: the one its own setting names, then each config folder's."""
    named = environ.get("TELEGRAM_STATE_DIR", "")
    found = []
    for place in [*([Path(named).expanduser()] if named else []), *(folder / "channels" / "telegram" for folder in folders)]:
        try:
            check(str(place))
        except ValueError:
            continue
        found.append(place)
    return list(dict.fromkeys(found))


def bot(where: str) -> tuple[str, list[str]]:
    """The token and the allowed chats; ValueError names what is missing, never a value."""
    place = Path(where).expanduser()
    try:
        lines = (place / ".env").read_text(encoding="utf-8").splitlines()
        chats = json.loads((place / "access.json").read_text(encoding="utf-8")).get("allowFrom") or []
    except (OSError, ValueError, AttributeError) as error:
        raise ValueError(f"{where} needs a readable .env and access.json ({type(error).__name__})") from None
    token = next((line.split("=", 1)[1].strip().strip("\"'") for line in lines if line.startswith("TELEGRAM_BOT_TOKEN=")), "")
    if not token or not chats:
        raise ValueError(f"{where} has no {'allowed chat in access.json' if token else 'TELEGRAM_BOT_TOKEN in .env'}")
    return token, [str(chat) for chat in chats]


def check(where: str) -> None:
    bot(where)


def post(token: str, method: str, fields: dict) -> dict:
    """One Bot API call; a failure never carries the address, which holds the token."""
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(fields).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:  # noqa: S310 - the address above is always https
            return json.loads(answer.read())["result"]
    except urllib.error.HTTPError as error:
        raise ValueError(f"Telegram answered HTTP {error.code}") from None
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as error:  # a bad token is an InvalidURL
        raise ValueError(f"Telegram could not be reached ({type(error).__name__})") from None


def each(token: str, method: str, messages: list[dict]) -> tuple[dict, list[str]]:
    """Every message posted whatever happens to the others: the answer per chat, and what went wrong."""
    done, wrong = {}, []
    for fields in messages:
        try:
            done[fields["chat_id"]] = post(token, method, fields)
        except ValueError as error:
            wrong.append(str(error))
    return done, wrong


def send(where: str, text: str) -> tuple[object, str]:
    """Send to every allowed chat; the message's number in each."""
    token, chats = bot(where)
    done, wrong = each(token, "sendMessage", [{"chat_id": chat, "text": text} for chat in chats])
    if not done:
        raise ValueError(wrong[0])
    numbers = {chat: answer["message_id"] for chat, answer in done.items() if "message_id" in answer}
    return numbers or None, f"not to {len(wrong)} of {len(chats)} chats: {wrong[0]}" if wrong else ""


def update(where: str, sent: object, text: str) -> None:
    token, _ = bot(where)
    numbers = sent.items() if isinstance(sent, dict) else ()
    _, wrong = each(token, "editMessageText", [{"chat_id": chat, "message_id": number, "text": text} for chat, number in numbers])
    if wrong:
        raise ValueError(wrong[0])
