#!/usr/bin/env python3
"""A PR review's verify step: `reviewer-verifier` settles each emitted finding at the PR head before the review persists.

`verify_prompt` numbers the emitted findings of `candidates.json`, each with the findings grouping folded into it, and
records the numbering in `verify.json`; `violations` lists every result of the reply that breaks the schema below, so
one refusal names them all; `apply` writes the results into the findings and groups. `review_head_read` fetches an
unchanged file the verifier needs, at the reviewed SHA and no other, under `head/context/`.

The schema: every number has one result. `confirmed` and `dropped` cite a `path:line@sha` read of a file the run holds
at the head; `confirmed` also takes a posting label, a fix and whether the fix ran, and a `suggestion` only when its
anchor is a line the diff shows; `merged` names a confirmed finding `into`; `unresolved` names what is `missing`.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from crew.core.replies import Settled, Verification, write_expect
from crew.core.review.review_consolidate import head_lines, read_hunks
from crew.core.review.review_context import CONTEXT, CONTEXT_FILE, head_file
from crew.core.review.review_head import INDEX, ask, classify, safe_relative
from crew.core.review.review_vocabulary import DISPOSITION, EMITTED, EVIDENCE_LOCATION, POSTED_LABELS, VERIFIER, Disposition, Label, VerifyResult
from crew.lib.cli import ToolError
from crew.lib.files import atomic_write
from crew.lib.markdown import fence, fill

VERIFY_FILE = "verify.json"
HEAD_READ_MAX = 10  # files per head read: a claim turns on a few files, and each is one GraphQL alias
READ_STRENGTH = 4  # a finding a head read confirmed scores as a read that settled it
SENT = ("title", "label", "confidence", "file", "line", "line_end", "comment", "evidence", "validation", "excerpt", "fix", "suggestion")


def numbered(findings: list[dict]) -> list[int]:
    """The indexes of the emitted findings, in `candidates.json` order: finding 1 is the first."""
    return [index for index, finding in enumerate(findings) if finding.get("disposition") in EMITTED]


def members(findings: list[dict], finding: dict) -> list[dict]:
    """The findings grouping merged into `finding`, each with the text a comment could lose."""
    group = finding.get("group")
    folded = [f for f in findings if group and f.get("merged_into") == group and f is not finding]
    return [{key: f[key] for key in ("title", "label", "file", "line", "comment", "fix", "suggestion") if f.get(key)} for f in folded]


def head_sha(review_dir: Path) -> str:
    """The SHA prepare fetched the PR head at (`head/index.json`)."""
    return str(json.loads((review_dir / "head" / INDEX).read_text(encoding="utf-8"))["head"])


def verify_prompt(review_dir: Path, findings: list[dict]) -> str:
    """The verifier's marker and brief, then each emitted finding numbered from 1; the numbering goes to `verify.json`."""
    order = numbered(findings)
    rows = [
        {"finding": number, **{key: findings[i][key] for key in SENT if findings[i].get(key) not in (None, "", [])}, "merged": members(findings, findings[i])}
        for number, i in enumerate(order, 1)
    ]
    sha = head_sha(review_dir)
    sent = {"head": sha, "findings": [{"finding": number, "index": i, "title": findings[i]["title"]} for number, i in enumerate(order, 1)]}
    atomic_write(review_dir / VERIFY_FILE, json.dumps(sent, indent=2) + "\n")
    brief = fill(__name__, "verify-dispatch.md", opening=write_expect(review_dir, VERIFIER), review_dir=review_dir, sha=sha, count=len(rows))
    return f"{brief}\n\n{fence(json.dumps(rows, indent=2), 'json')}\n"


def sent_order(review_dir: Path, findings: list[dict]) -> list[int]:
    """The numbering the verifier was sent, checked against the findings as they stand now; ValueError when they moved."""
    sent = json.loads((review_dir / VERIFY_FILE).read_text(encoding="utf-8"))["findings"]
    order = [int(row["index"]) for row in sent]
    if order != numbered(findings) or any(findings[i]["title"] != row["title"] for i, row in zip(order, sent, strict=True)):
        raise ValueError(f"the findings changed since the verifier was sent them: remove {review_dir / VERIFY_FILE} and {VERIFIER}.out.md, then finish again")
    return order


def diff_rows(hunks: list[dict], path: str) -> set[int]:
    """The new-side line numbers of `path` the diff shows: the lines a suggestion can replace."""
    return {row["n"] for hunk in hunks if hunk.get("file") == path for row in hunk.get("lines") or [] if isinstance(row.get("n"), int)}


def cited_read(review_dir: Path, evidence: str, sha: str) -> str:
    """Why `evidence` is not a read of a file the run holds at `sha`, else ""."""
    cited = EVIDENCE_LOCATION.match(evidence.strip())
    if not cited or not cited["sha"]:
        return f"needs evidence as path:line@{sha[:7]}"
    if not sha.startswith(cited["sha"]):
        return f"cites {cited['sha']}, not the reviewed head {sha[:7]}"
    source = head_file(review_dir, cited["path"])
    if source is None:
        return f"cites {cited['path']}, which the run does not hold at the head: fetch it with the head read first"
    if int(cited["line"]) > len(source.read_text(encoding="utf-8").splitlines()):
        return f"cites line {cited['line']}, past the end of {cited['path']}"
    return ""


def violations(review_dir: Path, findings: list[dict], order: list[int], results: list[Settled]) -> list[str]:
    """Every way the results break the schema, each naming its finding."""
    sha, hunks, count = head_sha(review_dir), read_hunks(review_dir), len(order)
    seen = Counter(result.finding for result in results)
    found = [f"finding {n} has no result" for n in range(1, count + 1) if n not in seen]
    found += [f"finding {n} is not one of 1 to {count}" for n in seen if not 1 <= n <= count]
    found += [f"finding {n} has {times} results" for n, times in seen.items() if times > 1]
    kept = {result.finding for result in results if result.result == VerifyResult.CONFIRMED}
    for result in results:
        where = f"finding {result.finding} ({result.result})"
        if result.result in (VerifyResult.CONFIRMED, VerifyResult.DROPPED) and (why := cited_read(review_dir, result.evidence, sha)):
            found.append(f"{where} {why}")
        if result.result == VerifyResult.CONFIRMED and 1 <= result.finding <= count:
            finding = findings[order[result.finding - 1]]
            if result.label not in POSTED_LABELS:
                found.append(f"{where} needs label one of {', '.join(POSTED_LABELS)}")
            if not result.fix.strip():
                found.append(f"{where} needs a fix")
            if not result.ran.strip():
                found.append(f"{where} needs ran: the command run and its result, or why the fix was not run")
            first = int(finding.get("line") or 0)
            anchored = set(range(first, int(finding.get("line_end") or first) + 1))
            if result.suggestion.strip() and not (first and anchored <= diff_rows(hunks, str(finding.get("file") or ""))):
                found.append(f"{where} has a suggestion, but its anchor {finding.get('file')}:{first} is not a line the diff shows: put the code in fix")
            found += [f"{where} depends on {n}, which is not another confirmed finding" for n in result.depends_on if n == result.finding or n not in kept]
        if result.result == VerifyResult.MERGED and (result.into == result.finding or result.into not in kept):
            found.append(f"{where} merges into {result.into or 'nothing'}, which is not another confirmed finding")
        if result.result == VerifyResult.UNRESOLVED and not result.missing.strip():
            found.append(f"{where} needs missing: the file or fact that would settle it")
    return found


def read_lines(review_dir: Path, evidence: str) -> str:
    """The head lines around the line `evidence` cites, as the run holds them."""
    cited = EVIDENCE_LOCATION.match(evidence.strip())
    return head_lines(review_dir, cited["path"], int(cited["line"])) if cited else ""


def merge_into(findings: list[dict], groups: list[dict], finding: dict, target: dict) -> None:
    """Fold `finding`, and whatever grouping folded into it, into `target`'s group, opening one when it has none."""
    if not target.get("group"):
        target["group"] = f"v{len(groups) + 1}"
        target["group_severity"] = target["label"]
        line = int(target.get("line") or 0)
        groups.append(
            {"id": target["group"], "file": target.get("file"), "lines": [line, line], "representative": target["title"], "members": [target["title"]]}
        )
    group = next(g for g in groups if g["id"] == target["group"])
    old = finding.get("group")
    for f in [finding, *(f for f in findings if old and f.get("merged_into") == old)]:
        f.update(group=target["group"], merged_into=target["group"], disposition=Disposition.MERGED)
        f.pop("group_severity", None)
        group["members"].append(f["title"])
    group["group_severity"] = target["label"]


def apply(review_dir: Path, findings: list[dict], groups: list[dict], order: list[int], results: list[Settled]) -> Counter:
    """Write each result into its finding (confirmed ones first, so a merge reads its target's final label); the
    count of each result."""
    by = {result.finding: result for result in results}
    titles = {n: findings[i]["title"] for n, i in enumerate(order, 1)}
    for n, i in sorted(enumerate(order, 1), key=lambda pair: by[pair[0]].result != VerifyResult.CONFIRMED):
        finding, result = findings[i], by[n]
        finding["result"] = result.result
        if result.result == VerifyResult.CONFIRMED:
            score = int(finding.get("confidence") or 0)
            label = Label(result.label)
            finding.update(
                label=label, disposition=DISPOSITION[label], verified=True, evidence=result.evidence, validation=result.reason, fix=result.fix, ran=result.ran
            )
            finding.update(excerpt=read_lines(review_dir, result.evidence))
            if score < READ_STRENGTH:
                finding.update(confidence_from=score, confidence=READ_STRENGTH)
            for key, value in (("suggestion", result.suggestion), ("tradeoffs", result.tradeoffs), ("depends_on", [titles[d] for d in result.depends_on])):
                finding.pop(key, None)
                if value:
                    finding[key] = value
            if finding.get("group"):
                finding["group_severity"] = label
        elif result.result == VerifyResult.DROPPED:
            finding.update(
                disposition=Disposition.DROPPED, reason=f"verifier: {result.reason}", evidence=result.evidence, excerpt=read_lines(review_dir, result.evidence)
            )
        elif result.result == VerifyResult.MERGED:
            finding["reason"] = f"verifier: {result.reason}"
            merge_into(findings, groups, finding, findings[order[result.into - 1]])
        else:
            finding.update(
                label=Label.NEEDS_MORE_INFO, disposition=DISPOSITION[Label.NEEDS_MORE_INFO], validation=result.reason, reason=f"missing: {result.missing}"
            )
    return Counter(str(result.result) for result in results)


def verified_line(counts: Counter) -> str:
    """The `### Reviewers` line for the step."""
    return "- verified at the PR head: " + ", ".join(f"{counts[str(word)]} {word}" for word in VerifyResult)


def settle_findings(review_dir: Path, reply: Verification) -> str:
    """Apply the verifier's reply to `candidates.json`; the `### Reviewers` line. ValueError naming every result that
    breaks the schema, or findings that moved since the prompt."""
    path = review_dir / "candidates.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    findings, groups = data["findings"], data.setdefault("groups", [])
    order = sent_order(review_dir, findings)
    found = violations(review_dir, findings, order, reply.results)
    if found:
        raise ValueError("the verifier's results break the schema: " + "; ".join(found))
    counts = apply(review_dir, findings, groups, order, reply.results)
    atomic_write(path, json.dumps(data, indent=2) + "\n")
    return verified_line(counts)


@dataclass
class HeadRead:
    """The reviewed SHA, and per path where the file now lies (Read it there) or why it could not be fetched."""

    head: str
    files: dict[str, str]


def review_head_read(review_dir: Path, paths: list[str], reason: str) -> HeadRead:
    """Fetch files of a PR review's head at the reviewed SHA, the files its diff does not change, to verify a finding.

    Args:
        review_dir: the PR review run's directory
        paths: repository paths, at most 10
        reason: the finding or claim the files settle; recorded in head/context.json
    """
    review_dir = review_dir.resolve()
    if not paths or len(paths) > HEAD_READ_MAX or not reason.strip():
        raise ToolError(
            "usage", f"pass 1 to {HEAD_READ_MAX} paths and a reason", "head read", hint="split the paths over several calls, each with its reason", exit=2
        )
    head = review_dir / "head"
    try:
        index = json.loads((head / INDEX).read_text(encoding="utf-8"))
        for path in paths:
            safe_relative(path)
    except (OSError, ValueError, KeyError) as error:
        raise ToolError("usage", str(error), "head read", hint="pass the review_dir of a PR review and repository-relative paths", exit=2) from error
    sha, files = str(index["head"]), {}
    wanted = []
    for path in dict.fromkeys(paths):
        if held := head_file(review_dir, path):
            files[path] = f"{held} ({len(held.read_bytes().splitlines())} lines)"
        else:
            wanted.append(path)
    record_path = head / CONTEXT_FILE
    record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {"head": sha, "files": {}, "skipped": {}, "notes": []}
    try:
        answer = ask(str(index["repo"]), sha, wanted) if wanted else {}
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise ToolError("gh", str(error), "head read", hint="check `gh auth status`, then retry; name the file as missing if it still fails") from error
    for position, path in enumerate(wanted):
        blob = answer.get(f"f{position}")
        status = classify(blob)
        if status != "ok" or not isinstance(blob, dict):
            files[path] = f"not fetched: {status} at {sha[:7]}"
            continue
        target = head / CONTEXT / safe_relative(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(blob["text"]), encoding="utf-8")
        record["files"][path] = {"why": f"verify: {reason.strip()}", "bytes": len(str(blob["text"]).encode())}
        files[path] = f"{target} ({len(str(blob['text']).splitlines())} lines)"
    atomic_write(record_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
    return HeadRead(sha, files)
