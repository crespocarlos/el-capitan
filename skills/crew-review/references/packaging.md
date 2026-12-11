# Package assembly and dispatch evidence

Step 5–6 detail for `crew-review`. The tool owns composition; this file says what to write, what
to check, and how the evidence reaches a persona. `REVIEW_ROOT` is the review directory.

## Layer map (diff modes only)

`prepare` (crew-review Step 2) writes `diff.patch`, `paths.txt` (the changed paths, one per line,
which the `--files` gates need; no other step writes it) and the hunk files below. In self and changes
mode it also writes `manifest.json`, the per-file content id that tells two rounds at one `HEAD`
apart, and sets `assemble.json` `prior_review_dir` to the earlier round, so every package gains its
findings under `## Already reported in an earlier round`: that block stops a reworded re-raise. A PR
review has no task-level round. Its summary line names the prior round and how many files are
unchanged since, carried in the report's `### Reviewers` line. No prior round is a success, not a gap.

`hunks.json` holds the ids the coverage gate checks, `hunks.md` the index plus bodies for a reader, `hunks.index.md` the index alone for persona packages, and `package.diff` the diff with
each generated file's hunks collapsed to one note line. Packages embed `package.diff`, never
`diff.patch`.

Prepare writes `layers.json` with one layer holding every hunk, so `review-finish` rejects a hunk
left out of the map with no map pass. In PR mode the diff comes only from the PR
(`crew_pr_read` kind `diff`), never the local checkout.

## Hunk reference

The tool appends each id, file and changed-line range from `hunks.index.md` under `## Hunk
reference`, with the hunk-citation sentence ([context tiers](context-tiers.md)), so every persona
can cite the ids `review-finish` requires, in the `path:line (h7)` form.

## assemble.json

`prepare` writes `$REVIEW_ROOT/assemble.json` with `repo`, `mode`, `size_gate`, `prompt_files`
(the changed prompt files), `prior_review_dir` and `mode_kind`; `review-dispatch` adds the
`questions`, their lenses as `selected`, and a spine `size_gate`. Other keys:
`consumers` (`[[path, start, end, label], …]`) and `guidance_keep` (`{persona: [level-2 heading
prefix, …]}`, optional). `mode_kind: "pr"` refuses `consumers` and `prompt_files`. Exact shapes: `src/crew/TOOLS.md`, "Review directory".

Two settings keep the size honest. The prompt tier elides the regions `package.diff` already quotes
and keeps every unchanged line, so a rule that collides with surrounding text stays visible.
Guidance is ranked per lens and capped by default (`guidance.py`), and the package names
what the cap dropped. `guidance_keep` overrides a lens (`["*"]` keeps all); a prefix matching no section
fails the run and lists the available ones.

## Questions for each lens

Every package ends with `## Questions for this lens`: 2 to 5 questions you write for that persona from
the diff and the spec's risks. Each names a concrete input, path or claim and asks what happens, in the
persona's lens: an input that breaks the change (attack), the approach against its alternatives
and a consumer (impact), the user's next step (acceptance), a rule that collides or fires too late
(prompts), a test a wrong implementation would pass (core). A question never asks what a linter,
formatter or type check already enforces. It names the input or state under which the change
misbehaves. In a PR review, a question that depends on a file not in prepare's `head_files` states the
needed fact itself, because `excerpts` take only PR-head files and the lens reads its package and
those files. State the one relevant line or value; if it does not fit in a sentence, drop the
question.

Every mode passes them to `crew_review_dispatch`, which refuses a lens with other than 2 to 5 and
renders them last, after the evidence.

## Why the tool, not the hand

The tool writes the shared contract, mode block, hunk reference, memory and prior outcomes first, then
`package.diff` in full, then the per-persona material — size gate, spec, reading map, guidance,
prior-round block, consumers, and prompt extras — in one fixed order, listed in
[context tiers](context-tiers.md#package-section-order). The shared head and the diff come first
because every persona receives them byte for byte: a harness that caches a prompt prefix then pays
for them once per run instead of once per persona. A subagent loads only its own
persona file, so a rule living in a reference file reaches it only if the package carries it.
Composing by hand can deliver a prebuilt header instead of the contract, which the package checks
cannot see: they check the rules whose absence is detectable, not that two reviewers read the same
evidence. `evals/tools/test_assemble_packages.py` checks that every
package opens with the same contract and hunk reference.

A spec or idea review has no diff: the tool packages the same shared head, then the whole spec or
idea, the guidance and the questions. A PR review adds its `excerpts` ([PR review mode](pr-mode.md)).

## The reply marker

Each prompt `crew_review_dispatch` and `crew_review_finish` return opens with its marker line: send it unchanged.
