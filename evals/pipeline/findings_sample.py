#!/usr/bin/env python3
"""How many recorded review findings were real: a random sample to label by hand, and its precision (#138).

The fixed rate (`crew_review_metrics`) counts what the coordinator agent marked fixed, which says little about whether a
finding was right. This draws a seeded random sample of decided findings into a labelling sheet that hides each one's
recorded outcome, then scores the labels beside that outcome:

    uv run python evals/pipeline/findings_sample.py draw [--size 50] [--seed 138] [--repo kibana]
    uv run python evals/pipeline/findings_sample.py score <sheet.md>

`draw` writes `<sheet>.md` and `<sheet>.key.json` under `~/.agent/evals/` (outside the checkout: the sheet quotes the
reviewed code's findings). Label each `verdict:` line `real` (a defect worth the change), `trivial` (true, not worth
it) or `wrong` (not a defect), without opening the key. `score` prints precision (real over labelled) overall and per
lens, beside the sample's fixed rate; a rate over fewer than `MIN_SAMPLES` labels is `not measurable`.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from crew.core.review.outcome_schema import metric
from crew.core.review.review_metrics import decisions
from crew.lib.runtime import RuntimePaths

VERDICTS = ("real", "trivial", "wrong")
VERDICT = re.compile(r"^verdict:[ \t]*(\S*)", re.MULTILINE)
HEADING = re.compile(r"^## (\d+)\. ", re.MULTILINE)


def findings(review_dir: Path) -> dict[str, dict]:
    """The review's consolidated findings by fingerprint; {} when it kept none."""
    try:
        data = json.loads((review_dir / "consolidation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(item.get("fingerprint")): item for item in data.get("findings", []) if isinstance(item, dict)}


def population(top: Path, repo: str) -> list[dict]:
    """Every decided finding whose text is still on disk, in a stable order: its record joined with its finding."""
    rows, cache = [], {}
    for (review, fingerprint), record in sorted(decisions(top, repo).items(), key=lambda pair: (str(pair[0][0]), pair[0][1])):
        found = cache.setdefault(review, findings(review)).get(fingerprint)
        if found:
            rows.append({"review": str(review), "fingerprint": fingerprint, "outcome": record["outcome"], "finding": found})
    return rows


def sheet(rows: list[dict], total: int, seed: int) -> str:
    """The labelling sheet: each finding as the reviewer wrote it, with no recorded outcome."""
    lines = [
        f"# Findings precision sample: {len(rows)} of {total} decided findings, seed {seed}, drawn {date.today().isoformat()}",
        "",
        "Set each `verdict:` to `real` (a defect worth the change), `trivial` (true, not worth it) or `wrong` (not a",
        "defect). Read the code at the named line when the text is not enough. Leave the key file closed until done.",
    ]
    for number, row in enumerate(rows, 1):
        item = row["finding"]
        where = f"`{item.get('file', '?')}:{item.get('line', '?')}`"
        lens = ", ".join(item.get("persona") or []) or "unknown"
        lines += ["", f"## {number}. {item.get('title', '(untitled)')}", "", f"{where} · {lens} · {item.get('label', '?')}", ""]
        lines += [str(item.get("comment") or "").strip()]
        if item.get("validation"):
            lines += ["", f"Validation: {str(item['validation']).strip()}"]
        lines += ["", "verdict:"]
    return "\n".join(lines) + "\n"


def draw(size: int, seed: int, repo: str, out: Path) -> Path:
    rows = population(RuntimePaths.default().reviews, repo)
    if not rows:
        raise SystemExit("findings_sample: no decided finding with its consolidation.json under ~/.agent/reviews")
    picked = random.Random(seed).sample(rows, min(size, len(rows)))  # noqa: S311 - a reproducible sample, not a secret
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"findings-sample-{date.today().isoformat()}-seed{seed}{'-' + repo if repo else ''}"
    stem.with_suffix(".md").write_text(sheet(picked, len(rows), seed), encoding="utf-8")
    key = [
        {"number": n, "review": r["review"], "fingerprint": r["fingerprint"], "outcome": r["outcome"], "persona": r["finding"].get("persona") or []}
        for n, r in enumerate(picked, 1)
    ]
    stem.with_suffix(".key.json").write_text(json.dumps(key, indent=1) + "\n", encoding="utf-8")
    return stem.with_suffix(".md")


def labels(text: str) -> dict[int, str]:
    """Number → verdict for each labelled finding; ValueError on a verdict outside `VERDICTS`."""
    found: dict[int, str] = {}
    marks = list(HEADING.finditer(text))
    for index, mark in enumerate(marks):
        body = text[mark.end() : marks[index + 1].start() if index + 1 < len(marks) else len(text)]
        verdict = VERDICT.search(body)
        value = verdict.group(1).strip().lower() if verdict else ""
        if value and value not in VERDICTS:
            raise ValueError(f"finding {mark.group(1)}: verdict {value!r} is not one of {', '.join(VERDICTS)}")
        if value:
            found[int(mark.group(1))] = value
    return found


def rate(name: str, part: int, whole: int) -> str:
    result = metric(name, part, whole, f"{name} over labelled")
    return f"{result.value:.2f} ({part}/{whole})" if result.value is not None else f"{result.status} ({part}/{whole})"


def score(path: Path) -> str:
    key = json.loads(path.with_suffix(".key.json").read_text(encoding="utf-8"))
    given = labels(path.read_text(encoding="utf-8"))
    rows = [{**row, "verdict": given[row["number"]]} for row in key if row["number"] in given]
    if not rows:
        return f"no labelled finding in {path}: set `verdict:` lines first"
    lines = [f"labelled: {len(rows)} of {len(key)}"]
    counts = Counter(row["verdict"] for row in rows)
    fixed = sum(row["outcome"] == "fixed" for row in rows)
    lines.append(f"precision (real): {rate('precision', counts['real'], len(rows))}; trivial {counts['trivial']}, wrong {counts['wrong']}")
    lines.append(f"recorded fixed rate on the same findings: {rate('fixed', fixed, len(rows))}")
    fixed_wrong = sum(row["outcome"] == "fixed" and row["verdict"] != "real" for row in rows)
    lines.append(f"marked fixed but not real: {fixed_wrong} of {fixed}")
    lenses: dict[str, Counter] = {}
    for row in rows:
        for lens in row["persona"] or ["unknown"]:
            lenses.setdefault(lens, Counter())[row["verdict"]] += 1
    for lens, seen in sorted(lenses.items()):
        lines.append(f"  {lens}: precision {rate('precision', seen['real'], sum(seen.values()))}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    drawing = commands.add_parser("draw", help="write a labelling sheet and its key")
    drawing.add_argument("--size", type=int, default=50)
    drawing.add_argument("--seed", type=int, default=138)
    drawing.add_argument("--repo", default="", help="only review folders whose name contains this")
    drawing.add_argument("--out", type=Path, default=None, help="default: ~/.agent/evals")
    scoring = commands.add_parser("score", help="score a labelled sheet")
    scoring.add_argument("sheet", type=Path)
    options = parser.parse_args(argv)
    if options.command == "draw":
        print(draw(options.size, options.seed, options.repo, options.out or RuntimePaths.default().agent / "evals"))
        return 0
    try:
        print(score(options.sheet))
    except ValueError as error:
        print(f"findings_sample: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
