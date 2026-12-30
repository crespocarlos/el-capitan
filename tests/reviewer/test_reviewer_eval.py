#!/usr/bin/env python3
"""The seeded-defect reviewer eval, offline: the cases, `score.py` against recorded replies, and `live.py`'s guards.

No test dispatches a persona. The recorded `sample` replies are hand-written plumbing fixtures (hits, a wrong
line, a missing keyword, a failed, missing and tainted run), not model output; a real run is the owner's `live.py`.
`live.py` is exercised against a stub harness that records its argv, prompt and working directory.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import sys
from pathlib import Path

import live
import pytest
import score

SAMPLE = score.HERE / "recorded" / "sample"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    """The recorded sample under the lens's current name: its folder keeps the one it was written under."""
    return shutil.copytree(SAMPLE / "adversarial", tmp_path / "sample" / "attack").parent


def reply(record: dict) -> str:
    """A reply: a prose line, then its elcap-reply block."""
    return f"For people.\n\n```elcap-reply\n{json.dumps(record)}\n```\n"


def review(*findings: dict, clause: str = "the change is right for its problem") -> str:
    return reply({"assessment": {"word": "request-changes", "clause": clause}, "findings": list(findings)})


def finding(title: str, file: str, line: int, comment: str = "", label: str = "attention") -> dict:
    return {"label": label, "title": title, "kind": "correctness", "confidence": 4, "file": file, "line": line,
            "evidence": f"{file}:{line}", "verified": True, "validation": "read it", "comment": comment}


def case_by_id(case_id: str) -> score.Case:
    return next(case for case in score.load_cases() if case.id == case_id)


def test_every_lens_has_three_resolvable_cases_with_specific_keywords() -> None:
    """Also: every new-side line of every hunk is that line of the case's `after` file, so the two copies cannot drift."""
    cases = score.load_cases()
    for persona in score.PERSONAS:
        assert sum(case.lens == persona for case in cases) >= score.MIN_CASES, persona
    for case in cases:
        files = {**case.context, **case.after}
        named = bool(case.locations and case.keywords and all(case.keywords))
        assert case.lens in score.PERSONAS and named != case.clean, f"{case.id}: a defect is located and named, a clean case has none"
        generic = {term for group in case.keywords for term in group if term.rstrip("*").lower() in score.GENERIC_TERMS}
        assert not generic, (case.id, generic)
        for path, line in case.locations:
            assert 1 <= line <= len(files[path].splitlines()), (case.id, path, line)
        assert case.hand_seeded == case.source.startswith("hand-seeded"), case.id
        assert not case.match_code or case.hand_seeded, f"{case.id}: match_code is for hand-seeded design cases"
    for case in (case for case in cases if case.kind == "diff"):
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


def test_the_scorer_reads_recorded_replies_per_run(sample: Path) -> None:
    result = score.tally(sample, score.load_cases())
    attack = result["attack"]
    assert attack["cases"]["status-guard-cr-heading"] == [True, False, False], "wrong line and wrong keywords miss"
    assert attack["cases"]["force-before-approval"] == [True, True, False], "an absolute anchor counts"
    own = sum(case.lens == "attack" for case in score.load_cases())  # the rate's denominator: every own case
    assert attack["runs"] == [round(2 / own, 3), round(1 / own, 3), 0.0]
    assert attack["mean"] == round((3 / own) / 3, 3)
    assert "force-before-approval run-3" in attack["missing"], "a missing reply is a listed miss"
    assert set(result) == {"attack"}, "a persona with no replies is not scored"
    # Findings per reply, over the replies recall scores (no failure record, no tainted run): five replies hold
    # 1 + 1 + 2 + 1 + 1, and only cr-heading run-2's anchor (line 10) is far from its case location.
    assert (attack["findings"], attack["unmatched"]) == (1.2, 0.2)
    assert score.volume(review(), case_by_id("force-before-approval")) == (0, 0)


def test_a_clean_case_is_caught_only_by_a_valid_reply_that_raises_nothing() -> None:
    case = case_by_id("conventions-clean")
    raised = review(finding("Title differs", "src/ledger/ticket.ts", 4, label="nit"))
    assert [score.catches(text, case) for text in (review(), raised, "It all looks fine.")] == [True, False, False]


HOOK = ".claude/hooks/check-task-spec-owner.sh"


@pytest.mark.parametrize("text", [
    # An unrelated finding at the defect's line, naming the CR only in code.
    review(finding("a MultiEdit payload skips the heading check", HOOK, 27, "The parser never sees `edits[]` or `\\r CR`.")),
    # The right words, but only in the prose outside the block.
    "The awk heading reader and a CR heading disagree.\n\n" + review(finding("the comment is long", HOOK, 27, label="nit")),
])
def test_a_finding_at_the_right_spot_about_something_else_is_not_a_catch(text: str) -> None:
    assert not score.catches(text, case_by_id("status-guard-cr-heading"))


LEGACY_REVIEW = f"""Assessment: request-changes — the hook is the only guard.

1. [blocking · 4] **`{HOOK}:27`** (hunk 1) — the awk misses a CR heading
```
awk '/^## Status$/'
```
A `## Status\\r` line slips past it.
Fix: read the status with `read_status`.

2. [needs more info · 2] **no test covers the hook** — is it installed?
"""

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
    assert score.findings(PLAIN_REPLY, "attack") == [], "a persona reply with no block or legacy item is a miss"
    bullets = f"- `{HOOK}:27` — the awk misses a CR\n* **`tests/hook_test.sh:3`** — untested\n"
    assert [(item.file, item.line) for item in score.findings(bullets, score.PLAIN)] == [(HOOK, 27), ("tests/hook_test.sh", 3)]
    case = case_by_id("status-guard-cr-heading")
    quoted = f"Looks fine.\n\n```markdown\n1. `{HOOK}:27` — the awk heading reader misses a carriage return\n```\n"
    assert score.findings(quoted, score.PLAIN) == [] and not score.catches(quoted, case, score.PLAIN)
    assert score.catches(PLAIN_REPLY + review(finding("the comment is long", HOOK, 27)), case, score.PLAIN), \
        "an elcap-reply fence in a plain reply is never parsed"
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
    assert result[case.lens]["plain_delta"] == round(1 / own, 3)
    assert result[case.lens]["unique_to_plain_rate"] == round(0.5, 3)
    assert result[case.lens]["unique_sample_status"] == "not measurable"
    assert score.PLAIN not in score.compare(result, result)


def test_the_bar_needs_the_runs_the_mean_and_every_always_caught_case() -> None:
    caught = {"a": [True, True, True], "b": [True, False, False]}
    baseline = {"attack": {"runs": [0.6] * 3, "mean": 0.6, "spread": 0.2, "cases": caught}}
    kept = {"a": [True] * 3, "b": [False] * 3}
    held = {"attack": {"runs": [0.45] * 3, "mean": 0.45, "spread": 0.0, "cases": kept}}
    assert score.compare(baseline, held) == {"attack": []}
    fell = {"attack": {"runs": [0.3], "mean": 0.3, "spread": 0.0, "cases": {"a": [False], "b": [True]}}}
    problems = score.failures(score.compare(baseline, fell)["attack"])
    assert any("1 run(s) against the baseline's 3" in p for p in problems), problems
    assert any("below 0.4" in p for p in problems) and any(p.startswith("a:") for p in problems)
    # An always-caught case fails only on a majority miss: a single flaky run is printed, not failed.
    flaky = {"attack": {"runs": [0.6] * 3, "mean": 0.6, "spread": 0.0, "cases": {"a": [True, False, True], "b": [False] * 3}}}
    verdicts = score.compare(baseline, flaky)
    assert not score.failures(verdicts["attack"]), verdicts
    assert score.tagged(verdicts, score.WARN)["attack"] == ["a missed in run(s) 2"]
    majority = {"attack": {**flaky["attack"], "cases": {"a": [False, True, False], "b": [False] * 3}}}
    assert any(p.startswith("a:") for p in score.failures(score.compare(baseline, majority)["attack"]))


def test_the_general_arm_is_scored_on_another_lens_case_and_held_to_the_bar(tmp: Path) -> None:
    """`reviewer-core`'s block parses as its own kind on a case of any lens, and its row gates like a persona's."""
    case = case_by_id("status-guard-cr-heading")
    record_runs(tmp, score.GENERAL, case.id, [reply_for(case)])
    result = score.tally(tmp, score.load_cases())
    assert result[score.GENERAL]["cases"][case.id] == [True] and not result[score.GENERAL]["unjudgeable"].get(case.id)
    assert f"on {case.lens} cases: general" in score.render(result)
    assert score.GENERAL in score.compare(result, result)


def record_runs(run_dir: Path, persona: str, case_id: str, texts: list[str]) -> None:
    for number, text in enumerate(texts, 1):
        target = run_dir / persona / case_id / f"run-{number}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def majority_miss(tmp: Path) -> tuple[Path, Path, score.Case, str]:
    """A baseline that catches case `x` in 3 of 3 runs and a candidate that misses it in runs 2 and 3; the candidate
    also catches a second case the baseline missed, so only the always-caught clause can fail."""
    x, y = [case for case in score.load_cases() if case.lens == "attack"][:2]
    base, cand, miss = tmp / "base", tmp / "cand", review()
    record_runs(base, x.lens, x.id, [reply_for(x)] * 3)
    record_runs(base, y.lens, y.id, [miss] * 3)
    record_runs(cand, x.lens, x.id, [reply_for(x), miss, miss])
    record_runs(cand, y.lens, y.id, [reply_for(y)] * 3)
    return base, cand, x, miss


def verdict_entry(verdict: str, text: str) -> dict:
    digest = "0" * 64 if verdict == "stale" else hashlib.sha256(text.encode()).hexdigest()
    return {"verdict": "caught" if verdict == "stale" else verdict, "sha256": digest, "model": "m", "reason": "r"}


@pytest.mark.parametrize(("stored", "code", "unaudited"), [
    ((None, None), 4, "2, 3"),  # no audit.json: the majority miss is unaudited, never a silent pass
    (("caught", "caught"), 0, ""),
    (("missed", "missed"), 1, ""),
    (("stale", "stale"), 4, "2, 3"),  # a verdict for a reply that changed since is no verdict
])
def test_audit_verdicts_decide_a_majority_miss(tmp: Path, capsys, stored: tuple, code: int, unaudited: str) -> None:
    base, cand, x, miss = majority_miss(tmp)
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
    assert printed["warn"][x.lens] == []
    assert not any(p.startswith("unaudited") for p in printed["bar"][x.lens])
    assert printed["tally"][x.lens]["cases"][x.id] == [True, False, False], "a verdict never rewrites the tally"
    if stored == (None, None):  # a hand-built tally (no `audit` key) fails the same miss as before
        row = {key: value for key, value in score.tally(cand, score.load_cases())[x.lens].items() if key != "audit"}
        problems = score.failures(score.compare(score.tally(base, score.load_cases()), {x.lens: row})[x.lens])
        assert any(p.startswith(f"{x.id}:") for p in problems), problems


MAJORITY = "caught in every baseline run, missed in a majority of candidate runs"


@pytest.mark.parametrize(("runs", "stored", "code", "entry"), [
    # A tainted run is a confirmed miss: never unjudged, never forgiven.
    ({1: "catch", 2: "miss", 3: "tainted"}, {2: "missed", 3: "caught"}, 1, "bar {lens}: {id}: {majority} (run(s) 2, 3)"),
])
def test_audit_verdicts_name_the_recorded_runs_and_never_forgive_an_unjudgeable_one(
        tmp: Path, capsys, runs: dict, stored: dict, code: int, entry: str) -> None:
    x, y = [case for case in score.load_cases() if case.lens == "attack"][:2]
    base, cand, miss = tmp / "base", tmp / "cand", review()
    record_runs(base, x.lens, x.id, [reply_for(x)] * 2)
    record_runs(base, y.lens, y.id, [miss] * 2)
    texts = {"catch": reply_for(x), "miss": miss, "tainted": reply_for(x)}
    for number, kind in runs.items():
        (cand / y.lens / y.id).mkdir(parents=True, exist_ok=True)
        (cand / y.lens / y.id / f"run-{number}.md").write_text(reply_for(y))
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


@pytest.mark.parametrize(("persona", "fields", "rise", "fails"), [
    ("attack", {"unmatched": 0.71}, None, True),
    ("attack", {"unmatched": 3.0}, "past", False),  # a rise past one spread does
])
def test_the_bar_fails_more_noise_without_more_recall(sample: Path, persona: str, fields: dict, rise: str | None,
                                                     fails: bool) -> None:
    baseline = score.tally(sample, score.load_cases())
    before = baseline[persona]
    if rise:  # the mean, relative to the baseline's own mean and spread, so the row holds for any case count
        fields = {**fields, "mean": before["mean"] + (0.01 if rise == "inside" else before["spread"] + 0.01)}
    candidate = {**baseline, persona: {**before, **fields}}
    problems = score.compare(baseline, candidate)[persona]
    assert any(p.startswith("unmatched findings per reply rose") for p in problems) == fails, problems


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
    assert live.main(["--persona", "impact", "--out", str(tmp)]) == 0
    planned = live.RUNS * sum(case.lens == "impact" for case in score.load_cases())
    assert f"0 already recorded, {planned} to dispatch" in capsys.readouterr().out
    assert not calls and not any(tmp.iterdir())
    monkeypatch.setenv("CI", "true")
    assert live.main(["--yes-spend", "--persona", "impact", "--out", str(tmp)]) == 2 and not calls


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
    assert agents["reviewer-impact"]["tools"] == ["Read", "Grep", "Glob"]
    assert "# Lookups\n" in agents["reviewer-impact"]["prompt"], "skills are off, so the persona carries its preloads"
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


def test_the_live_run_stops_after_three_failures_in_a_row(tmp: Path, harness: Path, monkeypatch, capsys) -> None:
    """The judge audit has the same stop."""
    monkeypatch.setenv("STUB_MODE", "fail")
    assert live.main(["--yes-spend", "--persona", "impact", "--label", "t", "--out", str(tmp / "rec"),
                      "--claude", str(harness)]) == 3
    records = sorted((tmp / "rec").rglob("run-*.md"))
    assert len(records) == 3 and all("partial output" in path.read_text() for path in records)
    reply, meta = live.dispatch(str(tmp / "nowhere"), case_by_id("install-prune-user-folders"), 5)
    assert reply.startswith(live.FAILED) and meta["exit"] is None, "a harness that cannot start is a failed record"
    x, y = [case for case in score.load_cases() if case.lens == "attack"][:2]
    base, cand = tmp / "base", tmp / "cand"  # as in `majority_miss`, with four unaudited runs instead of two
    record_runs(base, x.lens, x.id, [reply_for(x)] * 3)
    record_runs(base, y.lens, y.id, [review()] * 3)
    record_runs(cand, x.lens, x.id, [reply_for(x), *[review()] * 4])
    record_runs(cand, y.lens, y.id, [reply_for(y)] * 5)
    (tmp / "log" / "calls.txt").unlink()
    monkeypatch.setenv("STUB_REPLY", str(tmp / "reply.md"))
    capsys.readouterr()
    assert score.main([str(cand), "--against", str(base), "--audit", "--yes-spend", "--claude", str(harness)]) == 4
    assert len((tmp / "log" / "calls.txt").read_text().splitlines()) == 3
    assert "3 judge calls failed in a row; stopping" in capsys.readouterr().err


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
    # A block-format design reply states its approach verdict in prose before the block; only a redirect or reject
    # paragraph counts.
    for line in ("Approach: redirect — {words}", "**Approach:** reject — {words}", "**Approach: redirect** — {words}"):
        text = f"{line.format(words=words)}\nAlternatives considered:\n- another — loses\n\n{review(clause='fine')}"
        assert score.catches(text, design), line
    assert not score.catches(f"Approach: endorse — {words}\n\n{review(clause='fine')}", design)
    assert not score.catches(f"Approach: redirect — fine\n\n{words}\n\n{review(clause='fine')}", design), \
        "only the Approach paragraph counts"
