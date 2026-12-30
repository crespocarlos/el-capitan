#!/usr/bin/env python3
"""`elcap-assemble-packages.py`: the packages every persona reads, and the prior-round machinery behind them.

Every persona receives the same shared head and the whole diff as a byte-identical prefix, then its
own material; the prompt tier does not re-send what the diff already quotes; an earlier round's
findings arrive with the author's recorded decision; and a file reviewed unchanged since that round
is collapsed with its hunk ids still citable. The command runs in this process (`cli_runner`).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest
from cli_runner import run as cli

from lib.markdown import fill

TOOL = Path(__file__).resolve().parents[1] / "src" / "tools" / "elcap_tool.py"


ASKED = ["Does any other prompt still state the old rule?", "Which agent loads prompt.md and when?"]
GATE = "Size gate: full diff — 1 files, 3 changed lines"
MODE = "# Mode\n\nSelf review of the test tree.\n"


LENSES = ("acceptance", "attack", "conventions", "core", "impact", "prompts")
NO_PROMPTS = LENSES[:-1]


def dispatch(run: Path, *flags: str, lenses: tuple[str, ...] = LENSES) -> subprocess.CompletedProcess:
    """`elcap tool review-dispatch --review-dir <run> --questions <questions>`, `ASKED` for each of `lenses`: the
    packages, then the size, skip and slice lines."""
    return cli(TOOL, "review-dispatch", "--review-dir", str(run), "--questions", json.dumps(dict.fromkeys(lenses, ASKED)), *flags)

DIFF = """diff --git a/prompt.md b/prompt.md
--- a/prompt.md
+++ b/prompt.md
@@ -2,3 +2,4 @@
 line two
-old rule
+new rule
+extra rule
 line five
"""

WHOLE = """# Prompt

line two
new rule
extra rule
line five
line six
"""


def build(tmp: Path, config: dict | None = None, guidance: dict | None = None, lenses: tuple[str, ...] = LENSES) -> Path:
    run = tmp / "review" / "20260101000000"
    run.mkdir(parents=True)
    (run / "package.diff").write_text(DIFF)
    (run / "hunks.index.md").write_text("# Hunk index (1 hunk in 1 file)\n\n- `prompt.md`: h1 @2(+2/-1)\n")
    (run / "hunks.json").write_text(json.dumps({
        "files": [{"path": "prompt.md", "hunkIds": ["h1"]}], "hunks": [{"id": "h1", "file": "prompt.md"}]}))
    (run / "layers.json").write_text(json.dumps({"layers": [{
        "id": "L1", "kind": "prompts", "title": "one prompt change", "explainer": "- why",
        "review_focus": "- what", "hunks": ["h1"], "hunk_notes": {"h1": "the rule"}}]}))
    (run / "mem.md").write_text("no entries\n")
    (run / "agent-context.json").write_text(json.dumps({"files": guidance or {}}))
    repo = tmp / "repo"
    repo.mkdir()
    (repo / "prompt.md").write_text(WHOLE)
    (tmp / "SPEC.md").write_text("# Spec\n\nSPEC for the task\n")
    payload = {"mode": MODE, "repo": str(repo), "prompt_files": ["prompt.md"], "size_gate": GATE, "spec": str(tmp / "SPEC.md")}
    payload.update(config or {})
    (run / "assemble.json").write_text(json.dumps(payload))
    result = dispatch(run, lenses=lenses)
    assert result.returncode == 0, result.stderr
    return run


def read(run: Path, persona: str) -> str:
    return (run / f"{persona}.in.md").read_text()


def test_prompt_tier_elides_what_the_diff_already_quotes(tmp: Path) -> None:
    """Collapsing a run shifts every offset after it, so kept lines carry their file line numbers."""
    run = build(tmp)
    text = read(run, "prompts")
    tier = text[text.index("# Prompt tier"):]
    assert "\n6: line five\n" in tier and "\n7: line six\n" in tier, "unchanged text outside the hunk survives, numbered"
    assert "line two" not in tier, "a context line inside the hunk is already in the diff"
    assert "… (lines 2-5 are in the diff above)" in tier
    assert "new rule" not in tier, "the added line is in the diff"
    assert "\n1: # Prompt\n" in tier


def test_guidance_is_ranked_per_lens_and_the_package_names_what_the_cap_dropped(tmp: Path) -> None:
    data = "\n".join(f"data rule {n}" for n in range(2000))
    guidance = {"/repo/AGENTS.md": f"# Kibana\n\npreamble stays\n\n## Code Style Guidelines\ncss\n\n## Data model\n{data}\n"}
    lens = build(tmp / "lens", guidance=guidance)
    text = read(lens, "core")
    assert "preamble stays" in text and "## Code Style Guidelines" in text and "data rule 1999" not in text
    assert "Dropped at the 16000-byte cap: AGENTS.md: Data model (cut). Read that file" in text, "named in the package"
    assert "AGENTS.md: Code Style Guidelines. Read that file" in read(lens, "impact"), "its own topic first"
    explicit = build(tmp / "explicit", {"guidance_keep": {"core": ["Data"]}}, guidance)
    assert "data rule 1999" in read(explicit, "core"), "an assemble.json keep-list overrides the default"


def test_lens_questions_come_last_and_a_spine_diff_needs_its_size_gate(tmp: Path) -> None:
    asked = ("attack", "conventions", "core", "prompts")
    run = build(tmp, lenses=asked)
    assert "## Lenses in this run\n\nBeside you: conventions, attack, prompts.\n" in read(run, "core"), "core learns which lanes to drop"
    assert "## Lenses in this run\n" not in read(run, "attack")
    text = read(run, "prompts")
    section = text[text.index("## Questions for this lens"):]
    assert text.index("# Prompt tier") < text.index("## Questions for this lens"), "questions follow the evidence"
    assert f"1. {ASKED[0]}" in section and f"2. {ASKED[1]}" in section
    assert not (run / "impact.in.md").exists(), "a lens not asked gets no package"
    config = json.loads((run / "assemble.json").read_text())
    assert config["selected"] == list(asked), "the selection is the questions' keys"
    (run / "assemble.json").write_text(json.dumps({key: value for key, value in config.items() if key != "size_gate"}))
    missing = dispatch(run, lenses=asked)
    assert missing.returncode == 1 and "the diff is spine-sized: pass size_gate" in missing.stderr, missing.stderr
    spine = dispatch(run, "--size-gate", "Size gate: spine strategy — 1 spine files", lenses=asked)
    assert spine.returncode == 0 and "Size gate: spine strategy" in read(run, "prompts"), spine.stderr


def test_elision_falls_back_when_the_index_disagrees(tmp: Path) -> None:
    """An edited or truncated package.diff must not delete prompt text while claiming it is above."""
    run = build(tmp)
    (run / "hunks.json").write_text(json.dumps({
        "files": [{"path": "prompt.md", "hunkIds": ["h1", "h2"]}],
        "hunks": [{"id": "h1", "file": "prompt.md"}, {"id": "h2", "file": "prompt.md"}]}))
    result = dispatch(run)
    assert result.returncode == 0, result.stderr
    assert "sent whole" in result.stdout, "the fallback must be visible in the run output"
    tier = read(run, "prompts")
    assert "line two" in tier and "new rule" in tier, "the whole file must be present"
    # With no hunk index at all, the whole file is sent too.
    (run / "hunks.json").unlink()
    result = dispatch(run)
    assert result.returncode == 0, result.stderr
    tier = read(run, "prompts")
    assert "… (lines" not in tier and "new rule" in tier


def test_a_refusal_leaves_no_half_written_package_set(tmp: Path) -> None:
    """A typo'd section name is refused by name, and a refusal on the last persona must not leave the first four beside
    stale files."""
    guidance = {"/repo/AGENTS.md": "# R\n\n## Tests\nx\n"}
    run = tmp / "review" / "20260101000004"
    run.mkdir(parents=True)
    (run / "package.diff").write_text(DIFF)
    (run / "hunks.index.md").write_text("# Hunk index\n\n- `prompt.md`: h1 @2(+2/-1)\n")
    (run / "agent-context.json").write_text(json.dumps({"files": guidance}))
    (run / "attack.in.md").write_text("STALE from an earlier run")
    (run / "assemble.json").write_text(json.dumps({
        "mode": MODE, "guidance_keep": {"attack": ["Tests"], "prompts": ["No Such Section"]}, "size_gate": GATE}))
    result = dispatch(run)
    assert result.returncode == 2
    assert "names no section" in result.stderr and "Tests" in result.stderr
    assert (run / "attack.in.md").read_text() == "STALE from an earlier run"


def test_pr_mode_refuses_local_excerpts(tmp: Path) -> None:
    """PR mode must not ship local excerpts (`--help` is `test_command_names.py`'s)."""

    run = tmp / "review" / "20260101000005"
    run.mkdir(parents=True)
    (run / "package.diff").write_text(DIFF)
    (run / "hunks.index.md").write_text("# Hunk index\n\n- `prompt.md`: h1 @2(+2/-1)\n")
    (run / "agent-context.json").write_text(json.dumps({"files": {}}))
    pr = {"mode": MODE, "mode_kind": "pr", "consumers": [["prompt.md", 1, 2, "a consumer"]]}
    (run / "assemble.json").write_text(json.dumps(pr))
    result = dispatch(run)
    assert result.returncode == 2
    assert "PR mode" in result.stderr and "consumers" in result.stderr
    # With the extras removed, the same run packages normally.
    (run / "assemble.json").write_text(json.dumps({"mode": MODE, "mode_kind": "pr", "repo": str(tmp), "size_gate": GATE}))
    assert dispatch(run).returncode == 0


def file_diff(path: str, body: str) -> str:
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,1 +1,2 @@\n context\n"
            + "".join(f"+{line}\n" for line in body.splitlines()))


def custom_run(tmp: Path, files: dict[str, str], layers: list[dict], config: dict | None = None):
    """A review directory over several files; `layers` is `[(kind, [path, ...])]` shaped dicts."""
    run = tmp / "review" / "20260101000002"
    run.mkdir(parents=True)
    (run / "package.diff").write_text("".join(file_diff(p, b) for p, b in files.items()))
    hunks = [{"id": f"h{i}", "file": p} for i, p in enumerate(files, 1)]
    ids = {p: f"h{i}" for i, p in enumerate(files, 1)}
    (run / "hunks.index.md").write_text("# Hunk index\n\n" + "".join(f"- `{p}`: {ids[p]}\n" for p in files))
    (run / "hunks.json").write_text(json.dumps({"files": [], "hunks": hunks}))
    (run / "layers.json").write_text(json.dumps({"layers": [
        {"id": kind, "kind": kind, "title": kind, "explainer": "e", "review_focus": "f", "hunks": [ids[p] for p in paths]}
        for kind, paths in layers]}))
    (run / "mem.md").write_text("none\n")
    (run / "agent-context.json").write_text(json.dumps({"files": {}}))
    (run / "assemble.json").write_text(json.dumps({"mode": MODE, "size_gate": GATE, **(config or {})}))
    done = dispatch(run, "--json", lenses=NO_PROMPTS)
    assert done.returncode == 0, done.stderr
    return run, done.stdout


CODE_FILES = {"web/App.tsx": "const total = computeTotal(rows)", "core/engine.ts": "function computeTotal(rows) {}",
              "core/other.ts": "const unrelated = 1", "docs/guide.md": "notes about nothing"}
CODE_LAYERS = [("ui", ["web/App.tsx"]), ("core", ["core/engine.ts", "core/other.ts"]), ("docs", ["docs/guide.md"])]


@pytest.mark.parametrize(
    "repo,expected",
    [  # the add-on's Kibana skill is gated to a repository named kibana, like the edit gate
        ("webapp", {"core": ["typescript"], "conventions": ["typescript"], "attack": [], "impact": [], "acceptance": []}),
        ("kibana", {"core": ["kibana", "typescript"], "conventions": ["kibana", "typescript"], "attack": [], "impact": ["kibana"], "acceptance": []}),
    ],
    ids=["other-repo", "kibana-repo"],
)
def test_a_ts_diff_carries_each_lens_the_skills_its_rules_name(tmp: Path, monkeypatch: pytest.MonkeyPatch, repo: str, expected: dict) -> None:
    """Each lens's package carries the skills its `skills.when` rules in personas.json name for the diff's files (core and
    conventions: every path skill; impact: those but the style and prompt ones), less a skill the edit gate limits to other
    repositories (`skill-gates.json`); each is tagged by name, its headings nested under the section's."""
    monkeypatch.setenv("HOME", str(tmp / "home"))
    (tmp / "home" / ".agent").mkdir(parents=True)
    (tmp / "home" / ".agent" / "install-manifest.json").write_text(json.dumps({"addon": True}))
    run, _ = custom_run(tmp, CODE_FILES, CODE_LAYERS, {"repo": str(tmp / repo)})
    for persona in NO_PROMPTS:
        section = read(run, persona).partition("\n## Skills for this run\n")[2]
        skills = section[: section.rfind("</skill>") + 1] if "</skill>" in section else ""
        assert re.findall(r'^<skill name="([\w-]+)">$', skills, re.M) == expected[persona], persona
        assert not re.search(r"^#{1,2} ", skills, re.M), "a skill's own headings sit below the section's"
    assert '<skill name="typescript">\n### TypeScript and React\n' in read(run, "core")


def test_a_lens_rule_picks_a_skill_by_its_own_paths_and_by_an_absent_lens() -> None:
    """impact carries testing only when the diff touches a test; core carries prompt-authoring for a prompt file
    only while the prompts lens is not in the run (prompts preloads it)."""
    from core.repo.guidance import run_skills
    from core.review.assemble_build import SkillRun, package_skills

    table, here = run_skills(), (Path("/x/webapp"),)
    assert "testing" in package_skills("impact", table, SkillRun(["src/a.py", "tests/test_a.py"], ["core", "impact"], here))
    assert "testing" not in package_skills("impact", table, SkillRun(["src/a.py"], ["core", "impact"], here))
    prompt = ["agents/reviewer-core.md"]
    assert "prompt-authoring" in package_skills("core", table, SkillRun(prompt, ["core"], here))
    assert "prompt-authoring" not in package_skills("core", table, SkillRun(prompt, ["core", "prompts"], here))


def test_slicing_is_opt_in_and_keeps_every_hunk_reachable(tmp: Path) -> None:
    def shown(run: Path, persona: str) -> str:
        text = read(run, persona)
        return text[text.index("# Diff"):text.index("\n```\n", text.index("```diff"))]

    whole, _ = custom_run(tmp / "off", CODE_FILES, CODE_LAYERS)
    deleted_scope = fill("core.review.assemble_build", "deleted-scope.md")
    whole_scope = shown(whole, "acceptance")
    assert "core/other.ts" in whole_scope, "no slice unless asked"
    assert deleted_scope in whole_scope
    run, out = custom_run(tmp / "on", CODE_FILES, CODE_LAYERS, {"slice": True})
    flow = shown(run, "acceptance")
    assert "web/App.tsx" in flow and "docs/guide.md" in flow, "its primary layers"
    assert "core/engine.ts" in flow, "closure: App.tsx calls a symbol engine.ts defines, so it travels with it"
    assert "core/other.ts" not in flow and "sliced to 3 of 4 files" in flow, flow[:400]
    assert deleted_scope in flow
    for persona in ("attack", "impact", "core"):
        assert all(path in shown(run, persona) for path in CODE_FILES), f"{persona} keeps the whole diff"
    note = json.loads((run / "manifest.json").read_text())["personas"]["sliced"]["acceptance"]
    assert note["files"] == 3 and note["of"] == 4 and note["closure"] == ["core/engine.ts"], note
    assert "sliced 3 of 4 files" in out, out


def test_the_coverage_gate_refuses_a_slice_that_would_lose_a_hunk(tmp: Path) -> None:
    from core.replies import Layer
    from core.review import assemble_build
    diff = "".join(file_diff(p, b) for p, b in CODE_FILES.items())
    hunks = {"hunks": [{"id": f"h{i}", "file": p} for i, p in enumerate(CODE_FILES, 1)]}
    layers = [Layer(kind, kind, kind, "e", "f", [hunk]) for kind, hunk in (("ui", "h1"), ("core", "h2"))]
    sliced, note = assemble_build.plan(layers, hunks, diff, ["acceptance"])
    assert sliced == {} and "coverage gate" in note, (sliced, note)
    with_full, _ = assemble_build.plan(layers, hunks, diff, ["acceptance", "attack"])
    assert list(with_full) == ["acceptance"], "a lens reading the whole diff covers the rest"
    assert assemble_build.plan([], hunks, diff, ["attack"])[0] == {}


# --- the layout: one shared head and the whole diff before any per-persona material -------------

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "assemble"
PERSONAS = LENSES
CONSUMER_PERSONAS = ("acceptance", "attack", "core", "impact")
PRIOR_HEADING = "## Already reported in an earlier round"
TAIL_HEADINGS = ("# Size gate", "## Spec", "## Reading map", "# Repository guidance", PRIOR_HEADING)


def layout(tmp: Path, config: dict | None = None) -> tuple[Path, str]:
    """A packaged review built from the checked-in fixtures, with an earlier round carrying one finding."""
    repo = tmp / "repo"
    (repo / "prompts").mkdir(parents=True)
    (repo / "prompts" / "rule.md").write_text("# Rule\n\n## Rule\nnew wording\nextra wording\nkeep this line\n")
    (repo / "src" / "core" / "review").mkdir(parents=True)
    (repo / "src" / "core" / "review" / "assemble_build.py").write_text(
        "def build(persona, review_dir, config, shared, hunks_json):\n    report = {\"whole\": []}\n    parts = [shared]\n    return parts\n")
    previous = tmp / "review" / "20260101000000"
    previous.mkdir(parents=True)
    (previous / "consolidation.json").write_text(json.dumps([{"file": "src/core/review/assemble_build.py", "line": 18, "label": "nit",
                                                               "fingerprint": "aaa", "title": "The build reads the diff twice", "disposition": "patch"}]))
    review = tmp / "review" / "20260102000000"
    review.mkdir(parents=True)
    for name in ("package.diff", "hunks.index.md", "hunks.json", "layers.json", "agent-context.json", "mem.md"):
        (review / name).write_bytes((FIXTURES / name).read_bytes())
    (tmp / "SPEC.md").write_text("# Spec\n\nSPEC for the task\n")
    payload = {"mode": MODE, "repo": str(repo), "spec": str(tmp / "SPEC.md"), "size_gate": "Size gate: full diff — 2 files, 4 changed lines\n",
               "consumers": [["src/core/review/assemble_build.py", 18, 21, "the builder"]], "prompt_files": ["prompts/rule.md"],
               "prior_review_dir": str(previous), "guidance_keep": {"core": ["Testing"]}, **(config or {})}
    (review / "assemble.json").write_text(json.dumps(payload))
    result = dispatch(review)
    assert result.returncode == 0, result.stderr
    return review, result.stdout


def fixture_diff() -> str:
    """The fixture's diff as a package carries it: each row behind its file line."""
    from core.review.review_hunks import numbered

    return numbered((FIXTURES / "package.diff").read_text(encoding="utf-8"))


def test_the_layout_shares_a_byte_identical_head_and_the_whole_diff(tmp: Path) -> None:
    """Contract, hunk reference and memory, then the diff byte for byte; personas first differ after it."""
    review, report = layout(tmp)
    texts = {persona: (review / f"{persona}.in.md").read_text(encoding="utf-8") for persona in PERSONAS}
    diff = fixture_diff()
    for persona, text in texts.items():
        order = ["# Shared reviewer contract", "## Hunk reference", "\n# Repo memory\n", "\n## Prior outcomes\n", "# Diff (package.diff", *TAIL_HEADINGS]
        order += ["# Consumers of the changed contracts"] if persona in CONSUMER_PERSONAS else []
        order += ["# Prompt tier"] if persona == "prompts" else []
        positions = [text.index(heading) for heading in order]
        assert positions == sorted(positions), f"{persona}: {list(zip(order, positions))}"
        assert text.count(diff) == 1, f"{persona} must carry the diff once, unchanged"
        tail = text[text.index(diff) + len(diff):]
        assert "SPEC for the task" in tail and "The build reads the diff twice" in tail, persona
        assert ("# Consumers of the changed contracts" in tail) == (persona in CONSUMER_PERSONAS), persona
        assert ("# Prompt tier" in tail) == (persona == "prompts"), persona
    head = texts["attack"][:texts["attack"].index(diff) + len(diff)]
    assert all(text.startswith(head) for text in texts.values()), "the head and diff are not a shared prefix"
    assert "Your primary layers: 1" in texts["attack"] and "the builder" in texts["impact"]
    narrowed = texts["core"][texts["core"].index(diff):]
    assert "## Testing" in narrowed and "## File layout" not in narrowed and "## File layout" in texts["impact"]
    assert "guidance narrowed, 1 section(s) dropped" in report and "File layout" in report, report
    # The contract's two files open every package whole, in order, one blank line apart.
    references = Path(__file__).resolve().parents[1] / "agents" / "references"
    first, second = ((references / name).read_text(encoding="utf-8") for name in ("reviewer-contract.md", "reviewer-reads.md"))
    assert all(text.startswith(first + "\n" + second + "\n---\n\n") for text in texts.values())


# --- the prior-round block and the machinery behind it -------------------------------------------

PRIOR = {"file": "prompt/discovery.md.text", "line": 11, "label": "nit", "fingerprint": "aaa",
         "title": "The flaky flag and the flaky_probe reason are explained in two bullets", "disposition": "patch"}


def prior_dir(tmp: Path, findings: list | None) -> Path:
    directory = tmp / "review" / "20260101000000"
    directory.mkdir(parents=True)
    (directory / "run.json").write_text("{}")
    if findings is not None:
        (directory / "consolidation.json").write_text(json.dumps(findings))
    return directory


def test_the_prior_block_lists_findings_with_the_authors_decision_only_when_recorded(tmp: Path) -> None:
    from core.review.assemble_inputs import prior_section

    directory = prior_dir(tmp, [PRIOR, dict(PRIOR, fingerprint="bbb", title="word " * 200)])
    block = prior_section(directory).body
    lines = [line for line in block.splitlines() if line.startswith("- [nit]")]
    assert PRIOR["title"] in block and "prompt/discovery.md.text:11" in block and "new evidence" in block.lower(), block
    assert not any(word in lines[0] for word in ("fixed", "rejected", "deferred", "skipped")), "an unrecorded decision was invented"
    assert all(len(line) < 220 for line in lines), "a long title is cut to keep the block small"
    (tmp / "review" / "outcomes.jsonl").write_text(json.dumps({"fingerprint": "aaa", "outcome": "rejected"}) + "\n")
    assert "rejected" in prior_section(directory).body
    assert prior_section(prior_dir(tmp / "empty", [])).body == "" and prior_section(prior_dir(tmp / "none", None)).body == ""


def test_content_identity_is_gits_blob_id_and_unchanged_needs_it_on_both_sides(tmp: Path) -> None:
    from core.review import review_workspace as manifest
    target = tmp / "a.ts"
    target.write_text("one\n")
    assert manifest.blob_id(target) == hashlib.sha1(b"blob %d\0" % len(target.read_bytes()) + target.read_bytes()).hexdigest()
    git = subprocess.run(["git", "hash-object", "--", str(target)], capture_output=True, text=True)
    assert git.returncode != 0 or manifest.blob_id(target) == git.stdout.strip(), "blob id disagrees with git"
    assert manifest.blob_id(tmp / "gone.ts") is None
    (tmp / "b.ts").write_text("two\n")
    first = manifest.manifest(tmp, ["a.ts", "b.ts", "missing.ts"])
    assert list(first["files"]) == ["a.ts", "b.ts"]
    (tmp / "b.ts").write_text("changed\n")
    (tmp / "c.ts").write_text("three\n")
    assert manifest.unchanged_since(tmp, manifest.manifest(tmp, ["a.ts", "b.ts", "c.ts"]), first) == {"a.ts"}
    run = tmp / "review" / "20260101000000"
    run.mkdir(parents=True)
    manifest.write(run, first)
    assert manifest.read(run) is not None and manifest.read(run / manifest.MANIFEST_FILE) is not None and manifest.read(tmp / "absent") is None


def test_discovery_finds_the_previous_review_round_only(tmp: Path) -> None:
    from core.review import review_workspace as manifest
    review = tmp / "review"
    for name in ("20260101000000", "20260102000000", "20260103000000", "notes"):
        (review / name).mkdir(parents=True)
        (review / name / "run.json").write_text("{}")
    assert manifest.prior_review_dir(review / "20260103000000") == review / "20260102000000"
    assert manifest.prior_review_dir(review / "20260101000000") is None
    (tmp / "runs" / "20260101000000").mkdir(parents=True)
    assert manifest.prior_review_dir(tmp / "runs" / "20260101000000") is None, "a directory outside review/ has no prior"
