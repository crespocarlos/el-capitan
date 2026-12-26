"""A denial as the shell rules word it: the message names both off switches, and the denial is logged (time, rule, harness
and a hash of the command, never its text) to ~/.agent/state/guard.log."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path

from lib.runtime import RuntimePaths

POLY = 0x04C11DB7
MASK = 0xFFFFFFFF


def table() -> list[int]:
    found = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ POLY if crc & 0x80000000 else crc << 1) & MASK
        found.append(crc)
    return found


CRC = table()


def cksum(data: bytes) -> int:
    """POSIX `cksum`: what the guard's log line holds in place of the command."""
    crc = 0
    for byte in data:
        crc = ((crc << 8) & MASK) ^ CRC[((crc >> 24) ^ byte) & 0xFF]
    size = len(data)
    while size:
        crc = ((crc << 8) & MASK) ^ CRC[((crc >> 24) ^ (size & 0xFF)) & 0xFF]
        size >>= 8
    return ~crc & MASK


def switch(rule: str) -> str:
    return "EL_CAPITAN_GUARD_" + rule.upper().replace("-", "_")


def off(rule: str, env: Mapping[str, str]) -> bool:
    """Whether the hook's own environment turns this rule, or every guard, off."""
    return env.get("EL_CAPITAN_GUARDS") == "off" or env.get(switch(rule)) == "off"


def deny(rule: str, message: str, command: str, harness: str, env: Mapping[str, str]) -> dict:
    """`{"deny": message}` naming the off switches, logged; empty when the rule is off."""
    if off(rule, env):
        return {}
    try:
        log = RuntimePaths.default(Path(env.get("HOME", ""))).state / "guard.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}\t{rule}\t{harness or 'unknown'}\t{cksum(command.encode('utf-8', 'replace'))}\n")
    except OSError:
        pass
    return {"deny": f"{message} (Off switch, set in the harness environment: {switch(rule)}=off for this guard, EL_CAPITAN_GUARDS=off for all.)"}
