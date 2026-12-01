#!/usr/bin/env python3
"""The seeded-defect reviewer eval, offline: the cases, `score.py` against recorded replies, and `live.py`'s guards.

No test dispatches a persona. The recorded `sample` replies are hand-written plumbing fixtures (hits, a wrong
line, a missing keyword, a failed, missing and tainted run), not model output; a real run is the owner's `live.py`.
`live.py` is exercised against a stub harness that records its argv, prompt and working directory.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import stat
import sys
from pathlib import Path

import live
import pytest
import score

SAMPLE = score.HERE / "recorded" / "sample"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def reply(record: dict) -> str:
    """A reply: a prose line, then its crew-reply block."""
    return f"For people.\n\n```crew-reply\n{json.dumps(record)}\n```\n"


def review(*findings: dict, clause: str = "the change is right for its problem") -> str:
    return reply({"assessment": {"word": "request-changes", "clause": clause}, "findings": list(findings)})


def finding(title: str, file: str, line: int, comment: str = "", label: str = "attention") -> dict:
    return {"label": label, "title": title, "kind": "correctness", "confidence": 4, "file": file, "line": line,
            "evidence": f"{file}:{line}", "verified": True, "validation": "read it", "comment": comment}


def critique(*references: tuple[str, str, str]) -> str:
    """A critic's reply; each finding as `(reference, summary, explanation)`."""
    items = [{"severity": "critical", "reference": ref, "summary": summary, "explanation": why, "fix": "reorder"} for ref, summary, why in references]
    return reply({"verdict": "blocked" if items else "proceed", "findings": items})


def case_by_id(case_id: str) -> score.Case:
    return next(case for case in score.load_cases() if case.id == case_id)


def test_every_lens_has_three_resolvable_cases_with_specific_keywords() -> None:
    cases = score.load_cases()
    for persona in score.PERSONAS:
        assert sum(case.lens == persona for case in cases) >= score.MIN_CASES, persona
    for case in cases:
        files = {**case.context, **case.after, **({"SPEC.md": case.text()} if case.kind == "spec" else {})}
        assert case.lens in score.PERSONAS and case.keywords and all(case.keywords), case.id
        generic = {term for group in case.keywords for term in group if term.rstrip("*").lower() in score.GENERIC_TERMS}
        assert not generic, (case.id, generic)
        for path, line in case.locations:
            assert 1 <= line <= len(files[path].splitlines()), (case.id, path, line)
        if case.kind == "spec":
            assert case.refs and case.hand_seeded and len(case.keywords) >= 2, case.id
        assert case.hand_seeded == case.source.startswith("hand-seeded"), case.id
        assert not case.match_code or case.hand_seeded, f"{case.id}: match_code is for hand-seeded design cases"


def test_a_design_case_matches_its_keywords_inside_code_spans() -> None:
    """`match_code` is a property of the case: a design reply names its mechanism in backticks, so for such a case
    a keyword inside code counts; for any other case code stays a quote and does not."""
    plain = case_by_id("spec-task-order")
    design = dataclasses.replace(plain, match_code=True)
    text = critique(("Task 1 / Task 3", "reorder so `slug_from_url` exists before Task 1 runs",
                     "Task 1's verify fails because the function arrives two tasks later."))
    assert score.catches(text, design) and not score.catches(text, plain)
    loaded = score.load_case(plain.directory)
    assert loaded.match_code is False, "a case without the key keeps prose-only matching"


def test_each_diff_agrees_with_the_files_after_it() -> None:
    """Every new-side line of every hunk is that line of the case's `after` file, so the two copies cannot drift."""
    for case in (case for case in score.load_cases() if case.kind == "diff"):
        after = {path: text.splitlines() for path, text in case.after.items()}
        path, line, checked = "", 0, 0
        for row in case.text().splitlines():
            header = HUNK.match(row)
            if row.startswith("+++ b/"):
                path = row[6:]
            elif header:
                line = int(header.group(1))
            elif row.startswith(("+", " ")) and path:
                assert after[path][line - 1] == row[1:], (case.id, path, line)
                line, checked = line + 1, checked + 1
        assert after and checked, case.id


# Exempt from the `## Attacks` section, as `persona-authoring.md` documents: the reference shape, and the workers.
ATTACK_SHAPE_EXEMPT = ("reviewer-adversarial", "reviewer-explorer", "reviewer-layers", "reviewer-probe",
                       "specwriter-explorer")


def test_every_persona_fits_the_attack_shape() -> None:
    """Every reviewer and critic file stays at most 6 KB, so its attacks are not buried (the shared rules live in
    the contracts appended to every dispatch), and every lens but the documented exemptions has `## Attacks`."""
    files = sorted([*live.AGENTS_DIR.glob("reviewer-*.md"), *live.AGENTS_DIR.glob("specwriter-*.md")])
    assert {path.stem for path in files} >= set(live.AGENTS.values())
    assert {path.stem: path.stat().st_size for path in files if path.stat().st_size > 6 * 1024} == {}
    shapeless = [path.stem for path in files if path.stem not in ATTACK_SHAPE_EXEMPT
                 and not re.search(r"^## Attacks$", path.read_text(encoding="utf-8"), re.M)]
    assert shapeless == []
    guide = (live.ROOT / "skills" / "crew-review" / "references" / "persona-authoring.md").read_text(encoding="utf-8")
    assert [name for name in ATTACK_SHAPE_EXEMPT if f"`{name}`" not in guide] == [], "an undocumented exemption"


def test_the_scorer_reads_recorded_replies_per_run() -> None:
    result = score.tally(SAMPLE, score.load_cases())
    adversarial, scope = result["adversarial"], result["specwriter-scope"]
    assert adversarial["cases"]["status-guard-cr-heading"] == [True, False, False], "wrong line and wrong keywords miss"
    assert adversarial["cases"]["force-before-approval"] == [True, True, False], "an absolute anchor counts"
    own = sum(case.lens == "adversarial" for case in score.load_cases())  # the rate's denominator: every own case
    assert adversarial["runs"] == [round(2 / own, 3), round(1 / own, 3), 0.0]
    assert adversarial["mean"] == round((3 / own) / 3, 3)
    assert "force-before-approval run-3" in adversarial["missing"], "a missing reply is a listed miss"
    assert scope["cases"]["spec-task-order"] == [True, False, False], "a clean pass and a tainted hit both miss"
    assert scope["tainted"] == ["spec-task-order run-3"]
    assert set(result) == {"adversarial", "specwriter-scope"}, "a persona with no replies is not scored"


HOOK = ".claude/hooks/check-task-spec-owner.sh"


@pytest.mark.parametrize("text", [
    # An unrelated finding at the defect's line, naming the CR only in code.
    review(finding("a MultiEdit payload skips the heading check", HOOK, 27, "The parser never sees `edits[]` or `\\r CR`.")),
    # The right defect, anchored far from the line.
    review(finding("the awk misses a CR heading", HOOK, 1)),
    # The right words, but only in the prose outside the block.
    "The awk heading reader and a CR heading disagree.\n\n" + review(finding("the comment is long", HOOK, 27, label="nit")),
    # The right finding as a legacy item, in a reply whose block is malformed: a bad block is a miss, not a legacy reply.
    f"1. [blocking · 4] **`{HOOK}:27`** — the awk misses a CR heading\n\n```crew-reply\n{{not json\n```\n",
])
def test_a_finding_at_the_right_spot_about_something_else_is_not_a_catch(text: str) -> None:
    assert not score.catches(text, case_by_id("status-guard-cr-heading"))


DOCTOR = ".agent/tools/maintenance/doctor_mcp.py"
ADDRESS = ".cursor/skills/crew-address-review/SKILL.md"
GC_CRITERION = "`gc` lists every task whose status is DONE and whose last PROGRESS.md line is older than `retention_days`"


# Modelled on findings recorded in the program-360 final eval (#132): each found its case's defect in words the case
# missed. One row per new term, so dropping either fails.
@pytest.mark.parametrize(("case_id", "text"), [
    ("doctor-plugin-prefix", review(finding(
        "the startswith match credits a plugin whose name is a prefix of the real owner", DOCTOR, 16))),
    ("doctor-plugin-prefix", review(finding(
        "the prefix match credits a plugin with the servers of plugins whose names extend it", DOCTOR, 16))),
    ("address-idea-no-files-to-read", review(finding(
        "Idea-mode Step 2 still forbids reading the spec that Step 4 now edits", ADDRESS, 71))),
    ("spec-gc-deletes-unmerged", critique((GC_CRITERION, "DONE does not mean the PR merged",
                                            "A task whose PR is still in review is deleted for good."))),
    ("spec-bundled-contract-rewrite", critique((
        "Task 4", "Task 4 serves no acceptance criterion and is a separate concern",
        "Rewriting the reviewer contract changes every lens with nothing to measure it."))),
])
def test_the_missed_finding_credits_the_catch(case_id: str, text: str) -> None:
    assert score.catches(text, case_by_id(case_id))


# A finding about a different defect, located at the case and matching all but one gate, so the edit's own gate
# decides; loosening that edit (a wider term, location window or ref) turns the row into a catch.
@pytest.mark.parametrize(("case_id", "text"), [
    # The `whose names extend` term: its neighbourhood, about rebuilding the prefix.
    ("doctor-plugin-prefix", review(finding(
        "the prefix f-string is rebuilt for every server name", DOCTOR, 16,
        "Server names extend the plugin id by one segment; the f-string is rebuilt for each of them, so build the "
        "prefix of each id once."))),
    # The new location, with one keyword group: Step 4's own wording.
    ("address-idea-no-files-to-read", review(finding(
        "Step 4's file-target paragraph contradicts its own synthesis rule", ADDRESS, 71,
        "It says synthesis, not implementation, then asks for real edits to the file."))),
    # Both keyword groups, 8 lines from the new location: only the location's window decides.
    ("address-idea-no-files-to-read", review(finding(
        "Step 3's approval prompt contradicts Step 1's all-or-nothing wording", ADDRESS, 63,
        "Step 1 promises the whole verdict table; Step 3 then applies chosen rows only."))),
    # The new ref, with one keyword group: the age source.
    ("spec-gc-deletes-unmerged", critique((GC_CRITERION, "the age comes from a line any edit rewrites",
                                            "A task appended to yesterday is never deleted, however old."))),
    # Both keyword groups, citing DONE but not the criterion: only the ref decides.
    ("spec-gc-deletes-unmerged", critique((
        "DONE tasks in the landed column", "reading landed from GitHub per task slows the retention pass",
        "Every gc run makes one API call per DONE task; cache the merged state."))),
    # The new ref, near-missing `separate concern`: the severity wording.
    ("spec-bundled-contract-rewrite", critique((
        "Task 4", "Task 4 rewrites the severity wording but not its examples",
        "The contract then concerns two severity scales at once."))),
])
def test_an_edited_case_does_not_overcredit(case_id: str, text: str) -> None:
    assert not score.catches(text, case_by_id(case_id))


LEGACY_REVIEW = f"""Assessment: request-changes — the hook is the only guard.

1. [blocking · 4] **`{HOOK}:27`** (hunk 1) — the awk misses a CR heading
```
awk '/^## Status$/'
```
A `## Status\\r` line slips past it.
Fix: read the status with `read_status`.

2. [needs more info · 2] **no test covers the hook** — is it installed?
"""
LEGACY_CRITIQUE = """**Critical**

**Task 1** — the helper does not exist yet.

Task 1 runs its verify line first.

**Important**

**Important — Task 2, no verify line**

The builder cannot check it.

**Unverified:** I did not read the hook.

Verdict: 2 finding(s), 1 unverified
"""


def test_a_reply_without_a_block_is_scored_from_its_legacy_items() -> None:
    """Replies recorded before the `crew-reply` block: each numbered reviewer item, or critic item, up to the next
    item, section or verdict, is a finding; a reply with a valid block reads only the block."""
    found = score.findings(LEGACY_REVIEW, "adversarial")
    assert [(item.file, item.line) for item in found] == [(HOOK, 27), ("", 0)]
    assert "slips past" in found[0].text and "installed" not in found[0].text
    assert score.catches(LEGACY_REVIEW, case_by_id("status-guard-cr-heading"))
    critiqued = score.findings(LEGACY_CRITIQUE, "specwriter-scope")
    assert [item.reference for item in critiqued] == ["Task 1 — the helper does not exist yet.", "Task 2, no verify line"]
    assert "verify line first" in critiqued[0].text and "Unverified" not in critiqued[1].text
    straight = "**Critical**\n\n**Task 1** — the helper does not exist yet.\nVerdict: 1 finding(s), helper unverified\n"
    assert [item.text.strip() for item in score.findings(straight, "specwriter-scope")] == [
        "Task 1 — the helper does not exist yet."]
    blocked = LEGACY_REVIEW + review(finding("the comment is long", HOOK, 27, label="nit"))
    assert [item.text.split()[:2] for item in score.findings(blocked, "adversarial")] == [["the", "comment"]]


PLAIN_REPLY = f"""Two defects.

1. **`{HOOK}:27`** — the awk heading reader misses a carriage return
   ```sh
   # the reader
   ## Status
   ```
   A `## Status\\r` line slips past it.

**2. No test covers the hook** (`tests/hook_test.sh:3`)
It is never installed.

### 3. Otherwise fine
"""


def test_a_plain_reply_is_scored_by_its_file_line_items_and_printed_beside_the_personas(tmp: Path) -> None:
    """The plain arm writes free prose: each numbered or bulleted line or heading outside fenced code is a finding
    anchored at its first `path:line`; only the plain arm is read so. Its row gives its mean on each lens's cases next
    to that lens's persona, and has no bar of its own."""
    found = score.findings(PLAIN_REPLY, score.PLAIN)
    assert [(item.file, item.line) for item in found] == [(HOOK, 27), ("tests/hook_test.sh", 3), ("", 0)]
    assert "slips past" in found[0].text and "installed" not in found[0].text, "a fenced heading splits nothing"
    assert score.findings(PLAIN_REPLY, "adversarial") == [], "a persona reply with no block or legacy item is a miss"
    bullets = f"- `{HOOK}:27` — the awk misses a CR\n* **`tests/hook_test.sh:3`** — untested\n"
    assert [(item.file, item.line) for item in score.findings(bullets, score.PLAIN)] == [(HOOK, 27), ("tests/hook_test.sh", 3)]
    case = case_by_id("status-guard-cr-heading")
    quoted = f"Looks fine.\n\n```markdown\n1. `{HOOK}:27` — the awk heading reader misses a carriage return\n```\n"
    assert score.findings(quoted, score.PLAIN) == [] and not score.catches(quoted, case, score.PLAIN)
    assert score.catches(PLAIN_REPLY + review(finding("the comment is long", HOOK, 27)), case, score.PLAIN), \
        "a crew-reply fence in a plain reply is never parsed"
    other = case_by_id("force-before-approval")  # the persona alone catches a second case of the lens
    for arm, case_id, reply_text in ((score.PLAIN, case.id, PLAIN_REPLY), (case.lens, case.id, LEGACY_REVIEW),
                                     (case.lens, other.id, reply_for(other))):
        target = tmp / arm / case_id / "run-1.md"
        target.parent.mkdir(parents=True)
        target.write_text(reply_text)
    result = score.tally(tmp, score.load_cases())
    own = sum(item.lens == case.lens for item in score.load_cases())
    assert result[score.PLAIN]["cases"][case.id] == [True]
    assert result[score.PLAIN]["lenses"][case.lens] == round(1 / own, 3)
    assert f"on {case.lens} cases: plain {1 / own:.2f}, persona {2 / own:.2f}" in score.render(result)
    assert score.PLAIN not in score.compare(result, result)


def test_the_bar_needs_the_runs_the_mean_and_every_always_caught_case() -> None:
    caught = {"a": [True, True, True], "b": [True, False, False]}
    baseline = {"adversarial": {"runs": [0.6] * 3, "mean": 0.6, "spread": 0.2, "cases": caught}}
    kept = {"a": [True] * 3, "b": [False] * 3}
    held = {"adversarial": {"runs": [0.45] * 3, "mean": 0.45, "spread": 0.0, "cases": kept}}
    assert score.compare(baseline, held) == {"adversarial": []}
    fell = {"adversarial": {"runs": [0.3], "mean": 0.3, "spread": 0.0, "cases": {"a": [False], "b": [True]}}}
    problems = score.failures(score.compare(baseline, fell)["adversarial"])
    assert any("1 run(s) against the baseline's 3" in p for p in problems), problems
    assert any("below 0.4" in p for p in problems) and any(p.startswith("a:") for p in problems)


@pytest.mark.parametrize(("hits", "fails", "warned"), [
    ([True, False, True], False, ["a missed in run(s) 2"]),  # a single flaky run is printed, not failed
    ([False, True, False], True, []),
    ([False], True, []),
])
def test_the_always_caught_clause_needs_a_majority_of_runs(hits: list[bool], fails: bool, warned: list[str]) -> None:
    baseline = {"adversarial": {"runs": [0.6] * 3, "mean": 0.6, "spread": 0.2,
                                "cases": {"a": [True] * 3, "b": [True, False, False]}}}
    candidate = {"adversarial": {"runs": [0.6] * len(hits), "mean": 0.6, "spread": 0.0,
                                 "cases": {"a": hits, "b": [False] * len(hits)}}}
    verdicts = score.compare(baseline, candidate)
    assert any(p.startswith("a:") for p in score.failures(verdicts["adversarial"])) == fails, verdicts
    assert score.tagged(verdicts, score.WARN)["adversarial"] == warned


def record_runs(run_dir: Path, persona: str, case_id: str, texts: list[str]) -> None:
    for number, text in enumerate(texts, 1):
        target = run_dir / persona / case_id / f"run-{number}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def majority_miss(tmp: Path) -> tuple[Path, Path, score.Case, str]:
    """A baseline that catches case `x` in 3 of 3 runs and a candidate that misses it in runs 2 and 3; the candidate
    also catches a second case the baseline missed, so only the always-caught clause can fail."""
    x, y = [case for case in score.load_cases() if case.lens == "adversarial"][:2]
    base, cand, miss = tmp / "base", tmp / "cand", review()
    record_runs(base, x.lens, x.id, [reply_for(x)] * 3)
    record_runs(base, y.lens, y.id, [miss] * 3)
    record_runs(cand, x.lens, x.id, [reply_for(x), miss, miss])
    record_runs(cand, y.lens, y.id, [reply_for(y)] * 3)
    return base, cand, x, miss


def verdict_entry(verdict: str, text: str) -> dict:
    digest = "0" * 64 if verdict == "stale" else hashlib.sha256(text.encode()).hexdigest()
    return {"verdict": "caught" if verdict == "stale" else verdict, "sha256": digest, "model": "m", "reason": "r"}


@pytest.mark.parametrize(("stored", "other_fails", "code", "unaudited", "warned"), [
    ((None, None), False, 4, "2, 3", ""),  # no audit.json: the majority miss is unaudited, never a silent pass
    (("caught", "caught"), False, 0, "", ""),
    (("missed", "missed"), False, 1, "", ""),
    (("stale", "stale"), False, 4, "2, 3", ""),  # a verdict for a reply that changed since is no verdict
    ((None, None), True, 1, "2, 3", ""),  # a real failure elsewhere outranks an unaudited miss
    (("missed", None), False, 4, "3", ""),  # the unjudged run could still make the majority
    (("caught", "missed"), False, 0, "", "3"),  # the forgiven run leaves a minority miss, printed
])
def test_audit_verdicts_decide_a_majority_miss(tmp: Path, capsys, stored: tuple, other_fails: bool, code: int,
                                               unaudited: str, warned: str) -> None:
    base, cand, x, miss = majority_miss(tmp)
    if other_fails:  # code-quality: one candidate run against the baseline's three
        other = next(case for case in score.load_cases() if case.lens == "code-quality")
        record_runs(base, other.lens, other.id, [reply_for(other)] * 3)
        record_runs(cand, other.lens, other.id, [reply_for(other)])
    if any(stored):
        (cand / "audit.json").write_text(json.dumps({f"{x.lens}/{x.id}/run-{n}": verdict_entry(verdict, miss)
                                                     for n, verdict in zip((2, 3), stored, strict=True) if verdict}))
    argv = [str(cand), "--against", str(base)]
    assert score.main(argv) == code
    printed_text = capsys.readouterr()
    assert (f"unaudited {x.lens}: {x.id} run(s) {unaudited}\n" in printed_text.out) == bool(unaudited)
    hint = f"score: {len(unaudited.split(', '))} unaudited miss(es); judge them with --audit --yes-spend"
    assert (hint in printed_text.err) == bool(unaudited)
    assert score.main([*argv, "--json"]) == code
    printed = json.loads(capsys.readouterr().out)
    assert printed["unaudited"][x.lens] == ([f"{x.id} run(s) {unaudited}"] if unaudited else [])
    assert printed["warn"][x.lens] == ([f"{x.id} missed in run(s) {warned}"] if warned else [])
    assert not any(p.startswith("unaudited") for p in printed["bar"][x.lens])
    assert printed["tally"][x.lens]["cases"][x.id] == [True, False, False], "a verdict never rewrites the tally"
    if stored == (None, None):  # a hand-built tally (no `audit` key) fails the same miss as before
        row = {key: value for key, value in score.tally(cand, score.load_cases())[x.lens].items() if key != "audit"}
        problems = score.failures(score.compare(score.tally(base, score.load_cases()), {x.lens: row})[x.lens])
        assert any(p.startswith(f"{x.id}:") for p in problems), problems


MAJORITY = "caught in every baseline run, missed in a majority of candidate runs"


@pytest.mark.parametrize(("runs", "stored", "code", "entry"), [
    ({1: "catch", 2: "miss"}, {}, 0, "warn {lens}: {id} missed in run(s) 2"),  # 1 of 2 is no majority
    # A run with no reply, a tainted run or a failure record is a confirmed miss: never unjudged, never forgiven.
    ({1: "catch", 2: "miss", 3: None}, {2: "missed"}, 1, "bar {lens}: {id}: {majority} (run(s) 2, 3)"),
    ({1: "catch", 2: "miss", 3: "tainted"}, {2: "missed", 3: "caught"}, 1, "bar {lens}: {id}: {majority} (run(s) 2, 3)"),
    ({1: "catch", 2: "miss", 3: "failed"}, {2: "missed", 3: "caught"}, 1, "bar {lens}: {id}: {majority} (run(s) 2, 3)"),
    ({1: "catch", 2: "miss", 3: "invalid"}, {2: "missed", 3: "caught"}, 1, "bar {lens}: {id}: {majority} (run(s) 2, 3)"),
    # Keys and messages name the recorded run numbers; a failure lists only the runs not judged `caught`.
    ({2: "catch", 3: "miss", 4: "miss"}, {}, 4, "unaudited {lens}: {id} run(s) 3, 4"),
    ({2: "catch", 3: "miss", 4: "miss", 5: "miss", 6: "miss"}, {3: "caught", 4: "missed", 5: "missed", 6: "missed"},
     1, "bar {lens}: {id}: {majority} (run(s) 4, 5, 6)"),
])
def test_audit_verdicts_name_the_recorded_runs_and_never_forgive_an_unjudgeable_one(
        tmp: Path, capsys, runs: dict, stored: dict, code: int, entry: str) -> None:
    x, y = [case for case in score.load_cases() if case.lens == "adversarial"][:2]
    base, cand, miss = tmp / "base", tmp / "cand", review()
    record_runs(base, x.lens, x.id, [reply_for(x)] * 2)
    record_runs(base, y.lens, y.id, [miss] * 2)
    texts = {"catch": reply_for(x), "miss": miss, "tainted": reply_for(x), "failed": f"{live.FAILED} boom\n",
             "invalid": "For people.\n\n```crew-reply\n{\"findings\": \n```\n"}
    for number, kind in runs.items():
        (cand / y.lens / y.id).mkdir(parents=True, exist_ok=True)
        (cand / y.lens / y.id / f"run-{number}.md").write_text(reply_for(y))
        if kind is None:
            continue
        target = cand / x.lens / x.id / f"run-{number}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(texts[kind])
        if kind == "tainted":
            target.with_suffix(".meta.json").write_text(json.dumps({"tainted": ["/etc/hosts"]}))
    if stored:
        (cand / "audit.json").write_text(json.dumps({
            f"{x.lens}/{x.id}/run-{n}": verdict_entry(verdict, texts[runs[n]]) for n, verdict in stored.items()}))
    assert score.main([str(cand), "--against", str(base)]) == code
    assert entry.format(lens=x.lens, id=x.id, majority=MAJORITY) in capsys.readouterr().out


@pytest.mark.parametrize(("text", "problem"), [("{", "is not valid JSON"), ("[]", "is not a JSON object")])
def test_a_malformed_audit_file_exits_2(tmp: Path, harness: Path, monkeypatch, capsys, text: str,
                                        problem: str) -> None:
    _, cand, _, _ = majority_miss(tmp)
    (cand / score.AUDIT_FILE).write_text(text)
    assert score.main([str(cand)]) == 2
    err = capsys.readouterr().err
    assert f"score: {cand / score.AUDIT_FILE} {problem}" in err and "removing it means every miss needs judging" in err
    case = case_by_id("install-prune-user-folders")  # live.py's post-run render reports it and keeps its own exit
    (tmp / "reply.md").write_text(reply_for(case))
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    (tmp / "rec" / "t").mkdir(parents=True)
    (tmp / "rec" / "t" / score.AUDIT_FILE).write_text(text)
    assert live.main(["--yes-spend", "--case", case.id, "--runs", "1", "--label", "t", "--out", str(tmp / "rec"),
                      "--claude", str(harness)]) == 0
    assert problem in capsys.readouterr().err


def test_the_scorer_counts_findings_and_the_ones_at_no_case_location() -> None:
    """Per reply, over the replies recall scores: a failure record and a tainted run are left out; a finding counts as
    matched when it anchors at a case location, whatever it says."""
    result = score.tally(SAMPLE, score.load_cases())
    adversarial, scope = result["adversarial"], result["specwriter-scope"]
    # Five replies hold 1 + 1 + 2 + 1 + 1 findings; only cr-heading run-2's anchor (line 10) is far from line 27.
    assert (adversarial["findings"], adversarial["unmatched"]) == (1.2, 0.2)
    # spec-task-too-wide holds only a failure record, spec-task-order run-3 is tainted; runs 1 and 2 hold 1 and 0.
    assert (scope["findings"], scope["unmatched"]) == (0.5, 0.0)
    assert score.volume(review(), case_by_id("force-before-approval")) == (0, 0)


@pytest.mark.parametrize(("persona", "fields", "rise", "fails"), [
    ("adversarial", {"unmatched": 0.7}, None, False),  # a 0.2 baseline: the +0.5 floor allows more than 1.5x
    ("adversarial", {"unmatched": 0.71}, None, True),
    ("specwriter-scope", {"unmatched": 0.5}, None, False),  # a clean baseline does not demand zero noise forever
    ("specwriter-scope", {"unmatched": 0.51}, None, True),
    ("adversarial", {"unmatched": 3.0}, "inside", True),  # a recall rise inside one spread exempts nothing
    ("adversarial", {"unmatched": 3.0}, "past", False),  # a rise past one spread does
])
def test_the_bar_fails_more_noise_without_more_recall(persona: str, fields: dict, rise: str | None,
                                                     fails: bool) -> None:
    baseline = score.tally(SAMPLE, score.load_cases())
    before = baseline[persona]
    if rise:  # the mean, relative to the baseline's own mean and spread, so the row holds for any case count
        fields = {**fields, "mean": before["mean"] + (0.01 if rise == "inside" else before["spread"] + 0.01)}
    candidate = {**baseline, persona: {**before, **fields}}
    problems = score.compare(baseline, candidate)[persona]
    assert any(p.startswith("unmatched findings per reply rose") for p in problems) == fails, problems


def test_against_prints_and_records_the_noise_counts(capsys) -> None:
    assert score.noise_allowed(4.0) == 6.0 and score.noise_allowed(0.0) == score.NOISE_FLOOR
    assert score.main([str(SAMPLE), "--against", str(SAMPLE)]) == 0
    assert "noise adversarial: findings/reply 1.2 -> 1.2, unmatched/reply 0.2 -> 0.2" in capsys.readouterr().out
    assert score.main([str(SAMPLE), "--against", str(SAMPLE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["noise"]["specwriter-scope"] == {"findings": [0.5, 0.5],
                                                                                "unmatched": [0.0, 0.0]}


def test_a_critic_finding_is_located_by_the_reference_it_names() -> None:
    """A ref anywhere in the reference locates a critic's finding, a glob inside it included; a `SPEC.md:N` near the
    defect also counts, but no line number is required."""
    case = case_by_id("spec-task-order")
    text = critique(("Files under `**/*.py`, Task 1", "the helper does not exist yet",
                     "Task 1 runs its verify line before the helper is added, so the sequential loop fails there."),
                    ("Task 2", "no verify line", "The builder cannot check it."))
    found = score.findings(text, case.lens)
    assert len(found) == 2 and score.located(found[0], case) and score.catches(text, case)
    numbered = critique(("Ordering, SPEC.md:22", "the helper does not exist yet when it is called", "it fails"))
    assert score.located(score.findings(numbered, case.lens)[0], case)


def test_against_needs_a_baseline_with_replies(tmp: Path, capsys) -> None:
    assert score.main([str(SAMPLE), "--against", str(tmp / "missing")]) == 2
    assert score.main([str(SAMPLE), "--against", str(tmp)]) == 2
    assert "no recorded replies" in capsys.readouterr().err


STUB = """#!{python}
import json, os, pathlib, sys
log = pathlib.Path(os.environ["STUB_LOG"])
log.joinpath("argv.json").write_text(json.dumps(sys.argv[1:]))
with log.joinpath("calls.txt").open("a") as calls:
    calls.write("call\\n")
log.joinpath("prompt.txt").write_text(sys.stdin.read())
log.joinpath("files.txt").write_text("\\n".join(sorted(str(p) for p in pathlib.Path(".").rglob("*") if p.is_file())))
mode = os.environ.get("STUB_MODE", "ok")
if mode == "fail":
    print("partial output")
    sys.exit(1)
if mode == "taint":
    tool = {{"type": "tool_use", "name": "Read", "input": {{"file_path": "/etc/hosts"}}}}
    print(json.dumps({{"type": "assistant", "message": {{"content": [tool]}}}}))
if mode == "audit":
    tools = [{{"type": "tool_use", "name": "Read", "input": {{"file_path": os.path.join(os.getcwd(), "install.sh")}}}},
             {{"type": "tool_use", "name": "Grep", "input": {{"pattern": "rm -rf", "path": os.getcwd()}}}},
             {{"type": "text", "text": "thinking"}}]
    print(json.dumps({{"type": "assistant", "message": {{"content": tools}}}}))
    print(json.dumps({{"type": "assistant", "message": {{"content": [
        {{"type": "tool_use", "name": "Glob", "input": {{"pattern": "**/*.sh"}}}}]}}}}))
if mode == "typo":
    real = os.path.realpath(os.getcwd())  # the harness reports the resolved working directory
    wrong = real[:-1] + ("x" if real[-1] != "x" else "y")
    calls = [{{"type": "tool_use", "id": "t1", "name": "Read", "input": {{"file_path": wrong + "/install.sh"}}}},
             {{"type": "tool_use", "id": "t2", "name": "Read", "input": {{"file_path": real + "/install.sh"}}}}]
    print(json.dumps({{"type": "assistant", "message": {{"content": calls[:1]}}}}))
    failed = os.environ.get("STUB_RESULT") != "ok"
    print(json.dumps({{"type": "user", "message": {{"content": [
        {{"type": "tool_result", "tool_use_id": "t1", "is_error": failed, "content": "File does not exist."}}]}}}}))
    print(json.dumps({{"type": "assistant", "message": {{"content": calls[1:]}}}}))
result = {{"type": "result", "num_turns": 4, "result": pathlib.Path(os.environ["STUB_REPLY"]).read_text()}}
if mode != "bare":  # "bare": a stream without the model, cost and duration
    print(json.dumps({{"type": "system", "subtype": "init", "model": "stub-model"}}))
    result.update(total_cost_usd=0.25, duration_ms=1500)
print(json.dumps(result))
"""


@pytest.fixture
def harness(tmp: Path, monkeypatch) -> Path:
    """A stub `claude` that logs what it was given and answers per `STUB_MODE`."""
    stub = tmp / "claude"
    stub.write_text(STUB.format(python=sys.executable))
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    (tmp / "log").mkdir()
    monkeypatch.setenv("STUB_LOG", str(tmp / "log"))
    monkeypatch.delenv("CI", raising=False)
    return stub


def reply_for(case: score.Case) -> str:
    """A reply that catches `case`: its first location and one term of each keyword group, in its block."""
    path, line = case.locations[0]
    return review(finding(" ".join(group[0].rstrip("*") for group in case.keywords), path, line))


def test_the_live_run_spends_nothing_without_the_flag_and_never_under_ci(tmp: Path, monkeypatch, capsys) -> None:
    calls = []
    monkeypatch.setattr(live.subprocess, "run", lambda *a, **k: calls.append(a))
    assert live.main(["--persona", "architecture", "--out", str(tmp)]) == 0
    planned = live.RUNS * sum(case.lens == "architecture" for case in score.load_cases())
    assert f"0 already recorded, {planned} to dispatch" in capsys.readouterr().out
    assert not calls and not any(tmp.iterdir())
    monkeypatch.setenv("CI", "true")
    assert live.main(["--yes-spend", "--persona", "architecture", "--out", str(tmp)]) == 2 and not calls


def test_the_live_run_is_isolated_records_scores_and_skips_what_it_has(tmp: Path, harness: Path, monkeypatch,
                                                                       capsys) -> None:
    case = case_by_id("install-prune-user-folders")
    (tmp / "reply.md").write_text(reply_for(case))
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    argv = ["--yes-spend", "--case", case.id, "--runs", "1", "--label", "t", "--out", str(tmp / "rec"),
            "--claude", str(harness)]
    assert live.main(argv) == 0
    sent = json.loads((tmp / "log" / "argv.json").read_text())
    for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands", "--tools", "--agents"):
        assert flag in sent, flag
    agents = json.loads(sent[sent.index("--agents") + 1])
    assert agents["reviewer-architecture"]["tools"] == ["Read", "Grep", "Glob"]
    assert "# Lookups\n" in agents["reviewer-architecture"]["prompt"], "skills are off, so the persona carries its preloads"
    prompt = (tmp / "log" / "prompt.txt").read_text().replace(live.NO_LOOKUPS.strip(), "")
    assert live.NO_LOOKUPS.strip() in (tmp / "log" / "prompt.txt").read_text(), "the persona is told what it lacks"
    assert "code index" not in prompt and "mcp__" not in prompt and "+++ b/install.sh" in prompt
    assert "install.sh" in (tmp / "log" / "files.txt").read_text(), "the persona can read the changed file"
    assert "mean 1.00" in capsys.readouterr().out
    assert live.main(argv) == 0 and "1 already recorded, 0 to dispatch" in capsys.readouterr().out
    monkeypatch.setenv("STUB_MODE", "taint")
    assert live.main([*argv, "--redo"]) == 0
    out = capsys.readouterr().out
    assert "(tainted)" in out and "mean 0.00" in out, "a run that read outside its case is a listed miss"


def test_the_plain_arm_sends_one_generic_prompt_and_no_persona(tmp: Path, harness: Path, monkeypatch,
                                                               capsys) -> None:
    case = case_by_id("install-prune-user-folders")
    path, line = case.locations[0]
    words = " ".join(group[0].rstrip("*") for group in case.keywords)
    (tmp / "reply.md").write_text(f"1. **{path}:{line}** — {words}\n")
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    assert live.main(["--yes-spend", "--plain", "--case", case.id, "--runs", "1", "--label", "t",
                      "--out", str(tmp / "rec"), "--claude", str(harness)]) == 0
    sent = json.loads((tmp / "log" / "argv.json").read_text())
    # The isolation alone: no persona, and no turn cap (`claude --help` documents none; README "Isolation").
    assert sent == ["-p", *live.ISOLATION]
    prompt = (tmp / "log" / "prompt.txt").read_text()
    assert prompt.startswith(live.PLAIN_PROMPT) and "+++ b/install.sh" in prompt and "crew-reply" not in prompt
    assert (tmp / "rec" / "t" / score.PLAIN / case.id / "run-1.md").is_file()
    assert re.search(r"^plain +mean 1\.00", capsys.readouterr().out, re.M)


def test_the_live_run_records_each_tool_call_and_the_turn_count(tmp: Path, harness: Path, monkeypatch) -> None:
    case = case_by_id("install-prune-user-folders")
    (tmp / "reply.md").write_text(reply_for(case))
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    monkeypatch.setenv("STUB_MODE", "audit")
    assert live.main(["--yes-spend", "--case", case.id, "--runs", "1", "--label", "t", "--out", str(tmp / "rec"),
                      "--claude", str(harness)]) == 0
    meta = json.loads(next((tmp / "rec").rglob("run-1.meta.json")).read_text())
    assert meta["num_turns"] == 4 and meta["tainted"] == [] and meta["exit"] == 0
    assert meta["calls"] == [{"name": "Read", "path": "install.sh"}, {"name": "Grep", "pattern": "rm -rf", "path": "."},
                             {"name": "Glob", "pattern": "**/*.sh"}], "paths are relative to the case's scratch root"
    reply, meta = live.dispatch(str(tmp / "nowhere"), case, 5)
    assert {key: meta[key] for key in ("exit", "tainted", "outside_failed", "calls", "num_turns")} == {
        "exit": None, "tainted": [], "outside_failed": [], "calls": [], "num_turns": None}, "a failed start keeps it"
    assert meta["scratch"].startswith(f"reviewer-eval-{case.id}-")


@pytest.mark.parametrize(("mode", "recorded"), [
    ("ok", {"model": "stub-model", "cost_usd": 0.25, "duration_ms": 1500}),
    ("bare", {"model": None, "cost_usd": None, "duration_ms": None}),
])
def test_run_meta_records_model_cost_and_duration(tmp: Path, harness: Path, monkeypatch, mode: str,
                                                  recorded: dict) -> None:
    case = case_by_id("install-prune-user-folders")
    (tmp / "reply.md").write_text(reply_for(case))
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    monkeypatch.setenv("STUB_MODE", mode)
    assert live.main(["--yes-spend", "--case", case.id, "--runs", "2", "--label", "t", "--out", str(tmp / "rec"),
                      "--claude", str(harness)]) == 0
    meta = json.loads(next((tmp / "rec").rglob("run-1.meta.json")).read_text())
    assert {key: meta[key] for key in recorded} == recorded
    result = score.tally(tmp / "rec" / "t", score.load_cases())
    row, summed = result[case.lens], mode == "ok"
    assert (row["cost_usd"], row["duration_ms"]) == ((0.5, 3000) if summed else (None, None))
    assert ("cost $0.50  time 3 s" in score.render(result)) == summed


def test_audit_dispatch_judges_each_unaudited_miss_once(tmp: Path, harness: Path, monkeypatch, capsys) -> None:
    base, cand, x, miss = majority_miss(tmp)
    calls, answer = tmp / "log" / "calls.txt", tmp / "reply.md"
    monkeypatch.setenv("STUB_REPLY", str(answer))
    argv = [str(cand), "--against", str(base), "--audit"]
    spend = [*argv, "--yes-spend", "--claude", str(harness)]
    entry = f"{x.id} run(s) 2, 3"
    assert score.main(argv) == 4 and not calls.exists(), "--audit alone spends nothing"
    assert "unaudited miss(es)" not in capsys.readouterr().err, "the hint is for a run without --audit"
    assert score.main([*argv[:3], "--yes-spend"]) == 2 and "--yes-spend needs --audit" in capsys.readouterr().err
    monkeypatch.setenv("CI", "true")
    assert score.main(spend) == 2 and not calls.exists(), "never under CI"
    assert f"unaudited {x.lens}: {entry}" in capsys.readouterr().out, "a refusal still prints the bar"
    monkeypatch.delenv("CI")
    assert score.main([*spend[:-1], str(tmp / "nowhere"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["unaudited"][x.lens] == [entry], "and the --json payload"
    answer.write_text("It names the defect.\n")
    assert score.main(spend) == 4 and len(calls.read_text().splitlines()) == 2
    assert not (cand / score.AUDIT_FILE).exists(), "a reply that is not a JSON verdict stores nothing"
    err = capsys.readouterr().err
    assert f"judging {x.lens}/{x.id}/run-2…" in err and "no JSON verdict line" in err
    calls.unlink()
    answer.write_text('Judged.\n{"verdict": "caught", "reason": "names the defect"}\n')
    monkeypatch.setenv("STUB_MODE", "fail")  # a verdict-shaped reply from a failed call is no verdict
    assert score.main(spend) == 4 and not (cand / score.AUDIT_FILE).exists()
    assert "exit 1" in capsys.readouterr().err
    calls.unlink()
    monkeypatch.delenv("STUB_MODE")
    assert score.main(spend) == 0 and len(calls.read_text().splitlines()) == 2, "one dispatch per unaudited run"
    assert "audit: judged 2 run(s), cost $0.50" in capsys.readouterr().err
    sent = json.loads((tmp / "log" / "argv.json").read_text())
    assert sent[sent.index("--tools") + 1] == "" and "--restricted" in sent and "--agents" not in sent
    prompt = (tmp / "log" / "prompt.txt").read_text()
    assert all(f"{path}:{line}" in prompt for path, line in x.locations) and "0 finding(s)" in prompt
    assert f"within {score.WINDOW} lines" in prompt
    assert prompt.index(f"<defect>\n{x.defect}\n</defect>") < prompt.index(f"<reply>\n{miss}\n</reply>")
    assert prompt.rstrip().endswith("when unsure, answer missed."), "the question and its format come last"
    stored = json.loads((cand / score.AUDIT_FILE).read_text())
    assert stored == {f"{x.lens}/{x.id}/run-{n}": {"verdict": "caught", "reason": "names the defect",
                                                   "model": "stub-model", "cost_usd": 0.25,
                                                   "sha256": hashlib.sha256(miss.encode()).hexdigest()}
                      for n in (2, 3)}
    calls.unlink()
    assert score.main(spend) == 0 and not calls.exists(), "a judged run is never sent again"


def test_the_audit_stops_after_three_judge_failures_in_a_row(tmp: Path, harness: Path, monkeypatch, capsys) -> None:
    x, y = [case for case in score.load_cases() if case.lens == "adversarial"][:2]
    base, cand = tmp / "base", tmp / "cand"  # as in `majority_miss`, with four unaudited runs instead of two
    record_runs(base, x.lens, x.id, [reply_for(x)] * 3)
    record_runs(base, y.lens, y.id, [review()] * 3)
    record_runs(cand, x.lens, x.id, [reply_for(x), *[review()] * 4])
    record_runs(cand, y.lens, y.id, [reply_for(y)] * 5)
    monkeypatch.setenv("STUB_MODE", "fail")
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    assert score.main([str(cand), "--against", str(base), "--audit", "--yes-spend", "--claude", str(harness)]) == 4
    assert len((tmp / "log" / "calls.txt").read_text().splitlines()) == 3
    assert "3 judge calls failed in a row; stopping" in capsys.readouterr().err


def test_a_mistyped_root_path_is_outside_and_only_a_read_that_returned_something_taints(
        tmp: Path, harness: Path, monkeypatch) -> None:
    """A model that copies its random scratch suffix wrong reads a path outside the root: the check is right to call
    it outside. When that read failed, nothing was read, so the run is not tainted; a read outside that succeeded is."""
    case = case_by_id("install-prune-user-folders")
    (tmp / "reply.md").write_text(reply_for(case))
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    monkeypatch.setenv("STUB_MODE", "typo")
    argv = ["--yes-spend", "--case", case.id, "--runs", "1", "--label", "t", "--out", str(tmp / "rec"),
            "--claude", str(harness)]
    assert live.main(argv) == 0
    meta = json.loads(next((tmp / "rec").rglob("run-1.meta.json")).read_text())
    typo = meta["outside_failed"][0].split(" ", 1)[1]
    assert meta["tainted"] == [] and len(meta["outside_failed"]) == 1
    assert Path(typo).name == "install.sh" and Path(typo).parent.name != meta["scratch"], "the suffix differs"
    assert Path(typo).parent.name[:-1] == meta["scratch"][:-1], "only the last character of the suffix"
    assert meta["calls"][0]["error"] is True and meta["calls"][1] == {"name": "Read", "path": "install.sh"}
    monkeypatch.setenv("STUB_RESULT", "ok")
    assert live.main([*argv, "--redo"]) == 0
    meta = json.loads(next((tmp / "rec").rglob("run-1.meta.json")).read_text())
    assert len(meta["tainted"]) == 1 and meta["outside_failed"] == [], "an outside read that returned is a taint"


def test_the_live_run_stops_after_three_failures_in_a_row(tmp: Path, harness: Path, monkeypatch) -> None:
    monkeypatch.setenv("STUB_MODE", "fail")
    assert live.main(["--yes-spend", "--persona", "architecture", "--label", "t", "--out", str(tmp / "rec"),
                      "--claude", str(harness)]) == 3
    records = sorted((tmp / "rec").rglob("run-*.md"))
    assert len(records) == 3 and all("partial output" in path.read_text() for path in records)
    reply, meta = live.dispatch(str(tmp / "nowhere"), case_by_id("install-prune-user-folders"), 5)
    assert reply.startswith(live.FAILED) and meta["exit"] is None, "a harness that cannot start is a failed record"


def test_a_design_case_counts_the_approach_verdict_before_the_findings() -> None:
    """A design reply judges the whole change in its assessment (the approach); a defect case never does."""
    design = next(c for c in score.load_cases() if c.match_code and c.kind != "spec")
    words = " ".join(group[0].rstrip("*") for group in design.keywords)
    assert score.catches(review(clause=f"redirect: {words}"), design)
    # A pre-block reply: its preamble is the approach; the same words after its first item are not.
    item = "1. [attention · 3] **`x.py:1`** — a nit\n"
    legacy = f"Assessment: request-changes — redirect: {words}\n\n{item}"
    assert score.catches(legacy, design)
    assert not score.catches(f"Assessment: approve — fine\n\n{item}\n{words}\n", design)
    assert not score.catches(f"{live.FAILED} — no reply within 60 s\n\n{legacy}", design), "a failure record is a miss"
    defect = next(c for c in score.load_cases() if not c.match_code and c.kind != "spec")
    plain = " ".join(group[0].rstrip("*") for group in defect.keywords)
    assert not score.catches(review(clause=plain), defect)


def design_words() -> tuple[score.Case, str]:
    design = next(c for c in score.load_cases() if c.match_code and c.kind != "spec")
    return design, " ".join(group[0].rstrip("*") for group in design.keywords)


@pytest.mark.parametrize("line", ["Approach: redirect — {words}", "**Approach:** reject — {words}",
                                  "**Approach: redirect** — {words}"])
def test_a_design_case_credits_a_redirect_approach(line: str) -> None:
    """A block-format design reply states its approach verdict in prose before the block; that paragraph is part of
    its assessment when the verdict says the approach is wrong."""
    design, words = design_words()
    text = f"{line.format(words=words)}\nAlternatives considered:\n- another — loses\n\n{review(clause='fine')}"
    assert score.catches(text, design)


def test_a_design_case_never_credits_an_endorse_approach() -> None:
    design, words = design_words()
    assert not score.catches(f"Approach: endorse — {words}\n\n{review(clause='fine')}", design)
    assert not score.catches(f"Approach: redirect — fine\n\n{words}\n\n{review(clause='fine')}", design), \
        "only the Approach paragraph counts"
