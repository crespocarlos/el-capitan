#!/usr/bin/env python3
"""Score reviewer replies against the seeded-defect cases in `evals/reviewer/cases/`; offline, no model call.

Usage: score.py <recorded run dir> [--against <baseline run dir>] [--json]. A run dir holds
`<persona>/<case id>/run-<n>.md` (and `run-<n>.meta.json`), as `live.py` writes them. The reply's `crew-reply` block is
read, or, in a reply recorded before the block (none valid), its legacy prose items: a run catches a case when one
finding anchors within `WINDOW` lines of a defect location (or, a critic's, names one of the case's `refs`) and its
text, code removed, matches every keyword group. A tainted run (it read outside its case) counts as a miss. A
`plain/<case id>/` arm (`live.py --plain`) is scored on every case from its `file:line` items, and printed as one more row.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from crew.core.replies import BLOCK_INFO, Critique, ReplyError, Review, kind_of, parse
from crew.lib.markdown import fences

HERE = Path(__file__).resolve().parent
CASES_DIR = HERE / "cases"
# Every lens the eval measures: the five review personas and the two spec critics.
PERSONAS = ("adversarial", "code-quality", "architecture", "product-flow", "prompt-quality",
            "specwriter-adversarial", "specwriter-scope")
PLAIN = "plain"  # the arm with no persona (`live.py --plain`): every case, one generic prompt, no crew-reply block
MIN_CASES = 3  # per persona
WINDOW = 5  # lines between a finding's anchor and the defect; a range wider than 2 * WINDOW locates nothing
# Words any finding can contain; a keyword group made of them would credit an unrelated finding at the right spot.
GENERIC_TERMS = frozenset({"every", "any", "all", "before", "after", "not yet", "status", "first", "another", "files",
                           "instead of", "default"})
RUN_FILE = re.compile(r"^run-(\d+)\.md$")
NOISE_GROWTH = 1.5  # unmatched findings per reply may grow by at most 50% unless recall rises with them ...
NOISE_FLOOR = 0.5  # ... or by this many per reply, whichever allows more
PATH_ANCHOR = re.compile(r"(?P<path>[\w.~/@+-]*\w)(?::|#L)(?P<start>\d+)(?:\s*[-–]\s*L?(?P<end>\d+))?")
LINE_ANCHOR = re.compile(r"\b(?:lines?|L)\s*(?P<start>\d+)(?:\s*[-–]\s*(?P<end>\d+))?", re.I)
# Replies recorded before the `crew-reply` block: a reviewer's `N. [label · conf] **`file:line`** — title` items, and a
# critic's `**<reference>** — summary` items under `**Critical**` / `**Important**` / `**Consider**`, or a
# `**Critical — <reference>**` line that carries its severity. An item runs to the next item or section; the last one
# ends at the blank line after its `Fix:` paragraph, or at a closing line (README "Scoring").
# Retire the LEGACY_* parsing once no `--against` baseline predates the block (baseline-2026-11-27 re-recorded or retired).
LEGACY_REVIEW_ITEM = re.compile(r"^[ \t]*\d+\.[ \t]+\[[^\]\n]*\][ \t]+\*\*(?P<head>[^\n]+?)\*\*(?P<rest>[^\n]*)$", re.M)
LEGACY_CRITIC_ITEM = re.compile(r"^\*\*(?!Unverified)(?P<severity>(?:Critical|Important|Consider)[ \t]*[:—–-][ \t]*)?"
                                r"(?P<head>[^\n]+?)\*\*(?P<rest>[ \t]*[:—–-][^\n]*)?$", re.M)
LEGACY_SECTION = re.compile(r"^\*\*(?:Critical|Important|Consider)\*\*[ \t]*$", re.M)
LEGACY_FIX = re.compile(r"^(?:\*\*)?(?:Suggested fix|Fix/Response|Fix)\b", re.M)
LEGACY_CLOSING = re.compile(r"^(?:Verdict:|#{1,6} |Files\b|---\s*$|Handoff to |\*\*Unverified)", re.M)
# The plain arm's `file:line` items (its free prose has no legacy item): a numbered or bulleted line, bold or not, or a
# heading, at the start of a line and outside fenced code; it is anchored at the first `path:line` in it.
PLAIN_ITEM = re.compile(r"^(?:\*\*)?(?:\d+[.)]|[-*+]|#{1,6})[ \t][^\n]*$", re.M)
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$", re.M | re.S)
INLINE_CODE = re.compile(r"(`+)[^`\n]*?\1")


@dataclass(frozen=True)
class Case:
    """One seeded defect: what the persona reviews and what counts as catching it."""

    id: str
    lens: str
    kind: str  # "diff" or "spec"
    locations: tuple[tuple[str, int], ...]
    refs: tuple[str, ...]
    keywords: tuple[tuple[str, ...], ...]
    hand_seeded: bool
    source: str
    summary: str
    defect: str
    context: dict
    after: dict
    directory: Path
    # A design case (hand-seeded, its defect names an approach): the reply names the better mechanism in code
    # spans, so its keywords also match inside code. Set in `case.json` as `"match_code": true`.
    match_code: bool = False

    def text(self) -> str:
        """The diff, or the spec, the persona reviews."""
        return (self.directory / ("change.diff" if self.kind == "diff" else "spec.md")).read_text(encoding="utf-8")


def load_case(directory: Path) -> Case:
    data = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    return Case(id=data["id"], lens=data["lens"], kind=data.get("kind", "diff"),
                locations=tuple((item["file"], int(item["line"])) for item in data["locations"]),
                refs=tuple(data.get("refs") or ()), keywords=tuple(tuple(group) for group in data["keywords"]),
                hand_seeded=bool(data.get("hand_seeded")), source=data["source"], summary=data["summary"],
                defect=data["defect"], context=data.get("context") or {}, after=data.get("after") or {},
                directory=directory, match_code=bool(data.get("match_code")))


def load_cases(root: Path = CASES_DIR) -> list[Case]:
    """Every case under `root`, sorted by lens then id."""
    cases = [load_case(path.parent) for path in root.glob("*/case.json")]
    return sorted(cases, key=lambda case: (PERSONAS.index(case.lens) if case.lens in PERSONAS else 99, case.id))


@dataclass(frozen=True)
class Scored:
    """One finding as the scorer reads it, from a reply's block or a pre-block reply's legacy item: its anchor, a
    critic's reference, and its words."""

    file: str
    line: int
    reference: str
    text: str


def record(reply: str, lens: str) -> object | None:
    """The reply's `crew-reply` record for its lens, or None when it has no valid block (a pre-block reply is read
    by `legacy_findings`; a malformed or invalid block is a miss). The plain arm has no record kind, so none."""
    if lens == PLAIN:
        return None
    try:
        return parse(reply, lens)
    except ReplyError:
        return None


def pre_block(reply: str) -> bool:
    """True for a reply recorded before the `crew-reply` block: it has no such fence at all."""
    return not any(fence.info == BLOCK_INFO for fence in fences(reply))


def findings(reply: str, lens: str) -> list[Scored]:
    """Each finding of the reply's block; for a pre-block reply, each of its legacy items; none for a bad block."""
    found = record(reply, lens)
    if isinstance(found, Critique):
        return [Scored("", 0, f.reference, " ".join((f.reference, f.summary, f.explanation, f.fix))) for f in found.findings]
    if isinstance(found, Review):
        return [Scored(f.file, f.line, "", " ".join((f.title, f.comment, f.validation))) for f in found.findings]
    return legacy_findings(reply, lens) if lens == PLAIN or pre_block(reply) else []


def item_end(reply: str, start: int, end: int, last: bool) -> int:
    """Where a legacy item's body ends: at a section line; the last item also at the blank line after its `Fix:`
    paragraph or at a closing line, whichever comes first, so closing remarks are no part of it."""
    section = LEGACY_SECTION.search(reply, start, end)
    end = section.start() if section else end
    if not last:
        return end
    closing = LEGACY_CLOSING.search(reply, start, end)
    end = closing.start() if closing else end
    fix = LEGACY_FIX.search(reply, start, end)
    blank = reply.find("\n\n", fix.end(), end) if fix else -1
    return blank if blank >= 0 else end


def legacy_findings(reply: str, lens: str) -> list[Scored]:
    """The items of a reply recorded before the `crew-reply` block, each to its `item_end`; a plain reply's are read
    by the `file:line` fallback, `plain_findings`."""
    if lens == PLAIN:
        return plain_findings(reply)
    critic = kind_of(lens) is Critique
    heads = [head for head in (LEGACY_CRITIC_ITEM if critic else LEGACY_REVIEW_ITEM).finditer(reply)
             if not critic or head["severity"] or head["rest"]]
    found = []
    for index, head in enumerate(heads):
        last = index + 1 == len(heads)
        body = reply[head.end():item_end(reply, head.end(), len(reply) if last else heads[index + 1].start(), last)]
        if critic:
            reference = f"{head['head']}{head['rest'] or ''}"  # the item's first line, as the pre-block scorer read it
            found.append(Scored("", 0, reference, " ".join((reference, body))))
        else:
            anchor = PATH_ANCHOR.search(head["head"])
            found.append(Scored(anchor["path"] if anchor else "", int(anchor["start"]) if anchor else 0, "",
                                " ".join((head["rest"], body))))
    return found


def plain_heads(reply: str) -> list[re.Match[str]]:
    """The `PLAIN_ITEM` lines outside fenced code, where a quoted heading or `# comment` is no item."""
    fenced = [match.span() for match in FENCE.finditer(reply)]
    return [head for head in PLAIN_ITEM.finditer(reply) if not any(start <= head.start() < end for start, end in fenced)]


def plain_findings(reply: str) -> list[Scored]:
    """Each `plain_heads` item up to the next one, anchored at the first `path:line` in it; its first line is also
    its reference, so a plain reply to a spec case is located as a critic's finding is."""
    heads = plain_heads(reply)
    found = []
    for index, head in enumerate(heads):
        item = reply[head.start():heads[index + 1].start() if index + 1 < len(heads) else len(reply)]
        anchor = PATH_ANCHOR.search(item)
        found.append(Scored(anchor["path"] if anchor else "", int(anchor["start"]) if anchor else 0, head[0], item))
    return found


def prose(block: str) -> str:
    """The block without fenced or inline code, which quotes the change rather than saying what is wrong with it."""
    return INLINE_CODE.sub(" ", FENCE.sub(" ", block))


def same_file(anchor: str, wanted: str) -> bool:
    """True when one path ends with the other at a path boundary (an absolute or partial anchor still counts)."""
    anchor, wanted = ("/" + re.sub(r"^(?:\./)+", "", path.strip("`'\"")).lstrip("/") for path in (anchor, wanted))
    return anchor.endswith(wanted) or wanted.endswith(anchor)


def near(start: int, end: int, line: int) -> bool:
    """A range wider than `2 * WINDOW` points at a region, not a defect, so it locates nothing."""
    return end - start <= 2 * WINDOW and start - WINDOW <= line <= end + WINDOW


def located(found: Scored, case: Case) -> bool:
    """The finding anchors at a defect location, or (a critic's) its reference cites a line near one or names a ref."""
    if found.file and any(same_file(found.file, file) and near(found.line, found.line, line) for file, line in case.locations):
        return True
    for match in PATH_ANCHOR.finditer(found.reference):
        start = int(match.group("start"))
        if any(same_file(match.group("path"), file) and near(start, int(match.group("end") or start), line) for file, line in case.locations):
            return True
    if case.kind != "spec":
        return False
    for match in LINE_ANCHOR.finditer(found.reference):
        start = int(match.group("start"))
        if any(near(start, int(match.group("end") or start), line) for _, line in case.locations):
            return True
    return any(term_in(ref, found.reference) for ref in case.refs)


def term_in(term: str, text: str) -> bool:
    """`term` as a whole word, case-insensitive; a trailing `*` makes it a prefix."""
    prefix = term.endswith("*")
    body = re.escape(term.rstrip("*"))
    return re.search(rf"(?<![A-Za-z0-9]){body}" + ("" if prefix else r"(?![A-Za-z0-9])"), text, re.I) is not None


def keyed(text: str, case: Case) -> bool:
    """Every keyword group in the text; code spans count only for a `match_code` case."""
    words = text if case.match_code else prose(text)
    return all(any(term_in(term, words) for term in group) for group in case.keywords)


def assessment(reply: str, lens: str) -> str:
    """A review's judgement of the whole change (its assessment clause), where a design case's approach is named;
    for a pre-block review, its legacy preamble, the text before its first item (none without an item); for a plain
    reply, the text before its first `plain_heads` item."""
    if lens == PLAIN:
        heads = plain_heads(reply)
        return reply[:heads[0].start()] if heads else ""
    found = record(reply, lens)
    if found is None and kind_of(lens) is Review and pre_block(reply):
        first = LEGACY_REVIEW_ITEM.search(reply)
        return reply[:first.start()] if first else ""
    return found.assessment.clause if isinstance(found, Review) else ""


def catches(reply: str, case: Case, arm: str = "") -> bool:
    """True when one finding names the case's defect, its place and its keywords; a `match_code` (design) case also
    counts its keywords in the assessment, since an approach is judged for the whole change. A failure record, which
    may hold a partial reply, catches nothing. `arm` is the lens that replied (`PLAIN`), when not the case's own."""
    from live import FAILED  # imported here: `live` imports this module at its top

    if reply.startswith(FAILED):
        return False
    lens = arm or case.lens
    if case.match_code and keyed(assessment(reply, lens), case):
        return True
    return any(located(found, case) and keyed(found.text, case) for found in findings(reply, lens))


def volume(reply: str, case: Case, arm: str = "") -> tuple[int, int]:
    """`(findings, unmatched)` in one reply, so a persona that sprays findings shows."""
    found = findings(reply, arm or case.lens)
    return len(found), sum(not located(item, case) for item in found)


def replies(run_dir: Path, persona: str, case: Case) -> dict[int, tuple[str, list[str]]]:
    """`{run number: (reply, tainted paths)}` recorded for one case; the paths come from `run-<n>.meta.json`."""
    directory = run_dir / persona / case.id
    found = {}
    for path in sorted(directory.glob("run-*.md")) if directory.is_dir() else []:
        number = RUN_FILE.match(path.name)
        if not number:
            continue
        meta_path = path.with_suffix(".meta.json")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        except ValueError:
            meta = {"tainted": [f"{meta_path.name} is not JSON"]}
        reply = path.read_text(encoding="utf-8", errors="replace")
        found[int(number.group(1))] = (reply, list(meta.get("tainted") or []))
    return found


def tally(run_dir: Path, cases: list[Case]) -> dict[str, dict]:
    """Per persona with recorded replies: each run's catch rate, their mean and spread, and each case's catches.

    A run number missing for a case counts as a miss and is listed under `missing`, and a tainted run is a miss
    listed under `tainted`, so a failed or leaky dispatch lowers the rate visibly instead of shrinking the
    denominator or inflating the numerator. A recorded plain arm is one more row, `PLAIN`, over every case, with
    `lenses`: its mean on each lens's cases, the number that lens's persona must beat.
    """
    result: dict[str, dict] = {}
    for persona in PERSONAS:
        row = arm_row(run_dir, persona, [case for case in cases if case.lens == persona])
        if row:
            result[persona] = row
    plain = arm_row(run_dir, PLAIN, cases)
    if plain:
        lenses = {lens: [case.id for case in cases if case.lens == lens] for lens in PERSONAS}
        plain["lenses"] = {lens: round(sum(sum(plain["cases"][case_id]) for case_id in ids)
                                       / (len(ids) * len(plain["runs"])), 3) for lens, ids in lenses.items() if ids}
        result[PLAIN] = plain
    return result


def arm_row(run_dir: Path, arm: str, own: list[Case]) -> dict | None:
    """One row of `tally`: the replies under `run_dir/<arm>` to the cases `own`, or None when there are none."""
    from live import FAILED  # imported here: `live` imports this module at its top

    recorded = {case.id: replies(run_dir, arm, case) for case in own}
    runs = sorted({number for found in recorded.values() for number in found})
    if not own or not runs:
        return None
    caught = {case.id: [n in recorded[case.id] and not recorded[case.id][n][1]
                        and catches(recorded[case.id][n][0], case, arm) for n in runs] for case in own}
    rates = [sum(caught[case.id][index] for case in own) / len(own) for index in range(len(runs))]
    # The same replies recall scores: a failure record holds no findings, and a tainted run is not counted.
    counts = [volume(reply, case, arm) for case in own for reply, tainted in recorded[case.id].values()
              if not tainted and not reply.startswith(FAILED)]
    return {
        "runs": [round(rate, 3) for rate in rates], "mean": round(sum(rates) / len(rates), 3),
        "spread": round(max(rates) - min(rates), 3), "cases": caught,
        "findings": round(sum(total for total, _ in counts) / len(counts), 2) if counts else 0.0,
        "unmatched": round(sum(stray for _, stray in counts) / len(counts), 2) if counts else 0.0,
        "missing": [f"{case.id} run-{n}" for case in own for n in runs if n not in recorded[case.id]],
        "tainted": [f"{case.id} run-{n}" for case in own for n in runs
                    if n in recorded[case.id] and recorded[case.id][n][1]],
    }


def compare(baseline: dict[str, dict], candidate: dict[str, dict]) -> dict[str, list[str]]:
    """The bar a rewritten persona must clear, per persona: `[]` when it holds, else the reasons it does not.

    The candidate has at least as many runs as the baseline, its mean is at least the baseline mean minus one
    baseline run's spread, it catches every case the baseline caught in all of its runs, and it does not buy its
    rate with noise: unless its mean rises by more than the baseline's spread, its unmatched findings per reply
    stay within `noise_allowed` of the baseline's. The plain arm is a reference, not a persona, so it has no bar.
    """
    verdicts: dict[str, list[str]] = {}
    for persona, before in baseline.items():
        if persona == PLAIN:
            continue
        after = candidate.get(persona)
        if after is None:
            verdicts[persona] = ["no recorded run for this persona"]
            continue
        problems = []
        if len(after.get("runs") or []) < len(before.get("runs") or []):
            problems.append(f"{len(after.get('runs') or [])} run(s) against the baseline's {len(before['runs'])}")
        floor = round(before["mean"] - before["spread"], 3)
        if after["mean"] < floor:
            problems.append(f"mean {after['mean']} is below {floor} "
                            f"(baseline {before['mean']} - spread {before['spread']})")
        for case_id, hits in before["cases"].items():
            if hits and all(hits) and not all(after["cases"].get(case_id) or [False]):
                problems.append(f"{case_id}: caught in every baseline run, missed in a candidate run")
        stray_before, stray_after = before.get("unmatched", 0.0), after.get("unmatched", 0.0)
        recall_rose = after["mean"] > before["mean"] + before["spread"]
        if not recall_rose and stray_after > noise_allowed(stray_before):
            problems.append(f"unmatched findings per reply rose from {stray_before} to {stray_after} (allowed "
                            f"{noise_allowed(stray_before)}) while the mean did not rise past one baseline spread "
                            f"({before['mean']} -> {after['mean']})")
        verdicts[persona] = problems
    return verdicts


def noise_allowed(stray_before: float) -> float:
    """The most unmatched findings per reply a candidate may have: 50% more than the baseline, and never less than
    `NOISE_FLOOR` above it, so a baseline that happened to be clean does not demand zero noise forever."""
    return round(max(stray_before * NOISE_GROWTH, stray_before + NOISE_FLOOR), 2)


def noise(baseline: dict[str, dict], candidate: dict[str, dict]) -> dict[str, dict]:
    """Per persona in both runs: findings and unmatched findings per reply, as `[baseline, candidate]`."""
    keys = ("findings", "unmatched")
    return {persona: {key: [before.get(key, 0.0), candidate[persona].get(key, 0.0)] for key in keys}
            for persona, before in baseline.items() if persona in candidate and persona != PLAIN}


def render(result: dict[str, dict]) -> str:
    """One line per persona: the mean, each run's rate, and the cases with their catches; the plain row also gives
    its mean on each lens's cases beside that lens's persona mean."""
    lines = []
    for persona, row in result.items():
        runs = ", ".join(f"{rate:.2f}" for rate in row["runs"])
        lines.append(f"{persona:<24} mean {row['mean']:.2f}  runs [{runs}]  spread {row['spread']:.2f}  "
                     f"findings/reply {row.get('findings', 0.0):.2f}  unmatched/reply {row.get('unmatched', 0.0):.2f}")
        for lens, mean in row.get("lenses", {}).items():
            own = f"{result[lens]['mean']:.2f}" if lens in result else "not recorded"
            lines.append(f"  on {lens} cases: plain {mean:.2f}, persona {own}")
        for case_id, hits in row["cases"].items():
            lines.append(f"  {case_id:<32} {sum(hits)}/{len(hits)}")
        for key in ("missing", "tainted"):
            if row.get(key):
                lines.append(f"  {key} replies (counted as misses): {', '.join(row[key])}")
    return "\n".join(lines) if lines else "no recorded replies"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score recorded reviewer replies against the seeded-defect cases.")
    parser.add_argument("run_dir", type=Path, help="a recorded run, e.g. evals/reviewer/recorded/2026-11-28")
    parser.add_argument("--against", type=Path, help="a baseline run: also report whether each persona holds the bar")
    parser.add_argument("--json", action="store_true", help="print the tally as JSON")
    args = parser.parse_args(argv)
    for directory in (args.run_dir, args.against):
        if directory is not None and not directory.is_dir():
            print(f"score: {directory} is not a directory", file=sys.stderr)
            return 2
    cases = load_cases()
    result = tally(args.run_dir, cases)
    verdicts, volumes = None, None
    if args.against:
        baseline = tally(args.against, cases)
        if not baseline:
            print(f"score: {args.against} holds no recorded replies; there is no baseline to compare with",
                  file=sys.stderr)
            return 2
        verdicts, volumes = compare(baseline, result), noise(baseline, result)
    if args.json:
        print(json.dumps({"tally": result, "bar": verdicts, "noise": volumes}, indent=2))
    else:
        print(render(result))
        for persona, problems in (verdicts or {}).items():
            counts = (volumes or {}).get(persona)
            if counts:
                print(f"noise {persona}: findings/reply {counts['findings'][0]} -> {counts['findings'][1]}, "
                      f"unmatched/reply {counts['unmatched'][0]} -> {counts['unmatched'][1]}")
            print(f"bar {persona}: " + ("holds" if not problems else "; ".join(problems)))
    return 1 if verdicts and any(verdicts.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
