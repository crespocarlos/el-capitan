#!/usr/bin/env python3
"""The seeded-defect reviewer eval, offline: the cases, `score.py` against recorded replies, and `live.py`'s guards.

No test dispatches a persona. The recorded `sample` replies are hand-written plumbing fixtures (hits, a wrong
line, a missing keyword, a failed, missing and tainted run), not model output; a real run is the owner's `live.py`.
`live.py` is exercised against a stub harness that records its argv, prompt and working directory.
"""
from __future__ import annotations

import dataclasses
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
    problems = score.compare(baseline, fell)["adversarial"]
    assert any("1 run(s) against the baseline's 3" in p for p in problems), problems
    assert any("below 0.4" in p for p in problems) and any(p.startswith("a:") for p in problems)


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
print(json.dumps({{"type": "result", "num_turns": 4, "result": pathlib.Path(os.environ["STUB_REPLY"]).read_text()}}))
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
