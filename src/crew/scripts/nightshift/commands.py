#!/usr/bin/env python3
"""The nightshift HTTP client and the run operations: worktrees, start, status, report, followup, stop, stack-stop.

The server is `NIGHTSHIFT_URL` (default `http://localhost:3737`); `ApiError` (exit 1) carries nightshift's own `error`
text from a rejected request, `Unreachable` (exit 3) means nothing answered. Each operation is a call plus the shape
printed back. Nightshift's `error` field is often the first thing that went wrong rather than the real cause, so
`status` appends the dev-stack log's last FATAL line when the run failed and a worktree path was given.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from crew.lib.output import bounded_json, rows_limit, truncate

DEFAULT_URL = "http://localhost:3737"
KEY = re.compile(r"^[A-Za-z0-9._-]+__[A-Za-z0-9._-]+__\d+$")
# Nightshift's own rule (prompts/e2e-common-report.md): only these observations, on a check
# that was not skipped, count as end-to-end. `via` is a list there; accept a bare string too.
END_TO_END_VIA = {"ui", "api", "es", "log"}
# The documented port of the user's own dev checkout (the skill's Known limits); a dedicated e2e worktree normally
# runs elsewhere. A heuristic, not a fact from the API, so a match is named as risk, not as a verdict.
DEV_KIBANA_PORT = 5601


class ApiError(RuntimeError):
    """The server answered and rejected the request; `message` is its own `error` field."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Unreachable(RuntimeError):
    """Nothing answered on the port; the caller maps this to its own exit code."""


def base_url() -> str:
    return (os.environ.get("NIGHTSHIFT_URL", "").strip() or DEFAULT_URL).rstrip("/")


def request(method: str, path: str, body: dict | None = None, timeout: float = 60.0) -> dict:
    """One JSON call; a shaped object or one of the two errors above."""
    url = base_url() + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    call = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(call, timeout=timeout) as response:
            try:
                payload = json.loads(response.read().decode() or "{}")
            except json.JSONDecodeError as error:
                raise ApiError(f"invalid JSON response from {url}") from error
            if not isinstance(payload, dict):
                raise ApiError(f"invalid JSON object response from {url}")
            return payload
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        try:
            parsed = json.loads(detail)
            message = parsed.get("error") if isinstance(parsed, dict) else detail
        except json.JSONDecodeError:
            message = detail or error.reason
        raise ApiError(str(message), status=error.code) from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise Unreachable(str(getattr(error, "reason", error))) from error


def check_key(key: str) -> str:
    """The key itself, or ValueError naming the expected shape."""
    if not KEY.match(key):
        raise ValueError(f"{key!r} is not a nightshift PR key (expected owner__repo__number)")
    return key


def agent_check(cli: str) -> tuple[bool, str]:
    """Ask nightshift whether a harness works; a 502 carries its own install message."""
    try:
        payload = request("GET", f"/api/agents?cli={cli}", timeout=30)
    except ApiError as error:
        return False, str(error)
    except Unreachable as error:
        return False, f"server unreachable: {error}"
    models = payload.get("models")
    if not models:
        return False, f"no {cli} models available; check its installation and sign-in"
    return True, ""


def tail_fatal(worktree_path: str) -> str:
    """The last FATAL line of a worktree's dev-stack log, which is the failure worth surfacing."""
    log = Path(worktree_path).expanduser() / ".dev-stack" / "kibana.log"
    if not log.is_file():
        return ""
    try:
        fatal = [line for line in log.read_text(errors="replace").splitlines() if "FATAL" in line]
    except OSError:
        return ""
    return fatal[-1] if fatal else ""


def is_end_to_end(entry: dict) -> bool:
    """True when a check observed the behavior through a surface that counts as end-to-end."""
    via = entry.get("via")
    observed = {str(item).lower() for item in (via if isinstance(via, list) else [via])}
    return entry.get("status") != "skipped" and bool(observed & END_TO_END_VIA)


def worktrees(args: argparse.Namespace) -> int:
    """List the designated Kibana worktrees, flagging the one that looks like the main checkout."""
    payload = request("GET", "/api/deploy?scope=designated")
    items = payload.get("worktrees") or []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        entry = {key: item.get(key) for key in ("id", "label", "name", "branch", "kibanaPort", "kibanaRunning", "path")}
        dirty = item.get("dirty")
        entry["dirty"] = dirty if isinstance(dirty, list) else []
        entry["dirtyCount"] = len(entry["dirty"])
        entry["mainRepoRisk"] = entry.get("kibanaPort") == DEV_KIBANA_PORT
        result.append(entry)
    shown, marker = rows_limit(result, args.limit)
    text = json.dumps({"worktrees": shown}, indent=2)
    if marker:
        text = bounded_json({"worktrees": shown, "total": len(result), "truncated": True, "hint": marker}, args.max_chars)
    print(truncate(text, args.max_chars, what="worktrees"))
    return 0


def start(args: argparse.Namespace) -> int:
    """Start an e2e run directly; never queued, and never comments on the PR."""
    check_key(args.key)
    body = {"action": "start", "worktree": args.worktree, "deploy": bool(args.deploy)}
    if args.instructions:
        body["instructions"] = args.instructions
    payload = request("POST", f"/api/e2e/{args.key}", body)
    print(json.dumps({"started": payload, "run": f"{base_url()}/pr/{args.key}/e2e"}, indent=2))
    return 0


def status(args: argparse.Namespace) -> int:
    """The run's state, with the dev-stack FATAL line when it failed."""
    check_key(args.key)
    payload = request("GET", f"/api/e2e/{args.key}")
    state = (payload.get("status") or {}).get("state")
    result = {
        "key": args.key,
        "state": state,
        "finished": state in {"done", "failed"},
        "outdated": payload.get("outdated"),
        "testedHead": (payload.get("meta") or {}).get("headSha"),
        "error": (payload.get("status") or {}).get("error"),
        "worktree": (payload.get("meta") or {}).get("worktreeLabel") or (payload.get("meta") or {}).get("worktree"),
        "run": f"{base_url()}/pr/{args.key}/e2e",
    }
    # Nightshift's own `error` field is often the first thing that went wrong (a missing build
    # artifact), not the real cause; the dev-stack log's last FATAL line usually is.
    if state == "failed" and args.worktree_path:
        fatal = tail_fatal(args.worktree_path)
        if fatal:
            result["fatal"] = fatal
    print(json.dumps(result, indent=2))
    return 0


def report(args: argparse.Namespace) -> int:
    """The finished report, with each check marked for whether it is end-to-end evidence."""
    check_key(args.key)
    payload = request("GET", f"/api/e2e/{args.key}")
    report_payload = payload.get("report")
    if not report_payload:
        state = (payload.get("status") or {}).get("state") or "unknown"
        print(f"nightshift-e2e: no report yet (state: {state})", file=sys.stderr)
        return 1
    checks = [dict(c, end_to_end=is_end_to_end(c)) for c in report_payload.get("checks") or [] if isinstance(c, dict)]
    print(
        json.dumps(
            {
                "key": args.key,
                "verdict": report_payload.get("verdict"),
                "summary": report_payload.get("summary"),
                "prIntent": report_payload.get("prIntent"),
                "approach": report_payload.get("approach"),
                "uiChanges": report_payload.get("uiChanges"),
                "outdated": payload.get("outdated"),
                "testedHead": (payload.get("meta") or {}).get("headSha") or report_payload.get("headSha"),
                "setup": report_payload.get("setup") or [],
                "checks": checks,
                # A check observed only through a health probe, a unit command or a script is not
                # end-to-end evidence; name them so a green run cannot be read as more than it is.
                "not_end_to_end": [c.get("title") for c in checks if not c["end_to_end"] and c.get("status") != "skipped"],
                "findings": report_payload.get("findings") or [],
                "environmentChanges": report_payload.get("environmentChanges") or [],
                "notCovered": report_payload.get("notCovered") or [],
            },
            indent=2,
        )
    )
    return 0


def followup(args: argparse.Namespace) -> int:
    """Ask the tester a follow-up question; an empty question is a usage error, not a request."""
    check_key(args.key)
    if not args.text.strip():
        print("nightshift-e2e: empty follow-up", file=sys.stderr)
        return 2
    request("POST", f"/api/e2e/{args.key}", {"action": "followup", "question": args.text.strip()})
    print(json.dumps({"followup": args.key, "question": args.text.strip()}))
    return 0


def stop(args: argparse.Namespace) -> int:
    """Stop the run; the worktree and its stack are left alone."""
    check_key(args.key)
    request("POST", f"/api/e2e/{args.key}", {"action": "stop"})
    print(json.dumps({"stopped": args.key}))
    return 0


def stack_stop(args: argparse.Namespace) -> int:
    """Stop the Kibana/ES stack nightshift started in a worktree.

    It does not touch the run or the checkout: `restore` would revert the worktree, so it is
    deliberately not offered here.
    """
    request("POST", "/api/deploy", {"action": "stop-stack", "worktree": args.worktree})
    print(json.dumps({"stack_stopped": args.worktree}))
    return 0
