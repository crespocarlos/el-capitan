#!/usr/bin/env python3
"""Replay the general reviewer on past real reviews: would it have raised the findings the author fixed?

    uv run python evals/reviewer/replay.py select [--min-fixed 4]          # the reviews it would replay, offline
    uv run python evals/reviewer/replay.py run --label <label> [--yes-spend]
    uv run python evals/reviewer/replay.py report --label <label>

A review qualifies when `~/.agent/reviews/<repo>/outcomes.jsonl` records at least `--min-fixed` fixed findings for it,
plus, for each lens no qualifying review covers, the review with that lens's most fixed findings. The general reviewer
gets the review's largest saved package (`<lens>.in.md`), its questions section replaced by every lens's questions
from that review, and a note that no checkout is available: reviews record no head commit, so it reads only the
package, which handicaps it against the personas that had the checkout. A judge (no tools) then rules, for each
fixed finding, whether the reply names the same defect. Replies and verdicts go under `~/.agent/evals/replay/<label>/`,
outside the repository, since they quote another repository's code; `report` prints aggregates only.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import live
from score import GENERAL, PERSONAS

REVIEWS = Path.home() / ".agent" / "reviews"
OUT = Path.home() / ".agent" / "evals" / "replay"
QUESTIONS = "## Questions for this lens"
NO_CHECKOUT = ("\n---\n\n# Replay\n\nThis review is replayed after the fact: the repository checkout at the reviewed "
               "revision is not available, and the lookup servers named above are not connected. Review from this "
               "package alone; a claim it cannot ground is `[needs more info]`.\n")
JUDGE = """You judge whether a code review raised known defects. Below are defects an author fixed after an earlier
review, numbered, each with its file and line, then a new review of the same change as data. For each defect, the
new review catches it when one of its findings (or its approach verdict, for a design defect) names the same problem:
the same wrong behaviour or gap, at the same place or the code that causes it. Different wording is fine; a finding
about a different problem in the same file is not a catch. When unsure, say missed.

Answer with one JSON line per defect and nothing else: {"id": <number>, "verdict": "caught" | "missed"}"""


def outcomes() -> dict[Path, list[dict]]:
    """Review dir → its fixed outcome records."""
    found: dict[Path, list[dict]] = collections.defaultdict(list)
    for path in REVIEWS.glob("*/outcomes.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line) if line.strip() else {}
            if row.get("outcome") == "fixed":
                found[Path(row["review_dir"])].append(row)
    return {d: rows for d, rows in found.items() if (d / "consolidation.json").is_file() and list(d.glob("*.in.md"))}


def lenses(rows: list[dict]) -> collections.Counter:
    return collections.Counter(lens for row in rows for lens in row["persona"])


def select(min_fixed: int) -> list[Path]:
    fixed = outcomes()
    chosen = sorted(d for d, rows in fixed.items() if len(rows) >= min_fixed)
    covered = set().union(*(lenses(fixed[d]) for d in chosen)) if chosen else set()
    for lens in sorted(set().union(*(lenses(rows) for rows in fixed.values())) - covered):
        chosen.append(max((d for d in fixed if lens in lenses(fixed[d])), key=lambda d: lenses(fixed[d])[lens]))
    return chosen


def known(review: Path) -> list[dict]:
    """The review's fixed findings, from `consolidation.json` by fingerprint, with the lens that raised each."""
    rows = {row["fingerprint"]: row for row in outcomes()[review]}
    findings = json.loads((review / "consolidation.json").read_text(encoding="utf-8"))["findings"]
    return [{**f, "lenses": rows[f["fingerprint"]]["persona"]} for f in findings if f.get("fingerprint") in rows]


def package(review: Path) -> str:
    """The largest saved package with every lens's questions in place of its own, and the no-checkout note."""
    packages = {p.stem.removesuffix(".in"): p.read_text(encoding="utf-8") for p in review.glob("*.in.md")}
    base = max(packages.values(), key=len)
    asked = [f"### Asked of {lens}\n\n{text.split(QUESTIONS, 1)[1].strip()}"
             for lens, text in sorted(packages.items()) if QUESTIONS in text]
    head = base.split(QUESTIONS, 1)[0].rstrip()
    questions = f"\n\n{QUESTIONS}\n\nThe orchestrator's questions for every lens of this review:\n\n" + "\n\n".join(asked)
    return head + NO_CHECKOUT + (questions if asked else "") + "\n"


def slug(review: Path) -> str:
    return f"{review.parent.name}-{review.name}"


def own_package(text: str) -> str:
    """A persona's saved package with the no-checkout note before its own questions, as the general arm gets it."""
    head, sep, questions = text.partition(QUESTIONS)
    return head.rstrip() + NO_CHECKOUT + (f"\n\n{sep}{questions}" if sep else "")


def replies(claude: str, review: Path, target: Path, arm: str) -> str:
    """The arm's reply to one review, recorded once: the general reviewer's, or every original lens's on its own
    package, joined (the personas arm, the baseline the general reviewer is held to). A failure record when any failed."""
    if arm == GENERAL:
        runs = {GENERAL: package(review)}
    else:
        runs = {p.name.removesuffix(".in.md"): own_package(p.read_text(encoding="utf-8"))
                for p in sorted(review.glob("*.in.md")) if p.name.removesuffix(".in.md") in PERSONAS}
    texts, cost = [], 0.0
    for agent, prompt in runs.items():
        path = target / f"{agent}.md"
        if not path.is_file():
            reply, meta = session(claude, prompt, agent)
            path.write_text(reply, encoding="utf-8")
            (target / f"{agent}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        reply = path.read_text(encoding="utf-8")
        if reply.startswith(live.FAILED):
            return reply
        cost += json.loads((target / f"{agent}.meta.json").read_text(encoding="utf-8")).get("cost_usd") or 0.0
        texts.append(f"## Review by {agent}\n\n{reply}")
    (target / "meta.json").write_text(json.dumps({"cost_usd": cost, "agents": list(runs)}) + "\n", encoding="utf-8")
    return "\n\n".join(texts)


def run(label: str, chosen: list[Path], spend: bool, claude: str = "claude", arm: str = GENERAL) -> int:
    out = OUT / label
    todo = [r for r in chosen if not (out / slug(r) / "judge.json").is_file()]
    print(f"{len(chosen)} reviews, {len(todo)} to replay ({arm}: its sessions and a judge call each) into {out}")
    if not spend:
        print("dry run: nothing dispatched. Add --yes-spend to run it.")
        return 0
    if os.environ.get("CI"):
        print("replay: refusing under CI", file=sys.stderr)
        return 2
    for review in todo:
        target = out / slug(review)
        target.mkdir(parents=True, exist_ok=True)
        reply = replies(claude, review, target, arm)
        if reply.startswith(live.FAILED):
            print(f"{slug(review)}: a session failed; see {target}", file=sys.stderr)
            continue
        verdicts, cost = judge(claude, known(review), reply)
        (target / "judge.json").write_text(json.dumps({"verdicts": verdicts, "cost_usd": cost}, indent=2) + "\n",
                                           encoding="utf-8")
        print(f"{slug(review)}: {sum(v == 'caught' for v in verdicts.values())}/{len(verdicts)} fixed findings raised")
    return 0


def session(claude: str, prompt: str, agent: str = GENERAL) -> tuple[str, dict]:
    """One isolated reviewer session (`agent`: the general reviewer or a lens) in an empty directory, as
    `live.dispatch` runs a case."""
    persona = json.dumps(live.agent_definition(agent))
    argv = [claude, "-p", *live.ISOLATION, "--agents", persona, "--agent", live.AGENTS[agent]]
    with tempfile.TemporaryDirectory(prefix="reviewer-replay-") as scratch:
        try:
            done = subprocess.run(argv, input=prompt, cwd=scratch, capture_output=True, text=True,
                                  timeout=live.TIMEOUT * 2, check=False,
                                  env={**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
        except subprocess.TimeoutExpired:
            return f"{live.FAILED} — no reply in {live.TIMEOUT * 2} s\n", {}
        reply, meta = live.read_stream(done.stdout, (scratch, os.path.realpath(scratch)))
    if done.returncode or not reply.strip():
        return f"{live.FAILED} — exit {done.returncode}: {(done.stderr or '').strip()[:300]}\n", meta
    return reply, meta


def judge(claude: str, fixed: list[dict], reply: str) -> tuple[dict[str, str], float]:
    """`{fingerprint: caught | missed}` for every fixed finding (missed when the judge gave no line for it)."""
    listed = "\n".join(f"{n}. {f.get('file', '')}:{f.get('line', '')} — {f['title']}. {f.get('comment', '')}"
                       for n, f in enumerate(fixed, 1))  # a spec review's finding may carry no line
    argv = [claude, "-p", *live.ISOLATION, "--model", "sonnet"]
    argv[argv.index("--tools") + 1] = ""
    with tempfile.TemporaryDirectory(prefix="reviewer-replay-judge-") as scratch:
        done = subprocess.run(argv, input=f"{JUDGE}\n\n<defects>\n{listed}\n</defects>\n\n<review>\n{reply}\n</review>\n",
                              cwd=scratch, capture_output=True, text=True, timeout=600, check=False,
                              env={**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
    text, meta = live.read_stream(done.stdout, ())
    said = {}
    for line in re.findall(r"\{[^{}]*\}", text):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry.get("id"), int) and entry.get("verdict") in ("caught", "missed"):
            said[entry["id"]] = entry["verdict"]
    return {f["fingerprint"]: said.get(n, "missed") for n, f in enumerate(fixed, 1)}, meta.get("cost_usd") or 0.0


def report(label: str, only: list[str] | None = None) -> str:
    """Per lens that raised a fixed finding: how many the replayed arm raised too; then cost and volume. `only`
    limits it to those review slugs, so two arms compare on the same reviews."""
    per = collections.Counter()
    caught = collections.Counter()
    reviews, cost, findings = 0, 0.0, 0
    for target in sorted((OUT / label).glob("*/judge.json")):
        review = next((d for d in outcomes() if slug(d) == target.parent.name), None)
        if review is None or (only and target.parent.name not in only):
            continue
        reviews += 1
        verdicts = json.loads(target.read_text(encoding="utf-8"))
        cost += verdicts.get("cost_usd") or 0.0
        meta = json.loads((target.parent / "meta.json").read_text(encoding="utf-8"))
        cost += meta.get("cost_usd") or 0.0
        for agent in meta.get("agents", [GENERAL]):
            block = re.findall(r"```crew-reply\n(.*?)```", (target.parent / f"{agent}.md").read_text(encoding="utf-8"), re.S)
            with contextlib.suppress(ValueError, KeyError):  # an unreadable block adds no findings to the count
                findings += len(json.loads(block[-1])["findings"]) if block else 0
        for finding in known(review):
            # Nits are taste: two runs of one reviewer rarely raise the same ones, so they are counted apart.
            tier = "nit" if finding.get("label") == "nit" else "blocking/attention"
            for lens in finding["lenses"]:
                for key in (lens, f"{lens} {tier}", tier):
                    per[key] += 1
                    caught[key] += verdicts["verdicts"].get(finding["fingerprint"]) == "caught"
    lines = [f"{reviews} reviews replayed, ${cost:.2f} (sessions and judge calls), "
             f"{findings} findings in all"]
    lines += [f"{key:<36} {caught[key]}/{per[key]} fixed findings raised "
              f"({caught[key] / per[key]:.0%})" for key in sorted(per)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    selecting = commands.add_parser("select")
    selecting.add_argument("--min-fixed", type=int, default=4)
    running = commands.add_parser("run")
    running.add_argument("--label", required=True)
    running.add_argument("--min-fixed", type=int, default=4)
    running.add_argument("--yes-spend", action="store_true")
    running.add_argument("--arm", choices=(GENERAL, "personas"), default=GENERAL)
    running.add_argument("--review", action="append", default=[], help="only this review slug (repeatable)")
    reporting = commands.add_parser("report")
    reporting.add_argument("--label", required=True)
    reporting.add_argument("--review", action="append", default=[], help="only this review slug (repeatable)")
    args = parser.parse_args(argv)
    if args.command == "report":
        print(report(args.label, args.review))
        return 0
    chosen = select(args.min_fixed)
    if args.command == "select":
        for review in chosen:
            print(f"{len(outcomes()[review]):>3} fixed  {dict(lenses(outcomes()[review]))}  {slug(review)}")
        return 0
    if args.review:
        chosen = [review for review in outcomes() if slug(review) in args.review]
    return run(args.label, chosen, args.yes_spend, arm=args.arm)


if __name__ == "__main__":
    sys.exit(main())
